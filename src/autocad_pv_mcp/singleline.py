"""Common drawing primitives for the DC functional diagram in DXF and SVG."""
from html import escape
import re

import ezdxf
from ezdxf import zoom
from ezdxf.enums import TextEntityAlignment

from .engineering import INVERTERS
from .native import SAVE, _run

VERIFY = """(defun pvq (layer / s) (setq s (ssget "_X" (list (cons 8 layer)))) (if s (sslength s) 0))
(princ (strcat "PVMCP_SLD=" (itoa (getvar "INSUNITS")) "," (itoa (pvq "SLD-ARRAY")) "," (itoa (pvq "SLD-LINK")) "," (itoa (pvq "SLD-INV")) "," (itoa (pvq "SLD-TEXT")) "!"))
_.QUIT
_Y
"""


def check_single(raw, strings, inverters):
    data = raw.decode("utf-16-le" if b"\x00" in raw else "ascii", "replace")
    matches = re.findall(r"PVMCP_SLD=(\d+),(\d+),(\d+),(\d+),(\d+)!", data)
    expected = (4, strings, strings, inverters, 4*strings + 3*inverters + 1)
    if not matches or any(tuple(map(int, row)) != expected for row in matches):
        raise ValueError("Single-line readback mismatch")


def convert_single(root, console, dc):
    out = root / "single-line.dwg"
    if out.exists():
        raise FileExistsError
    _run(console, root / "single-line.dxf", SAVE.replace("layout.dwg", out.name))
    with out.open("rb") as f:
        if f.read(6) != b"AC1032":
            raise ValueError("Unexpected DWG format")
    check_single(_run(console, out, VERIFY), len(dc.circuits), len(dc.positions))


def diagram(root, pkg):
    doc = ezdxf.new("R2010", units=4)
    for layer, color in (("SLD-ARRAY", 4), ("SLD-LINK", 3), ("SLD-INV", 5), ("SLD-TEXT", 7)):
        doc.layers.add(layer, color=color)
    ms = doc.modelspace()
    n = len(pkg.dc.positions)
    height = 72+142*n
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1160 {height}">',
             '<g font-family="Arial,sans-serif" text-anchor="middle" fill="#16293f">']

    def label(x, y, value, size=16):
        ms.add_text(value, height=size*0.68, dxfattribs={"layer": "SLD-TEXT"}).set_placement(
            (x, height-y), align=TextEntityAlignment.MIDDLE_CENTER)
        parts.append(f'<text x="{x}" y="{y+size/3}" font-size="{size}" '
                     f'font-weight="bold">{escape(value)}</text>')

    def rect(layer, x, y, w, h, fill):
        ms.add_lwpolyline([(x, height-y), (x+w, height-y), (x+w, height-y-h), (x, height-y-h)],
                          close=True, dxfattribs={"layer": layer})
        parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="6" '
                     f'fill="{fill}" stroke="#186464" stroke-width="2"/>')

    inv = INVERTERS[pkg.case.inverter]
    label(580, 25, f"DC   /   {pkg.case.module}   /   {pkg.case.inverter}   /   PRELIMINARY", 19)
    for i in range(n):
        bank = [(c, cable) for c, cable in zip(pkg.dc.circuits, pkg.cables, strict=True)
                if c.inverter == f"INV{i+1}"]
        y = 55 + i*142
        rect("SLD-INV", 778, y, 362, 124, "#e5f4f3")
        label(1000, y+30, f"INV{i+1}   /   DC ~ AC", 19)
        label(1000, y+61, pkg.case.inverter)
        label(1000, y+93, f"{inv['ac_w']/1000:g} kW AC   /   AC outside scope", 14)
        for j, (c, cable) in enumerate(bank):
            cy = y + (62 if len(bank) == 1 else 32+60*j)
            rect("SLD-ARRAY", 20, cy-24, 268, 48, "#eff4fa")
            label(154, cy, f"{c.label}    {len(c.ids)} x {pkg.dc.plan.watt} Wp")
            ms.add_line((288, height-cy), (778, height-cy), dxfattribs={"layer": "SLD-LINK"})
            parts.append(f'<path d="M288 {cy} H778" stroke="#066b70" stroke-width="2"/>')
            label(533, cy-14, f"H1Z2Z2-K    {cable['area_mm2']} mm2   /   {cable['installed_mm']/1000:.2f} m")
            label(533, cy+15, f"dU {cable['drop_percent']:.3f}%   /   {cable['drop_mv']/1000:.3f} V", 14)
            label(832, cy, f"MPPT {c.tracker}", 14)
    parts.append("</g></svg>")
    zoom.extents(ms)
    doc.saveas(root / "single-line.dxf")
    result = "".join(parts)
    (root / "single-line.svg").write_text(result, encoding="utf-8")
    return result
