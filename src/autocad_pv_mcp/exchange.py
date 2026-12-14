"""Local engineering exchange. A presentation image never changes the simulated array."""

from base64 import b64encode
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
from tempfile import mkdtemp
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape
from zipfile import ZipFile, ZIP_DEFLATED

from PIL import Image, ImageDraw, ImageFont
import shapely as sh

from .concept_export import exchange, difference, matching_sheet
from .underlay import load
from .native_return import identical_pixels, check_native


def identifier(plan):
    data = dict(
        inputs=plan["inputs"],
        source=plan["summary"]["sha256"],
        modules=[(int(i), g.wkb_hex) for i, g in plan["modules"].items()],
        circuits=plan["circuits"],
    )
    return sha256(json.dumps(data, sort_keys=True, allow_nan=False).encode()).hexdigest()


def caption(plan):
    v = exchange(plan)
    return (
        f"MCP-{identifier(plan)[:16]} {plan['inputs']['boundary']} "
        f"{v['modules']}x{v['module_wp']}W {v['strings']}S"
    )


def drawing(plan, overlay=True):
    """Fixed scale for both layers, positive Y upwards, pixel coordinates start top left."""
    outer = plan["outer"]
    x, y, r, t = outer.bounds
    scale = min(2304 / (r - x), 1536 / (t - y))
    w, h = max(800, round((r - x) * scale) + 81), round((t - y) * scale) + 136

    def pos(a, b):
        return round(40 + (a - x) * scale), round(40 + (t - b) * scale)

    image = Image.new("RGB", (w, h), "#f3f6f7")
    pen = ImageDraw.Draw(image)

    def polygon(g, fill, edge):
        pen.polygon([pos(*pt) for pt in g.exterior.coords], fill, edge, width=1)

    polygon(outer, "white", "#142c40")
    for g in plan["aisles"]:
        polygon(g, "#fff1c8", "#c9982e")
    for g in plan["excluded"].values():
        for part in sh.get_parts(g.intersection(outer)):
            if part.geom_type == "Polygon":
                polygon(part, "#ffd9cf", "#c14024")
    if overlay:
        for i, c in enumerate(plan["circuits"]):
            for m in c["modules"]:
                polygon(plan["modules"][m], ("#096494", "#008275", "#28436c")[i % 3], "white")
    a, b = pos(x, y)
    right, _ = pos(r, y)
    if right <= a:
        raise ValueError("Surface too narrow to calibrate")
    pen.line((a, b + 15, right, b + 15), "#192b3a", 2)
    for k in (a, right):
        pen.line((k, b + 10, k, b + 20), "#192b3a", 2)
    txt = f"{(r - x) / 1000:.4f} m   |   " + (
        "CONCEPT   " + caption(plan) if overlay else "REFERENCE"
    )
    pen.text((a, b + 27), txt, fill="#183144", font=ImageFont.load_default(size=16))
    buf = BytesIO()
    image.save(buf, "PNG")
    return buf.getvalue(), dict(
        pixels=[w, h],
        calibration_px=[[a, b + 15], [right, b + 15]],
        span_mm=r - x,
        mm_per_pixel=1 / scale,
        top_left_origin_mm=[x - 40 / scale, t + 40 / scale],
        y_axis="down",
        scope="Calibration required. Rounding to pixels. Do not digitize for construction.",
    )


def packet(plan, folder):
    files = {}
    for layer, overlay in (("reference", False), ("concept", True)):
        data, info = drawing(plan, overlay)
        with (folder / (layer + ".png")).open("xb") as f:
            f.write(data)
        files[layer] = sha256(data).hexdigest()
    result = dict(
        id=identifier(plan),
        description=caption(plan),
        calibration=info,
        png_sha256=files,
        proposed=exchange(plan),
        source_sha256=plan["summary"]["sha256"],
        roof_mm=list(plan["outer"].exterior.coords)[:-1],
        aisle_mm=[list(g.exterior.coords)[:-1] for g in plan["aisles"]],
        model=plan["inputs"]["module"],
        inverter=plan["summary"]["equipment"]["model"],
        modules=[
            dict(id=i, outline_mm=list(g.exterior.coords)[:-1]) for i, g in plan["modules"].items()
        ],
        circuits=plan["circuits"],
        exclusions=[
            dict(id=k, outline_mm=list(g.exterior.coords)[:-1]) for k, g in plan["excluded"].items()
        ],
    )
    with (folder / "handover.json").open("x", encoding="utf-8") as f:
        json.dump(result, f, allow_nan=False, indent=2)
    return result["id"]


def _read(path):
    if path.suffix.lower() != ".pvprj" or path.stat().st_size > 128_000_000:
        raise ValueError("Check project")
    data = path.read_bytes()
    with ZipFile(BytesIO(data)) as z:
        names = z.namelist()
        if (
            len(names) > 2048
            or len({n.casefold() for n in names}) != len(names)
            or sum(e.file_size for e in z.infolist()) > 384_000_000
            or any(
                "\\" in n or ":" in n or n.startswith("/") or ".." in n.split("/") for n in names
            )
            or z.getinfo("Project.xml").file_size > 24_000_000
        ):
            raise ValueError("Unsupported archive")
        xml = z.read("Project.xml")
        if b"<!" in xml or b"\0" in xml:
            raise ValueError("Unsupported XML")
        root = ET.fromstring(xml.decode("utf-8-sig"))
        if (
            root.tag != "PVData"
            or root.findtext("Versionsnummer") != "18"
            or root.findtext("Applikation") != "ValentinSoftware.PV.PVSOL.premium"
        ):
            raise ValueError("Unsupported project")
        fields = []
        for tag in ("Projektbeschreibung", "Projektabbildung"):
            values = root.findall("ProjektdatenV1/" + tag + "/Value")
            if len(values) != 1 or len(values[0]) or values[0].attrib:
                raise ValueError("Ambiguous field")
            fields.append(values[0].text or "")
    return data, xml, fields


