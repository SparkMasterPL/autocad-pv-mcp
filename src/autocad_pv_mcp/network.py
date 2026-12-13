"""Functional protection groups, AC distribution and extra CAD layer readback."""
from html import escape
import re

import ezdxf
from ezdxf import zoom
from ezdxf.enums import TextEntityAlignment
from shapely import box

from .native import SAVE, _run


def annotate(root, project):
    doc = ezdxf.readfile(root/"layout.dxf")
    ms = doc.modelspace()
    plan = project.package.dc.plan
    x0, y0, x1, y1 = plan.site.roof.bounds
    scale = min(1100/(x1-x0), 550/(y1-y0))
    drawing = (root/"plan.svg").read_text(encoding="utf-8")
    additions = []
    counts = {}
    for layer, color, key in (("PV-TABLE", 3, "extent_mm"), ("PV-BAY", 6, "bays")):
        doc.layers.add(layer, color=color)
        counts[layer] = 0
        for b in project.blocks:
            regions = b[key] if key == "bays" else [b[key]]
            for bounds in regions:
                ms.add_lwpolyline(list(box(*bounds).exterior.coords)[:-1],
                                  close=True, dxfattribs={"layer": layer})
                counts[layer] += 1
                x, y, right, top = bounds
                a = 560+(x-(x0+x1)/2)*scale
                c = 285-(top-(y0+y1)/2)*scale
                stroke = "#9c3d76" if key == "bays" else "#0a676b"
                dash = "7 4" if key == "bays" else "none"
                additions.append(f'<rect x="{a}" y="{c}" width="{(right-x)*scale}" '
                                 f'height="{(top-y)*scale}" fill="none" stroke="{stroke}" '
                                 f'stroke-width="2" stroke-dasharray="{dash}"/>')
    doc.saveas(root/"layout.dxf")
    revised = drawing.replace("</svg>", "".join(additions)+"</svg>")
    (root/"plan.svg").write_text(revised, encoding="utf-8")
    return drawing, revised, counts


def network(root, project):
    doc = ezdxf.new("R2010", units=4)
    ms = doc.modelspace()
    layers = {"SYS-BUS": 7, "SYS-DC": 2, "SYS-AC": 4, "SYS-DEVICE": 5,
              "SYS-PROTECT": 3, "SYS-TEXT": 7}
    for layer, color in layers.items():
        doc.layers.add(layer, color=color)
    rows = project.review["branches"]
    height = 172+len(rows)*72
    svg = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1240 {height}">',
           '<g font-family="Arial,sans-serif" text-anchor="middle" fill="#16304a">']

    def label(x, y, s, size=15):
        ms.add_text(s, height=size*.65, dxfattribs={"layer": "SYS-TEXT"}).set_placement(
            (x, height-y), align=TextEntityAlignment.MIDDLE_CENTER)
        svg.append(f'<text x="{x}" y="{y+size*.34}" font-size="{size}" '
                   f'font-weight="600">{escape(s)}</text>')

    def device(x, y, w, first, second, protection=False):
        layer = "SYS-PROTECT" if protection else "SYS-DEVICE"
        fill = "#fff1d9" if protection else "#e7f4f4"
        ms.add_lwpolyline([(a, height-b) for a, b in
                           ((x, y-27), (x+w, y-27), (x+w, y+27), (x, y+27))],
                          close=True, dxfattribs={"layer": layer})
        svg.append(f'<rect x="{x}" y="{y-27}" width="{w}" height="54" rx="5" '
                   f'fill="{fill}" stroke="#546671"/>')
        label(x+w/2, y-10, first)
        label(x+w/2, y+11, second, 13)

    def wire(x, y, end, stop, layer="SYS-AC"):
        ms.add_line((x, height-y), (end, height-stop), dxfattribs={"layer": layer})
        color = {"SYS-BUS": "#1c3548", "SYS-DC": "#ab5912", "SYS-AC": "#047973"}[layer]
        svg.append(f'<path d="M{x} {y} L{end} {stop}" stroke="{color}" stroke-width="3"/>')

    label(232, 24, "DC   /   ARRAY & STORAGE")
    label(728, 24, "AC   /   BRANCHES")
    label(1100, 24, "PCC   /   GRID")
    bottom = 73+len(rows)*72
    wire(930, 73, 930, bottom, "SYS-BUS")
    wire(930, 73, 997, 73)
    device(997, 73, 226, "Q0    /    SPD AC*", "MAIN + METER*", True)
    wire(1110, 100, 1110, 135)
    device(997, 162, 226, "GRID    /    3P", f'{project.grid.voltage_ln_v} V L-N')
    for index, row in enumerate(rows):
        name = row["id"]
        y = 73+72*index
        qty = row["units"]
        if name.startswith("INV"):
            ids = [c.label for c in project.package.dc.circuits if c.inverter == name]
            device(10, y, 156, "PV", " + ".join(ids))
            device(212, y, 202, "QS   /   SPD DC*", "gPV*   /   per input", True)
            wire(166, y, 212, y, "SYS-DC")
            wire(414, y, 454, y, "SYS-DC")
        elif name == "PCS":
            device(10, y, 156, "BESS", f"{project.grid.battery.usable_wh/1000:g} kWh")
            device(212, y, 202, "BMS + QDC*", "DC protection*", True)
            wire(166, y, 212, y, "SYS-DC")
            wire(414, y, 454, y, "SYS-DC")
        else:
            device(212, y, 202, "EMS   /   EV", f"limit {project.grid.ev.controller_limit_w/1000:g} kW")
            label(432, y, "...", 12)
        device(454, y, 176, name+"  /  "+row["phase"], f"{qty} x {row['unit_w']/1000:g} kW")
        wire(630, y, 665, y)
        title = f"{qty} x QF + RCD*" if name == "EV" else f"QF-{name}   /   RCD*"
        device(665, y, 212, title, f"{row['breaker_ma']/1000:g} A   /   {row['breaking_a']/1000:g} kA", True)
        wire(877, y, 930, y)
    device(665, bottom, 212, "SITE LOADS", "existing circuits")
    wire(877, bottom, 930, bottom)
    label(619, bottom+67, "FUNCTIONAL GROUPS ONLY    /    * REVIEW REQUIRED    /    NO CONSTRUCTION USE", 16)
    svg.append("</g></svg>")
    result = "".join(svg)
    zoom.extents(ms)
    doc.saveas(root/"network.dxf")
    (root/"network.svg").write_text(result, encoding="utf-8")
    return result, {layer: sum(e.dxf.layer == layer for e in ms) for layer in layers}


def native_network(root, exe, site_counts, network_counts):
    _run(exe, root/"network.dxf", SAVE.replace("layout.dwg", "network.dwg"))
    for stem, counts in (("layout", site_counts), ("network", network_counts)):
        path = root/(stem+".dwg")
        with path.open("rb") as f:
            if f.read(6) != b"AC1032":
                raise ValueError("Invalid native header")
        script = '(defun pvq (layer / s) (setq s (ssget "_X" (list (cons 8 layer)))) (if s (sslength s) 0))\n'
        values = ''.join(f' "," (itoa (pvq "{layer}"))' for layer in counts)
        script += '(princ (strcat "PVSYS=" (itoa (getvar "INSUNITS"))'+values+' "!"))\n_.QUIT\n_Y\n'
        raw = _run(exe, path, script)
        text = raw.decode("utf-16-le" if b"\x00" in raw else "ascii", "replace")
        expected = ",".join(map(str, [4, *counts.values()]))
        if set(re.findall(r"PVSYS=([0-9,]+)!", text)) != {expected}:
            raise ValueError("System layer readback failed")
