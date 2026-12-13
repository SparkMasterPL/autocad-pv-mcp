"""Write a complete preliminary review set into one new private directory."""
import csv
import json
from pathlib import Path

from .engineering import MODULES, INVERTERS, CABLES
from .native import convert
from .report import export_set
from .singleline import diagram, convert_single


def money(gr):
    if gr is None:
        return "—"
    return f"{gr//100:,}".replace(",", " ") + f",{gr%100:02d}"


def appendix(pkg, drawing):
    spec, case = pkg.settings, pkg.case
    s = pkg.summary()
    note = {"example": "Ceny fikcyjne · przykład obliczeniowy",
            "operator": "Ceny wprowadzone przez operatora",
            "unpriced": "Brak cennika · tylko przedmiar"}[s["price_basis"]]
    costs = "".join(f'<tr><td>{r["item"]}</td><td>{r["quantity"]}</td><td>{r["unit"]}</td>'
                    f'<td>{money(r["rate_gr"])}</td><td>{money(r["net_gr"])}</td></tr>'
                    for r in pkg.lines)
    cable_rows = "".join(f'<tr><td>{r["string"]}</td><td>{r["xy_ends_mm"]/1000:.3f}</td>'
                         f'<td>{r["installed_mm"]/1000:.3f}</td><td>{r["area_mm2"]}</td>'
                         f'<td>{r["iz_ma"]/1000:g}</td><td>{r["drop_mv"]/1000:.3f}</td>'
                         f'<td>{r["drop_percent"]:.3f}</td></tr>' for r in pkg.cables)
    sol = "liczba modułów i topologia zgodne" if s["peers"]["pvsol"] != "absent" else "bez pliku"
    manager = "zgodny SHA-256 i znacznik EXCH" if s["peers"]["pvmanager"] != "absent" else "bez pliku"
    return f"""<section><header><span>PV / 03 &nbsp; SCHEMAT JEDNOKRESKOWY DC</span>
<span>KONCEPCJA · DO WERYFIKACJI</span></header>
{drawing}
<p>Linia oznacza obwód DC. Długość obejmuje sumę żył wraz z dodatkami, przed zapasem zakupowym.
Schemat funkcjonalny pomija aparaturę, uziemienie, ochronę i połączenia AC.</p>
<p>PV*SOL — {sol}. PV Manager — {manager}. Porównanie nie potwierdza uzysku ani położenia modułów.</p>
</section><section><header><span>PV / 04 &nbsp; PRZEWODY I PRZEDMIAR</span>
<span>{note}</span></header>
<h2>Przewody DC · limit spadku {spec.drop_limit_bp/100:g}%</h2>
<table><thead><tr><th>String</th><th>Trasy XY [m]</th><th>Po dodatkach [m]</th><th>mm²</th>
<th>Iz [A]</th><th>ΔU [V]</th><th>ΔU [%]</th></tr></thead><tbody>{cable_rows}</tbody></table>
<p>Dodatki na string — 2 × {spec.extra_per_end_mm/1000:g} m oraz {spec.jumper_per_string_mm/1000:g} m mostków.
Rezystancja przewodu względem 20°C × {spec.resistance_permille/1000:g}.
Pozostała rezystancja pętli {spec.other_loop_mohm} mΩ.
Temperatura minimalna ogniwa {case.min_cell_c}°C, margines Voc {case.voc_margin_permille/10:g}%.</p>
<h2>Przedmiar · PLN netto</h2>
<table><thead><tr><th>Pozycja</th><th>Ilość</th><th>Jedn.</th><th>Cena jednostkowa</th><th>Wartość</th>
</tr></thead><tbody>{costs}</tbody></table>
<p>Zapas zakupowy przewodów {spec.spare_pct}% z zaokrągleniem w górę osobno dla każdego przekroju.
<b>Suma wycenionych pozycji netto &nbsp; {money(s['net_pln_gr'])}</b></p>
<aside>{note}. Zakres ograniczony do podanych pozycji. Zweryfikuj długości fabrycznych przewodów,
mostki, obciążalność po korektach, temperaturę, zgodność złącz i wymagania producentów.
Schemat i przedmiar nie są podstawą wykonania ani zamówienia.</aside></section>"""


def deliver(pkg, output, console=None):
    folder = export_set(pkg.dc, output)
    root = Path(output).resolve() / folder
    drawing = diagram(root, pkg)
    for name, rows in (("cables.csv", pkg.cables), ("bom.csv", pkg.lines)):
        with (root/name).open("x", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    evidence = dict(summary=pkg.summary(), case=pkg.case.model_dump(),
                    settings=pkg.settings.model_dump(), cable_options=CABLES,
                    module=MODULES[pkg.case.module], inverter=INVERTERS[pkg.case.inverter],
                    prices=pkg.prices.model_dump() if pkg.prices else None)
    (root/"engineering.json").write_text(json.dumps(evidence, indent=2), encoding="utf-8")
    report = root/"report.html"
    html = report.read_text(encoding="utf-8").replace("</html>", appendix(pkg, drawing)+"</html>")
    html = html.replace("</style>", "th:first-child,td:first-child{text-align:left}"
                        "@media print{body{font-size:14px}th,td{padding:5px}h2{margin:12px 0}}"
                        "</style>")
    report.write_text(html, encoding="utf-8")
    if console:
        convert(pkg.dc.plan, root, console, pkg.dc)
        convert_single(root, console, pkg.dc)
    return folder
