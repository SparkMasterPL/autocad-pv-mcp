"""Review-only CAD, takeoff, vendor handover and comparison."""

import csv
from html import escape
import json
from pathlib import Path
import math

import shapely as sh
from shapely.geometry.polygon import orient

from .rebuild import Sheet, Feature, export_sheet


def sheet(plan):
    features = []

    def add(key, kind, poly, wp=0):
        coords = list(poly.exterior.coords)[:-1]
        features.append(Feature(key=key, kind=kind, xy=coords, wp=wp))

    add("Outline", "SURFACE", plan["outer"])
    for i, poly in enumerate(plan["excluded"].values(), 1):
        add(f"K{i}", "KEEP", poly)
    for i, poly in enumerate(plan["aisles"], 1):
        add(f"Bay{i}", "AISLE", poly)
    for i, poly in plan["modules"].items():
        add(f"M{i}", "MODULE", poly, plan["inputs"]["wp"])
    for trace in plan["traces"]:
        if len(trace["xy"]) > 1:
            kind = "STRING" if trace["kind"] == "LINK" else trace["kind"]
            features.append(Feature(key=trace["key"], kind=kind, xy=trace["xy"]))
    return Sheet(
        name="Proposal",
        features=features,
        expected_modules=len(plan["modules"]),
        expected_wp=len(plan["modules"]) * plan["inputs"]["wp"],
    )


def obj(plan, path):
    """Metres, Y up. Export only the horizontal usable surface, with voids."""
    area = plan["outer"].difference(sh.union_all(list(plan["excluded"].values())))
    left, bottom, *_ = plan["outer"].bounds
    vertices = {}
    faces = []
    for tri in sh.constrained_delaunay_triangles(area).geoms:
        face = []
        for x, y in list(orient(tri, sign=1).exterior.coords)[:3]:
            xyz = ((x - left) / 1000, 0, -(y - bottom) / 1000)
            face.append(vertices.setdefault(xyz, len(vertices) + 1))
        faces.append(face)
    with path.open("x", encoding="ascii") as out:
        out.write("# Concept in metres, Y up. No surveyed elevation.\no Surface\n")
        for vertex in vertices:
            out.write("v %.12f %.12f %.12f\n" % vertex)
        for face in faces:
            out.write("f %d %d %d\n" % tuple(face))
    # Decode our own triangles and test projected geometry against the source.
    xyz = []
    restore = []
    for line in path.read_text("ascii").splitlines():
        if line.startswith("v "):
            x, _, z = map(float, line.split()[1:])
            xyz.append((x * 1000 + left, bottom - z * 1000))
        if line.startswith("f "):
            restore.append(sh.Polygon([xyz[int(i) - 1] for i in line.split()[1:]]))
    if (
        not restore
        or abs(sum(x.area for x in restore) - area.area) > 1
        or sh.union_all(restore).symmetric_difference(area).area > 1
    ):
        raise ValueError("Surface round trip failed")
    return dict(
        origin_mm=[left, bottom],
        axes="X, up, -Y",
        faces=len(restore),
        units="m",
        scope="Horizontal net surface only. No native simulation or module import.",
    )


def exchange(plan):
    s = plan["summary"]
    return dict(
        modules=s["modules"],
        module_wp=plan["inputs"]["wp"],
        dc_kwp=s["dc_kwp"],
        inverters=s["equipment"]["count"],
        ac_kw=s["equipment"]["ac_kw"],
        strings=s["strings"],
        used_mppt=s["mppt"],
    )


def difference(plan, observed):
    fields = exchange(plan)
    if not observed or set(observed) - fields.keys():
        raise ValueError("Check measurement keys")
    diff = {}
    for k, v in observed.items():
        if (
            type(v) not in (int, float)
            or not 0 <= v <= 1e9
            or (k not in ("ac_kw", "dc_kwp") and int(v) != v)
        ):
            raise ValueError("Invalid measured value")
        diff[k] = round(fields[k] - v, 6)
    return dict(
        proposed=fields,
        reference=observed,
        delta=diff,
        unverified=sorted(fields.keys() - observed.keys()),
        scope="Proposal minus operator measurements. Unverified fields are not zero.",
    )


