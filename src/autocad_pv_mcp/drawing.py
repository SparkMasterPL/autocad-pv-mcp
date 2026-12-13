"""Only closed, world-XY model-space footprints enter or leave this adapter."""
import csv
from pathlib import Path
from tempfile import mkdtemp

import ezdxf
from ezdxf import zoom
from shapely import Polygon, box

from .layout import Site

COLORS = {"PV-ROOF": 7, "PV-EXCLUDE": 1, "PV-MODULE": 4}


def demo():
    return Site(Polygon([(0, 0), (21000, 0), (21000, 9000), (16000, 9000),
                         (16000, 12500), (0, 12500)]),
                (box(3400, 3500, 5400, 5500), box(12000, 6000, 13500, 7800)))


def read_site(path: Path):
    if path.suffix.lower() != ".dxf" or not path.is_file() or path.stat().st_size > 4_000_000:
        raise ValueError("Use a trusted boundary DXF up to 4 MB")
    doc = ezdxf.readfile(path)
    if doc.header.get("$INSUNITS", 0) != 4:
        raise ValueError("Require millimetres")
    roofs, obstacles = [], []
    for entity in doc.modelspace():
        layer = entity.dxf.layer.upper()
        if (layer not in ("PV-ROOF", "PV-EXCLUDE") or entity.dxftype() != "LWPOLYLINE"
                or not entity.closed or entity.has_arc or entity.has_width
                or entity.dxf.elevation != 0 or tuple(entity.dxf.extrusion) != (0, 0, 1)):
            raise ValueError("Unsupported model-space geometry")
        target = roofs if layer == "PV-ROOF" else obstacles
        target.append(Polygon(entity.get_points("xy")))
    if len(roofs) != 1:
        raise ValueError("Expected one roof")
    return Site(roofs[0], tuple(obstacles))


def write_dxf(path, outlines):
    doc = ezdxf.new("R2010", units=4)
    for name, color in COLORS.items():
        doc.layers.add(name, color=color)
    for layer, points in outlines:
        if layer == "PV-DSM" and layer not in doc.layers:
            doc.layers.add(layer, color=30)
        doc.modelspace().add_lwpolyline(points, close=True, dxfattribs={"layer": layer})
    zoom.extents(doc.modelspace())
    doc.saveas(path)


def export(plan, directory, *, blocked=()):
    folder = Path(mkdtemp(prefix="pv-", dir=directory))
    def outlines():
        yield from plan.outlines()
        for cell in blocked:
            yield "PV-DSM", list(cell.exterior.coords)[:-1]

    write_dxf(folder / "layout.dxf", outlines())
    with (folder / "modules.csv").open("x", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["module", "left_mm", "bottom_mm", "width_mm", "height_mm", "Wp"])
        writer.writerows(plan.rows())
    return folder.name
