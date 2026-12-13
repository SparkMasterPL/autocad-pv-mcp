"""Generate a CAD overlay and a standalone, printable review set."""
import csv
import json
from pathlib import Path

import ezdxf
from ezdxf import zoom
from ezdxf.enums import TextEntityAlignment

from .drawing import export

PALETTE = ("066B70", "395AB2", "8A4AA3", "AB4C0E", "467229", "B52D55")


def overlay(path, dc):
    doc = ezdxf.readfile(path)
    space = doc.modelspace()
    for name, color in (("PV-INV", 3), ("PV-STRING", 2), ("PV-RUN", 6), ("PV-ID", 7)):
        doc.layers.add(name, color=color)

    def label(text, xy, height):
        space.add_text(text, height=height, dxfattribs={"layer": "PV-ID"}).set_placement(
            xy, align=TextEntityAlignment.MIDDLE_CENTER)

    for i, p in enumerate(dc.positions, 1):
        space.add_lwpolyline(list(p.envelope(dc.limits).exterior.coords)[:-1],
                             close=True, dxfattribs={"layer": "PV-INV"})
        label(f"INV{i}", p.xy, min(dc.limits.envelope_height_mm/4, dc.limits.envelope_width_mm/6))
    mapping = {}
    for c in dc.circuits:
        for i, key in enumerate(c.ids, 1):
            mapping[key] = f"{c.label}-{i:02d}"
        for layer, points in (("PV-STRING", c.chain), ("PV-RUN", c.first), ("PV-RUN", c.last)):
            space.add_lwpolyline(points, dxfattribs={"layer": layer})
    for key, x, y, w, h, _ in dc.plan.rows():
        label(mapping[key], (x+w/2, y+h*0.68), min(w/7, h/6))
    zoom.extents(space)
    doc.saveas(path)


def svg(dc):
    xmin, ymin, xmax, ymax = dc.plan.site.roof.bounds
    scale = min(1100/(xmax-xmin), 550/(ymax-ymin))

    def xy(x, y):
        return 560 + (x-(xmin+xmax)/2)*scale, 285 - (y-(ymin+ymax)/2)*scale

    def pts(path):
        return " ".join("%.3f,%.3f" % xy(*p) for p in path)

    out = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1120 570">']
    for layer, polygon in dc.plan.outlines():
        if layer != "PV-MODULE":
            color = "#f3f6f9" if layer == "PV-ROOF" else "#ffbd83"
            out.append(f'<polygon points="{pts(polygon)}" fill="{color}" stroke="#43546a"/>')
    colors = {}
    for i, c in enumerate(dc.circuits):
        color = "#" + PALETTE[i % len(PALETTE)]
        for j, key in enumerate(c.ids, 1):
            colors[key] = (color, f"{c.label}-{j:02d}")
    labels = []
    for key, x, y, w, h, _ in dc.plan.rows():
        color, code = colors[key]
        a, b = xy(x, y+h)
        out.append(f'<rect x="{a}" y="{b}" width="{w*scale}" height="{h*scale}" '
                   f'stroke="{color}" fill="{color}" fill-opacity=".09"/>')
        a, b = xy(x+w/2, y+h*0.70)
        size = min(12, w*scale/5, h*scale/4)
        labels.append(f'<text x="{a}" y="{b}" font-size="{size}" stroke="white" stroke-width="2.8" paint-order="stroke" fill="{color}">{code}</text>')
    for i, c in enumerate(dc.circuits):
        color = "#" + PALETTE[i % len(PALETTE)]
        for line, dash in ((c.chain, "none"), (c.first, "6 3"), (c.last, "6 3")):
            out.append(f'<polyline points="{pts(line)}" stroke="{color}" stroke-width="2" '
                       f'stroke-dasharray="{dash}" fill="none"/>')
    for i, pos in enumerate(dc.positions, 1):
        points = pts(pos.envelope(dc.limits).exterior.coords)
        out.append(f'<polygon fill="#16293f" points="{points}"/>')
        a, b = xy(*pos.xy)
        labels.append(f'<text x="{a}" y="{b+4}" font-size="12" fill="white">INV{i}</text>')
    out.append('<g font-family="Arial,sans-serif" text-anchor="middle" font-weight="bold">')
    return "".join(out+labels+["</g></svg>"])