def table(file, head, rows):
    with file.open("x", encoding="utf-8-sig", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(head.split())
        writer.writerows(rows)


def review(plan):
    summary = plan["summary"]
    inv = summary["equipment"]
    x, y, r, t = plan["outer"].bounds

    def coords(xy):
        return " ".join(f"{a:.2f},{b:.2f}" for a, b in xy)

    def fill(poly, color):
        return f'<polygon fill="{color}" points="{coords(poly.exterior.coords)}"/>'

    def group(tag, body):
        return f'<g id="{tag}">{body}</g>'

    masks = "".join(fill(k, "#c9782b") for k in plan["excluded"].values())
    aisles = "".join(fill(k, "#b5c3cb") for k in plan["aisles"])
    panels = "".join(fill(k, "#176b83") for k in plan["modules"].values())
    lines = ""
    for kind, color in [("LINK", "#a9ede4"), ("DC", "#b11241"), ("AC", "#5521ab")]:
        body = "".join(
            f'<polyline points="{coords(s["xy"])}"><title>{s["key"]}</title></polyline>'
            for s in plan["traces"]
            if s["kind"] == kind and len(s["xy"]) > 1
        )
        lines += group(
            kind,
            f'<g fill="none" stroke="{color}" stroke-width="{45 if kind == "LINK" else 105}">{body}</g>',
        )
    marks = "".join(
        f'<circle cx="{a}" cy="{b}" r="320" fill="#ffda40" stroke="#122d44" stroke-width="60"/>'
        for a, b in plan["stations"]
    )
    rows = "".join(
        f"<tr><td>{s['orientation']}</td><td>{s['angle']}°</td><td>{s['geometric']}</td>"
        f"<td>{s.get('assigned', '—')}</td></tr>"
        for s in summary["search"]["trials"]
    )
    q = summary["quantities"]
    return f"""<!doctype html><html lang="pl"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>Koncepcja PV · {escape(summary["boundary"])}</title>
<style>body{{font:16px/1.5 system-ui;color:#123048;max-width:1120px;margin:auto;padding:3vw}}
h1{{font-size:clamp(23px,3vw,34px);line-height:1.2}}b{{color:#076a68}}
svg{{width:100%;max-height:68vh;background:#f4f7f8}}aside{{padding:14px;background:#fff3d8}}
table{{width:100%;text-align:right;border-collapse:collapse;font-size:clamp(12px,2vw,16px)}}
td,th{{border-bottom:1px solid #d5dee4;padding:5px}}td:first-child,th:first-child{{text-align:left}}
#links:not(:checked)~svg #LINK,#dc:not(:checked)~svg #DC,#ac:not(:checked)~svg #AC{{display:none}}
label{{margin-right:1em}}small{{overflow-wrap:anywhere}}</style>
<b>ANALIZA PV / {escape(summary["boundary"])} / DO WERYFIKACJI</b>
<h1>{summary["dc_kwp"]} kWp · {summary["modules"]} modułów</h1>
<p>{escape(plan["inputs"]["module"])} · {inv["count"]} × {inv["model"]} · {inv["ac_kw"]} kW AC ·
{summary["strings"]} stringów · {summary["mppt"]} zajętych MPPT</p>
<input type="checkbox" id="links"><label for="links">Stringi</label>
<input type="checkbox" id="dc" checked><label for="dc">DC</label>
<input type="checkbox" id="ac" checked><label for="ac">AC</label>
<svg viewBox="{x - 550} {-t - 550} {r - x + 1100} {t - y + 1100}" role="img" aria-label="Rzut modułów oraz przebieg tras">
<g transform="scale(1,-1)">{fill(plan["outer"], "#dee7e9")}{aisles}{masks}{panels}{lines}{marks}</g></svg>
<small>Granatowe moduły · pomarańczowe wyłączenia · szare pasy dostępu · żółte punkty zejść · czerwone DC · fioletowe AC</small>
<p>Po doliczeniu pionów i {plan["inputs"]["spare_pct"]:g}% zapasu przyjęto {q["DC"]["with_spare_m"]} m przewodów DC
i {q["AC"]["with_spare_m"]} m tras kabli AC do lokalnego punktu zbiorczego.
Połączenia środków modułów pokazano osobno. Długość unikalnych odcinków DC i AC w rzucie wynosi
{q["unique_ac_dc_xy_m"]} m.</p>
<aside>Koncepcja na płaszczyźnie. Sprawdź odwołania zewnętrzne, klapy, dostęp, nośność, spadki,
zacienienie, kierunki pól i punkty zejść. Piony są założeniem. Dobór elektryczny wymaga weryfikacji
kart, temperatur, zabezpieczeń, przekrojów i spadków napięcia. Nie zamawiaj materiałów według tego zestawienia.</aside>
<h2>Porównanie siatek</h2><table><tr><th>Układ</th><th>Obrót</th><th>Na rzucie</th><th>Przypisane</th></tr>{rows}</table>
<p>Założenia i ograniczenia danego pola są w pliku proposal.json. Kąt dotyczy siatki w układzie rysunku.</p>
<small>SHA-256 · {summary["sha256"]}</small></html>"""


def deliver(plan, output, exe=None):
    result = export_sheet(sheet(plan), output, exe)
    folder = Path(output) / result["folder"]
    data = {k: v for k, v in plan.items() if k not in ("outer", "excluded", "modules", "aisles")}
    data["surface_obj"] = obj(plan, folder / "surface.obj")
    from .exchange import packet

    data["design_values"] = exchange(plan)
    data["handover_id"] = packet(plan, folder)
    (folder / "proposal.json").write_text(
        json.dumps(data, indent=2, allow_nan=False), encoding="utf-8"
    )
    (folder / "review.html").write_text(review(plan), encoding="utf-8")
    table(
        folder / "strings.csv",
        "string inverter tracker input modules cold_Voc_V min_Vmp_V max_Vmp_V ids",
        (
            (
                s["key"],
                s["inv"],
                s["mppt"],
                s["input"],
                len(s["modules"]),
                s["cold_voc_v"],
                *s["vmp_range_v"],
                " ".join(f"M{i}" for i in s["modules"]),
            )
            for s in plan["circuits"]
        ),
    )
    table(
        folder / "cables.csv",
        "key kind xy_mm vertical_mm",
        ((r["key"], r["kind"], r["xy_mm"], r["drop_mm"]) for r in plan["traces"]),
    )
    table(
        folder / "takeoff.csv",
        "item unit quantity",
        [
            (plan["inputs"]["module"], "pcs", len(plan["modules"])),
            (plan["summary"]["equipment"]["model"], "pcs", len(plan["stations"])),
            ("DC", "m", plan["quantities"]["DC"]["with_spare_m"]),
            ("AC", "m", plan["quantities"]["AC"]["with_spare_m"]),
            ("XY_distinct_estimate", "m", plan["quantities"]["unique_ac_dc_xy_m"]),
        ],
    )
    table(folder / "planning.csv", "field value", exchange(plan).items())
    return result


def read_reference(path):
    """Read MODULE polygons from a pinned, normalized geometry.csv in drawing mm."""
    from io import StringIO
    from hashlib import sha256
    from .underlay import checked

    if path.suffix.lower() != ".csv" or not path.is_file() or path.stat().st_size > 32_000_000:
        raise ValueError("Invalid reference")
    raw = path.read_bytes()
    rows = csv.reader(StringIO(raw.decode("utf-8-sig")), strict=True)
    if next(rows) != ["key", "kind", "wp", "vertex", "x_mm", "y_mm"]:
        raise ValueError("Expected normalized drawing")
    groups = {}
    for key, kind, wp, vertex, x, y in rows:
        if kind != "MODULE":
            continue
        if not key or len(key) > 128 or not 1 <= int(wp) <= 2000:
            raise ValueError("Invalid module")
        power, verts = groups.setdefault(key, (int(wp), []))
        if (
            len(groups) > 20000
            or power != int(wp)
            or int(vertex) != len(verts)
            or len(verts) >= 16
            or not all(math.isfinite(float(u)) for u in (x, y))
        ):
            raise ValueError("Invalid module geometry")
        verts.append((float(x), float(y)))
    if not groups:
        raise ValueError("No reference modules")
    return sha256(raw).hexdigest(), [(wp, checked(sh.Polygon(v))) for wp, v in groups.values()]


def compare_drawing(plan, reference):
    """Partition by centroid. Require a common origin, scale and orientation."""
    digest, records = reference
    local = [(wp, g) for wp, g in records if plan["outer"].covers(g.centroid)]
    if not local:
        raise ValueError("No reference centres in frame")
    ref = sh.union_all([g for _, g in local])
    new = sh.union_all(list(plan["modules"].values()))
    overlap = ref.intersection(new).area
    power = sum(w for w, _ in local) / 1000
    return dict(
        reference_sha256=digest,
        reference_total=len(records),
        in_frame=len(local),
        outside_centres=len(records) - len(local),
        reference_kwp=power,
        delta_modules=len(plan["modules"]) - len(local),
        delta_kwp=round(plan["summary"]["dc_kwp"] - power, 6),
        shared_m2=round(overlap / 1e6, 3),
        reference_covered_pct=round(100 * overlap / ref.area, 2),
        scope="Centres inside the selected outline. Footprint coincidence only. Verify alignment.",
    )


def peer_readback(plan, data):
    result = {}
    if "sav" in data:
        if (
            data["sav"].get("exch_marker") is not True
            or data.get("verification", {}).get("matches") is not True
        ):
            raise ValueError("Unverified SAV")
        result["pvmanager"] = "file_identity_only"
    if "summary" in data:
        w = data["wiring"]
        counts = data["summary"]
        if counts.get("field_count") != 1 or w.get("status") != "matched":
            result["pvsol"] = "incompatible_or_multiple_frames"
        else:
            layout = [
                [c["inv"], c["mppt"], c["input"], len(c["modules"])] for c in plan["circuits"]
            ]
            result["pvsol"] = dict(
                counts=difference(
                    plan,
                    dict(
                        modules=counts["declared_modules"],
                        strings=w["strings"],
                        inverters=w["inverters"],
                    ),
                ),
                same_topology=(
                    w["string_layout"] == layout
                    and w.get("unique_assigned_modules")
                    == w.get("module_records")
                    == len(plan["modules"])
                ),
                scope="Topology only. Module positions and yield are unverified.",
            )
    return result


def matching_sheet(proposal, path, module_wp, *, return_digest=None, geometry=False):
    """Match by closed outline, never by ordinal. Only called after layout."""
    from hashlib import sha256
    from io import BytesIO
    import re
    from xml.etree import ElementTree as ET
    from zipfile import ZipFile
    from .string_plans import point, plan as parse_sheet
    from .underlay import checked

    if (
        type(module_wp) is not int
        or not 1 <= module_wp <= 2000
        or path.stat().st_size > 128_000_000
    ):
        raise ValueError("Check power and archive")
    raw = path.read_bytes()
    digest = sha256(raw).hexdigest()
    if digest != (return_digest or proposal["summary"]["sha256"]):
        raise ValueError("Source changed")
    matches = []
    with ZipFile(BytesIO(raw)) as archive:
        files = [
            f
            for f in archive.infolist()
            if re.fullmatch(r"Visu3D/StrangPlan[1-9]\d{0,3}\.xml", f.filename)
        ]
        if (
            not 1 <= len(files) <= 64
            or len({i.filename for i in files}) != len(files)
            or sum(f.file_size for f in files) > 64_000_000
        ):
            raise ValueError("Unsupported plan set")
        for f in files:
            data = archive.read(f)
            if b"\0" in data or b"<!" in data:
                raise ValueError("Unsupported XML")
            doc = ET.fromstring(data.decode("utf-8-sig"))
            candidates = [e for e in doc.findall("Elements") if e.findtext("LayerId") == "0"]
            if len(candidates) != 1:
                raise ValueError("Ambiguous drawing frame")
            e = candidates[0]
            pos = point(e.find("Position"))
            coords = [
                tuple(a + b for a, b in zip(pos, point(t)))
                for t in e.findall("SpecificData/Polygon/Vectors")
            ]
            if len(coords) < 4 or coords[0] != coords[-1]:
                raise ValueError("Invalid reference frame")
            frame = checked(sh.Polygon(coords))
            if frame.equals_exact(proposal["outer"], 0.01, normalize=True):
                matches.append((data, int(re.search(r"(\d+)\.xml$", f.filename)[1])))
    if len(matches) != 1:
        raise ValueError("Missing or repeated frame")
    sheet = parse_sheet(*matches[0], module_wp)
    modules = [(f.wp, sh.Polygon(f.xy)) for f in sheet.features if f.kind == "MODULE"]
    comparison = compare_drawing(proposal, (digest, modules))
    if comparison["outside_centres"]:
        raise ValueError("Misaligned frame")
    if geometry:
        return sheet
    assigned = {
        m: (c["inv"], c["mppt"], c["input"], j)
        for c in proposal["circuits"]
        for j, m in enumerate(c["modules"], 1)
    }
    boxes = list(proposal["modules"].values())
    tree = sh.STRtree(boxes)
    ids = list(proposal["modules"])
    positions = set()
    electrical = 0
    collisions = 0
    masks = sh.union_all(list(proposal["excluded"].values()) + proposal["aisles"])
    for f in sheet.features:
        if f.kind != "MODULE":
            continue
        poly = sh.Polygon(f.xy)
        if poly.intersection(masks).area > 1:
            collisions += 1
        hits = [
            ids[i] for i in tree.query(poly) if boxes[i].equals_exact(poly, 0.1, normalize=True)
        ]
        if len(hits) > 1 or (hits and hits[0] in positions):
            raise ValueError("Ambiguous module footprint")
        if hits:
            positions.add(hits[0])
            electrical += int(assigned[hits[0]] == tuple(map(int, f.key.split("."))))
    return dict(
        comparison,
        same_footprints=len(positions),
        same_labels_and_footprints=electrical,
        matched_all=(
            electrical == len(modules) == len(boxes) and module_wp == proposal["inputs"]["wp"]
        ),
        reference_intersecting_exclusions_or_aisles=collisions,
        reference_sheet=sheet.name,
        reference_strings=sum(f.kind == "STRING" for f in sheet.features),
    )
