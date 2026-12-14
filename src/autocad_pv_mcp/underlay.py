"""Read operator-pinned local sources. Never take paths or CAD commands from tools."""

from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
import math
import re
import tempfile
import xml.etree.ElementTree as ET
from zipfile import ZipFile

import ezdxf
import ezdxf.path
from shapely import Polygon, Point
from shapely.affinity import scale

from .native import _run
from .obstacles import bind_hints, close_lines, marked, suspects
from .string_plans import point

DXFOUT = """(setvar "FILEDIA" 0)
(command "_.DXFOUT" (strcat (getvar "DWGPREFIX") "model.dxf") "16")
_.QUIT
_Y
"""


def checked(poly):
    if (
        poly.geom_type != "Polygon"
        or poly.is_empty
        or not poly.is_valid
        or poly.has_z
        or len(poly.exterior.coords) > 4097
        or not 1 < poly.area <= 1e12
        or not all(math.isfinite(x) and abs(x) <= 1e9 for x in poly.bounds)
    ):
        raise ValueError("Invalid plane or obstacle")
    return poly


@dataclass
class Source:
    digest: str
    boundaries: dict
    layers: dict
    hazards: set
    skipped: list
    xrefs: int
    separate: bool = False
    hints: dict = field(default_factory=dict)
    reasons: dict = field(default_factory=dict)
    unplaced: list = field(default_factory=list)

    def inventory(self):
        return dict(
            sha256=self.digest,
            xrefs_declared=self.xrefs,
            skipped=self.skipped[:30],
            skipped_count=len(self.skipped),
            separate_frames=self.separate,
            boundaries=[
                dict(
                    key=k,
                    layer=self.layers[k],
                    area_m2=round(p.area / 1e6, 3),
                    bounds_mm=list(p.bounds),
                    suggested_exclusion=k in self.hazards,
                    review_hint=self.hints.get(k),
                )
                for k, p in self.boundaries.items()
            ],
        )

    def plane(self, key, exclude, cleared=()):
        if key in self.hazards or key in exclude or len(exclude) > 256:
            raise ValueError("Choose one boundary")
        if any(e["potential_obstacle"] for e in self.skipped):
            raise ValueError("Unresolved obstacle geometry")
        outer = self.boundaries[key]
        review = suspects(self, key)
        if set(cleared) - review.keys() or set(cleared).intersection(exclude):
            raise ValueError("Only review candidates can be released")
        keys = sorted(set(exclude) | self.hazards | (review.keys() - set(cleared)))
        if self.separate:
            if exclude:
                raise ValueError("Do not mix drawing frames")
            keys = [k for k in keys if k.startswith(key + ".")]
        zones = {k: self.boundaries[k] for k in keys if self.boundaries[k].intersects(outer)}
        if set(exclude) - zones.keys():
            raise ValueError("Exclusion outside selected frame")
        if len(zones) > 256:
            raise ValueError("Too many obstacles")
        return outer, zones


def from_doc(doc, digest):
    factor = {4: 1, 5: 10, 6: 1000}.get(doc.units)
    if not factor:
        raise ValueError("Require mm, cm or m")
    data = Source(digest, {}, {}, set(), [], sum(b.block.is_xref for b in doc.blocks))

    def add(key, layer, poly, hazard):
        poly = checked(scale(poly, factor, factor, origin=(0, 0)))
        if key in data.boundaries or len(data.boundaries) >= 5000:
            raise OverflowError
        data.boundaries[key] = poly
        data.layers[key] = layer
        if hazard:
            data.hazards.add(key)

    labels, rings, circles, lines = [], {}, [], []
    for e in doc.modelspace():
        kind, layer, key = e.dxftype(), e.dxf.layer, e.dxf.handle
        hazard = marked(layer)
        if kind == "INSERT":
            hazard = (
                hazard
                or marked(e.dxf.name)
                or any(marked(a.dxf.tag) or marked(a.dxf.text) for a in e.attribs)
            )
            block = e.block()
            if block is not None and not block.block.is_xref:
                hazard = hazard or any(
                    marked(item.dxf.layer) or (item.dxftype() == "INSERT" and marked(item.dxf.name))
                    for item in block
                )
        if kind in {"TEXT", "MTEXT"}:
            if hazard or marked(e.plain_text()):
                x, y, _ = e.dxf.insert
                labels.append((key, Point(x * factor, y * factor), layer))
            continue
        if hazard and kind == "LINE":
            lines.append(e)
            continue
        try:
            if kind == "INSERT" and hazard:
                from ezdxf import bbox

                bounds = bbox.extents([e], fast=True)
                if not bounds.has_data:
                    raise ValueError
                from shapely import box

                add(
                    key,
                    layer,
                    box(bounds.extmin.x, bounds.extmin.y, bounds.extmax.x, bounds.extmax.y),
                    True,
                )
                data.reasons[key] = "marked_block_extent"
                continue
            if kind not in {"LWPOLYLINE", "POLYLINE", "HATCH", "CIRCLE"}:
                if hazard and kind not in {"TEXT", "MTEXT", "DIMENSION"}:
                    raise ValueError
                continue
            if tuple(e.dxf.extrusion) != (0, 0, 1):
                raise ValueError
            if kind == "CIRCLE":
                r = e.dxf.radius
                if r <= 0 or r * factor > 1e7:
                    raise ValueError
                # Circumscribe to avoid cutting through the true circle.
                poly = Point(e.dxf.center.x, e.dxf.center.y).buffer(
                    r / math.cos(math.pi / 128), quad_segs=32
                )
                add(key, layer, poly, hazard)
                circles.append(key)
                continue
            if kind == "POLYLINE" and (
                not e.is_2d_polyline
                or not e.is_closed
                or any(v.dxf.get("start_width", 0) or v.dxf.get("end_width", 0) for v in e.vertices)
                or e.dxf.default_start_width
                or e.dxf.default_end_width
            ):
                if hazard:
                    raise ValueError
                continue
            if kind == "LWPOLYLINE" and (not e.closed or e.has_width):
                if hazard:
                    raise ValueError
                continue
            paths = ezdxf.path.from_hatch(e) if kind == "HATCH" else [ezdxf.path.make_path(e)]
            for j, path in enumerate(paths):
                k = key + "." + str(j) if kind == "HATCH" else key
                coords = []
                for v in path.flattening(0.5 / factor):
                    # ezdxf may insert a nearly coincident arc start.
                    if coords and math.dist(coords[-1], (v.x, v.y)) * factor < 1e-6:
                        continue
                    coords.append((v.x, v.y))
                    if len(coords) > 4097:
                        raise ValueError
                if len(coords) < 4 or math.dist(coords[0], coords[-1]) * factor > 0.001:
                    raise ValueError
                coords[-1] = coords[0]
                add(k, layer, Polygon(coords), hazard)
                if kind == "HATCH":
                    rings.setdefault(key, []).append(k)
        except (ValueError, TypeError, ZeroDivisionError, ezdxf.DXFError):
            data.skipped.append(dict(handle=key, layer=layer, potential_obstacle=bool(hazard)))
    close_lines(data, lines, add)
    bind_hints(data, labels, rings, circles)
    if not data.boundaries:
        raise ValueError("No supported closed geometry")
    return data