def report(dc, rows, preview):
    s = dc.summary()
    lines = []
    for i, r in enumerate(rows):
        color = PALETTE[i % len(PALETTE)]
        lines.append(f'<tr><th style="color:#{color}">{r["string"]}</th>'
                     + "".join(f"<td>{v}</td>" for v in list(r.values())[1:]) + "</tr>")
    names = {
        "voc_cold_mv": ("Voc modułu na zimno", "V"),
        "vmp_min_mv": ("Vmp modułu min", "V"),
        "vmp_max_mv": ("Vmp modułu max", "V"),
        "imp_max_ma": ("Imp modułu max", "A"),
        "isc_design_ma": ("Isc obliczeniowe", "A"),
        "dc_ceiling_mv": ("Granica DC", "V"),
        "mppt_min_mv": ("MPPT min", "V"),
        "mppt_max_mv": ("MPPT max", "V"),
        "input_max_ma": ("Limit prądu wejścia", "A"),
        "input_isc_max_ma": ("Limit Isc wejścia", "A"),
        "dc_capacity_wp": ("Limit mocy pola na falownik", "Wp"),
        "trackers": ("Niezależne MPPT na falownik", ""),
        "envelope_width_mm": ("Szerokość strefy falownika", "mm"),
        "envelope_height_mm": ("Wysokość strefy w rzucie", "mm"),
        "route_clearance_mm": ("Odstęp trasy od granic", "mm"),
    }
    limits = ""
    for k, v in dc.limits.model_dump().items():
        label, unit = names[k]
        value = f"{v/1000:g}" if unit in ("V", "A") else str(v)
        limits += f"<li>{label} <b>{value} {unit}</b></li>"
    positions = "".join(f"<li>{p['id']} · X {p['xy_mm'][0]} / Y {p['xy_mm'][1]} mm</li>"
                        for p in s["inverters"])
    groups = []
    for p in s["inverters"]:
        bank = [r for r in rows if r["inverter"] == p["id"]]
        power = sum(r["dc_wp"] for r in bank)
        routes = "".join(f'<div>{r["string"]} &nbsp; ─── &nbsp; MPPT {r["mppt"]}</div>' for r in bank)
        groups.append(f'<article>{routes}<strong>{p["id"]} · {power/1000:g} kWp</strong></article>')
    edge, exclusion, gx, gy = dc.plan.clearances
    return f"""<!doctype html><html lang="pl"><meta charset="utf-8">
<title>PV · {s['dc_kwp']} kWp · DC</title><style>
@page {{size:A3 landscape;margin:14mm}}
* {{box-sizing:border-box}} body {{font:16px/1.45 Arial,sans-serif;color:#142c43;
margin:2em auto;max-width:1180px;padding:0 20px}} header {{display:flex;justify-content:space-between;
border-bottom:2px solid #142c43;padding-bottom:.6em;letter-spacing:1px;font-weight:bold}}
h1 {{font-size:30px}} b, h2 {{color:#066b70}} svg {{display:block;width:100%;margin:auto}}
table {{border-collapse:collapse;width:100%;font-size:14px}} th,td {{text-align:right;padding:.55em}}
thead {{background:#16293f;color:white}} td,th {{border-bottom:1px solid #d6dee7}}
ul {{columns:3;padding:0;list-style:none}} li {{break-inside:avoid;padding:4px 0}}
.banks {{display:grid;grid-template-columns:repeat(2,1fr);gap:14px}}
article {{border:1px solid #b5c5ce;padding:12px 16px;break-inside:avoid;position:relative;
color:#39506a;font-weight:bold;line-height:1.75}}
strong {{position:absolute;right:12px;top:50%;transform:translateY(-50%);background:#066b70;
color:white;padding:5px 16px}} aside {{border-left:4px solid #d57b36;padding:8px 18px;background:#fff6e8}}
@media print {{body {{margin:0;max-width:none;print-color-adjust:exact}} section {{break-before:page}}
tr {{break-inside:avoid}} svg {{height:190mm}}}}</style>
<header><span>PV / 01 &nbsp; PLAN DC</span><span>KONCEPCJA · DO WERYFIKACJI</span></header>
<h1>{s['dc_kwp']} kWp &nbsp; · &nbsp; {s['modules']} × {s['module_wp']} Wp &nbsp; · &nbsp;
{s['strings']} × {s['series_count']} modułów w szeregu</h1>
{preview}
<p>Linia ciągła łączy środki modułów. Linie przerywane prowadzą do falownika.
Pomarańczowe pola oznaczają wyłączenia. S01-02 oznacza drugi moduł stringu S01.</p>
<p>Rzut XY bez skali wydruku. Obrys modułu {dc.plan.width} × {dc.plan.height} mm.
Odstępy w mm — brzeg ≥ {edge}, wyłączenia &gt; {exclusion}, X {gx}, Y {gy}.</p>
<section><header><span>PV / 02 &nbsp; ZESTAWIENIE DC</span><span>KONCEPCJA · DO WERYFIKACJI</span></header>
<h2>Przypisanie wejść i długości w rzucie</h2><table><thead><tr>
<th>String</th><th>Falownik</th><th>MPPT</th><th>Szt.</th><th>Wp</th><th>Voc zimno [V]</th>
<th>Vmp min [V]</th><th>Vmp max [V]</th><th>W szeregu [m]</th><th>Do początku [m]</th>
<th>Do końca [m]</th></tr></thead><tbody>{''.join(lines)}</tbody></table>
<p>Trasy obu końców do falowników <b>{s['two_end_runs_m']} m</b>.
Pomiędzy środkami modułów <b>{s['chain_m']} m</b>. Długości nie uwzględniają
pionów, zapasu, fabrycznych przewodów i rzeczywistych punktów przyłączenia.</p>
<h2>Schemat przypisania wejść</h2><div class="banks">{''.join(groups)}</div><ul>{positions}</ul>
<h2>Parametry przyjęte do obliczeń</h2><ul>{limits}</ul>
<p>Zakres wynikający z podanych napięć i minimum dwóch modułów w szeregu
wynosi {s['window'][0]}–{s['window'][1]}. Jeden string na niezależny MPPT.
Kolejność i współrzędne zawierają pliki connections.csv oraz routes.csv.</p>
<aside>Dokument roboczy. Przed wykonaniem projektant sprawdza karty urządzeń, temperatury,
orientację i zacienienie, konstrukcję, dostęp serwisowy, punkty przyłączenia, biegunowość,
przekroje, spadki napięć, ochronę, prowadzenie obu przewodów oraz wymagania lokalne.
Trasy mogą przechodzić pod modułami i krzyżować się. Nie służą do zamówienia kabla.</aside>
</section></html>"""


def export_set(dc, output):
    folder = export(dc.plan, output)
    root = Path(output) / folder
    overlay(root / "layout.dxf", dc)
    rows = [c.info(dc.limits, dc.plan.watt) for c in dc.circuits]
    with (root / "strings.csv").open("x", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    with (root / "connections.csv").open("x", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["drawing_id", "module", "string", "order", "inverter", "mppt"])
        for c in dc.circuits:
            for i, key in enumerate(c.ids, 1):
                w.writerow([f"{c.label}-{i:02d}", key, c.label, i, c.inverter, c.tracker])
    with (root / "routes.csv").open("x", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["string", "path", "vertex", "x_mm", "y_mm"])
        for c in dc.circuits:
            for kind, path in (("chain", c.chain), ("first", c.first), ("last", c.last)):
                for i, (x, y) in enumerate(path, 1):
                    w.writerow([c.label, kind, i, x, y])
    preview = svg(dc)
    (root / "plan.svg").write_text(preview, encoding="utf-8")
    (root / "report.html").write_text(report(dc, rows, preview), encoding="utf-8")
    data = dict(summary=dc.summary(), limits=dc.limits.model_dump(),
                edge_exclusion_gapx_gapy_mm=dc.plan.clearances)
    (root / "design.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    return folder