def _replace(xml, tag, text):
    prefix = b"<" + tag + b">"
    pattern = prefix + rb"(\s*)<Value(?:\s*/>|>[^<]*</Value>)(\s*)</" + tag + b">"

    def change(m):
        return (
            prefix
            + m[1]
            + b"<Value>"
            + escape(text).encode()
            + b"</Value>"
            + m[2]
            + b"</"
            + tag
            + b">"
        )

    result, n = re.subn(pattern, change, xml)
    if n != 1:
        raise ValueError("Unsafe metadata")
    return result


def pvsol_copy(plan, source, output):
    data, xml, (previous, picture) = _read(source)
    if sha256(data).hexdigest() != plan["summary"]["sha256"] or picture or "MCP-" in previous:
        raise ValueError("Changed source or occupied image")
    note = (
        (previous + "\n" if previous else "")
        + caption(plan)
        + " | Proposed only. Simulation and wiring refer to the original."
    )
    image = b64encode(drawing(plan)[0]).decode("ascii")
    xml = _replace(_replace(xml, b"Projektbeschreibung", note), b"Projektabbildung", image)
    folder = Path(mkdtemp(prefix="review-", dir=output))
    dest = folder / "review.pvprj"
    with ZipFile(BytesIO(data)) as z, ZipFile(dest, "x", compression=ZIP_DEFLATED) as out:
        for name in z.namelist():
            out.writestr(name, xml if name == "Project.xml" else z.read(name))
    saved, edited, fields = _read(dest)
    with ZipFile(BytesIO(data)) as z, ZipFile(BytesIO(saved)) as j:
        if (
            fields != [note, image]
            or edited != xml
            or z.namelist() != j.namelist()
            or any(z.read(n) != j.read(n) for n in z.namelist() if n != "Project.xml")
        ):
            raise ValueError("Invalid copy")
    return dict(
        folder=folder.name,
        file=dest.name,
        sha256=sha256(saved).hexdigest(),
        proposal_caption=caption(plan),
        scope="Description and preview only. All other members byte verified.",
    )


def returned(plan, path, digest, wp, *, geometry=False):
    data, _, (desc, image) = _read(path)
    if (
        sha256(data).hexdigest() != digest
        or digest == plan["summary"]["sha256"]
        or not desc
        or desc.splitlines()[-1].split(" | ")[0] != caption(plan)
    ):
        raise ValueError("Unbound or stale file")
    src = load(path)
    if src.digest != digest:
        raise ValueError("File changed")
    frames = [
        k
        for k, g in src.boundaries.items()
        if k not in src.hazards and g.equals_exact(plan["outer"], 0.01, normalize=True)
    ]
    if len(frames) != 1:
        raise ValueError("Ambiguous plane")
    outer, zones = src.plane(frames[0], [])
    old = sh.union_all(list(plan["excluded"].values()))
    new = sh.union_all(list(zones.values()))
    comparison = matching_sheet(plan, path, wp, return_digest=digest, geometry=geometry)
    if geometry:
        from .rebuild import Feature, Sheet

        boundaries = [Feature(key="Outline", kind="SURFACE", xy=list(outer.exterior.coords)[:-1])]
        for j, g in enumerate(zones.values(), 1):
            boundaries.append(Feature(key=f"K{j}", kind="KEEP", xy=list(g.exterior.coords)[:-1]))
        return Sheet(
            name=comparison.name,
            features=[*boundaries, *comparison.features],
            expected_modules=comparison.expected_modules,
            expected_wp=comparison.expected_wp,
        )
    return dict(
        reference=comparison,
        native_project=check_native(data),
        preview_preserved=identical_pixels(drawing(plan)[0], image),
        changed_keepout_m2=round(old.symmetric_difference(new).area / 1e6, 6),
        scope="Saved 2D frame, separate project-wide 3D identity audit. No simulation validation.",
    )


def manager_values(state):
    """Extract only the observed totals, never the whole desktop or customer data."""

    def value(pattern):
        found = [
            m[1] for c in state["controls"] if (m := re.fullmatch(pattern, c.get("name") or ""))
        ]
        if len(found) != 1:
            raise ValueError("Missing or repeated value")
        return found[0]

    return dict(
        modules=int(value(r"Il\.\s*modułów\s*:\s*([0-9]{1,6})\s*szt\.")),
        dc_kwp=float(
            value(r"Łączna moc\s*:\s*([0-9]{1,6}(?:[.,][0-9]{1,4})?)\s*kWp").replace(",", ".")
        ),
    )


def manager_check(plan, before, after, *, operator_note=None):
    """Two distinct project views must display the same review note after native import."""
    tag = caption(plan)
    if operator_note is not None:
        if not re.fullmatch(r"[a-zA-Z0-9 ._|/-]{8,90}", operator_note):
            raise ValueError("Invalid operator note")
        tag = operator_note
    if (
        not before.get("project")
        or not after.get("project")
        or before["project"] == after["project"]
    ):
        raise ValueError("Require a separate import")
    for state in (before, after):
        if (
            sum(1 for c in state["controls"] if c.get("type") == "Edit" and c.get("value") == tag)
            != 1
        ):
            raise ValueError("Review note mismatch")
    old, new = manager_values(before), manager_values(after)
    return dict(
        observed=new,
        proposal_label_matched=tag == caption(plan),
        unchanged_totals=old == new,
        comparison=difference(plan, new),
        scope="Two operator-supplied project views. No verification of native positions or strings.",
    )