def from_pvprj(file, digest):
    data = Source(digest, {}, {}, set(), [], 0, True)
    with ZipFile(file) as archive:
        entries = [
            e
            for e in archive.infolist()
            if re.fullmatch(r"Visu3D/BemassungsPlan[1-9]\d{0,3}\.xml", e.filename)
        ]
        if (
            not 1 <= len(entries) <= 64
            or len(set(e.filename for e in entries)) != len(entries)
            or sum(e.file_size for e in entries) > 48_000_000
        ):
            raise ValueError("Unsupported plans")
        for entry in entries:
            raw = archive.read(entry)
            if b"<!" in raw or b"\0" in raw:
                raise ValueError("Unsupported XML")
            root = ET.fromstring(raw.decode("utf-8-sig"))
            layers = {
                layer.findtext("Id"): layer.findtext("Name") for layer in root.findall("Layers")
            }
            if (
                root.tag != "PlanData"
                or layers.get("0") != "MODULAREA"
                or layers.get("3") != "BARREDAREAS"
            ):
                raise ValueError("Unknown drawing layers")
            label = "P" + re.search(r"(\d+)\.xml$", entry.filename)[1]
            for i, element in enumerate(root.findall("Elements")):
                layer = element.findtext("LayerId")
                if layer not in {"0", "3"}:
                    continue
                pos = point(element.find("Position"))
                coords = [
                    tuple(a + b for a, b in zip(pos, point(v)))
                    for v in element.findall("SpecificData/Polygon/Vectors")
                ]
                if len(coords) < 4 or coords[0] != coords[-1]:
                    raise ValueError("Unsupported area geometry")
                key = label if layer == "0" else f"{label}.{i}"
                if key in data.boundaries:
                    raise ValueError("Multiple outlines in one plane")
                data.boundaries[key] = checked(Polygon(coords))
                data.layers[key] = layers[layer]
                if layer == "3":
                    data.hazards.add(key)
            if label not in data.boundaries:
                raise ValueError("Missing surface")
    return data


def load(path, console=None):
    from io import BytesIO

    path = Path(path)
    ext = path.suffix.lower()
    if (
        ext not in (".dwg", ".dxf", ".pvprj")
        or not path.is_file()
        or path.stat().st_size > 128_000_000
    ):
        raise ValueError("Unsupported input")
    raw = path.read_bytes()
    digest = sha256(raw).hexdigest()
    if ext == ".pvprj":
        return from_pvprj(BytesIO(raw), digest)
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        f = base / "model.dxf"
        if ext == ".dwg":
            if not console or raw[:4] != b"AC10":
                raise ValueError("Native input requires AutoCAD")
            copy = base / "base.dwg"
            copy.write_bytes(raw)
            _run(console, copy, DXFOUT)
        else:
            f.write_bytes(raw)
        if f.stat().st_size > 180_000_000:
            raise ValueError("DXF too large")
        return from_doc(ezdxf.readfile(f), digest)
