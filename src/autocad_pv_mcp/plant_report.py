"""Coordinated plant review set. Preserve the underlying DC package."""
import csv
import json
from pathlib import Path

from .bundle import deliver
from .native import convert
from .network import annotate, network, native_network
from .singleline import convert_single


def inventory(p):
    rows = [dict(item=r["item"], quantity=r["quantity"], unit=r["unit"]) for r in p.package.lines
            if r["item"] not in ("Konstrukcja", "Montaż", "Pozostałe koszty")]
    rows.append(dict(item="Carport" if p.field.kind == "carport" else "Stół PV",
                     quantity=len(p.blocks), unit="kpl."))
    b, ev = p.grid.battery, p.grid.ev
    if b:
        rows.append(dict(item=f"BESS + PCS, {b.usable_wh} Wh, {b.discharge_w} W", quantity=1, unit="kpl."))
    if ev:
        rows.append(dict(item=f"EV {ev.each_w} W", quantity=ev.points, unit="pkt."))
        rows.append(dict(item="Sterowanie mocą EV", quantity=1, unit="kpl."))
    return rows


def protections(p):
    rows = []
    for c in p.package.dc.circuits:
        rows.append(dict(circuit=c.label, parent=c.inverter, review="QS / SPD DC / gPV",
                         scope="DC PV", status="VERIFY", units=1,
                         voc_mv=len(c.ids)*p.package.dc.limits.voc_cold_mv))
    for branch in p.review["branches"]:
        rows.append(dict(circuit=branch["id"], parent="AC", review="QF / RCD",
                         scope="AC", status=branch["checks"], units=branch["units"], voc_mv=""))
    if p.grid.battery:
        rows.append(dict(circuit="BESS", parent="PCS", review="BMS / QDC", scope="DC BESS",
                         status="VERIFY", units=1, voc_mv=""))
    rows.append(dict(circuit="PCC", parent="GRID", review="Q0 / SPD AC", scope="AC",
                     status="VERIFY", units=1, voc_mv=""))
    return rows


def table(head, body):
    cols = "".join(f"<th>{c}</th>" for c in head.split("|"))
    lines = "".join("<tr>"+"".join(f"<td>{v}</td>" for v in row)+"</tr>" for row in body)
    return f"<table><thead><tr>{cols}</tr></thead><tbody>{lines}</tbody></table>"


def pages(p, diagram):
    g = p.grid
    s = p.summary()
    b = g.battery
    e = g.ev
    flags = ", ".join(s["flags"]) or "Brak przekroczeń w sprawdzonym zakresie"
    if "UNMANAGED_TOTAL" in s["flags"]:
        flags = f"Przekroczenie po utracie sterowania EV o {(s['unmanaged_w']-g.import_limit_w)/1000:g} kW · {flags}"
    structure = "Wiata parkingowa" if p.field.kind == "carport" else "Instalacja gruntowa"
    layout = table("Stół|Moduły|Wymiary rzutu [mm]|Wznios [mm]|Stanowiska", [
        (r["table"], r["first"]+" – "+r["last"],
         f"{x2-x1:g} × {y2-y1:g}", r["rise_mm"], len(r["bays"]))
        for r in p.blocks for x1, y1, x2, y2 in [r["extent_mm"]]])
    flows = []
    for name, title, lim, phase in (
            ("import", "Pobór z limitem EV" if e else "Pobór", g.import_limit_w, g.import_phase_limit_w),
            ("unmanaged", "Pobór bez sterowania EV", g.import_limit_w, g.import_phase_limit_w),
            ("export", "Oddawanie do sieci", g.export_limit_w, g.export_phase_limit_w)):
        if name+"_w" in s:
            flows.append((title, *s[name+"_phases_w"], phase, s[name+"_w"], lim, lim-s[name+"_w"]))
    grid = table("Scenariusz [W]|L1|L2|L3|Limit na fazę|Razem|Limit|Rezerwa", flows)
    ac = table("Obwód|Fazy|Liczba|W/szt.|Min. A|Ib [A]|In [A]|Iz [A]|Icn/Icu [kA]|Ik [kA]", [
        (r["id"], r["phase"], r["units"], r["unit_w"],
         *(f'{r[k]/1000:g}' for k in ("minimum_ma", "design_ma", "breaker_ma", "ampacity_ma",
                                      "breaking_a", "fault_a"))) for r in p.review["branches"]])
    storage = (f"Magazyn {b.usable_wh/1000:g} kWh użytkowych. Ładowanie {b.charge_w/1000:g} kW, "
               f"rozładowanie {b.discharge_w/1000:g} kW. Idealny czas przy pełnej mocy "
               f"{s['ideal_minutes']} min, bez strat i rezerwy." if b else "Bez magazynu.")
    ev = (f"Ładowanie EV {e.points} × {e.each_w/1000:g} kW. Limit grupowy "
          f"{e.controller_limit_w/1000:g} kW." if e else "Bez ładowarek.")
    bars = []
    peak = max(max(row[5], row[6]) for row in flows)
    for title, *_, power, limit, reserve in flows:
        color = "#ae4619" if reserve < 0 else "#066b70"
        bars.append(f'<div class="flow"><strong>{title}</strong>'
                    f'<div class="axis"><div style="width:{power*100/peak}%;background:{color}"></div>'
                    f'<i style="left:{limit*100/peak}%"></i></div>'
                    f'<b style="color:{color}">{power/1000:g} / {limit/1000:g} kW</b></div>')
    return f"""<section><header><span>PV / 05 &nbsp; UKŁAD ELEKTRYCZNY AC I DC</span>
<span>KONCEPCJA · DO WERYFIKACJI</span></header>
<h2>Przyłącze i grupy funkcjonalne</h2><div class="energy">{diagram}</div>
<h2>Moc w punkcie przyłączenia · obciążenie i limit</h2>{"".join(bars)}
<p>Gałęzie PV odpowiadają obwodom ze strony 3. Żółte pola grupują funkcje ochronne.
Gwiazdka oznacza konieczność weryfikacji zastosowania, parametrów i lokalizacji.
SPD przedstawiono opisowo. Rysunek nie określa sposobu podłączenia aparatów.</p>
<p>{storage} {ev}</p></section>
<section><header><span>PV / 06 &nbsp; BILANS I WERYFIKACJA</span><span>{structure.upper()}</span></header>
<h2>{structure} · nachylenie {p.field.tilt_deg}° w kierunku +Y</h2>{layout}
<p>Wymiary rzutu zaokrąglono w górę do mm. Zielony obrys obejmuje cały stół.
Linie przerywane w kolorze fioletowym wyznaczają miejsca pod wiatą, jeśli występują.</p>
<h2>Bilans mocy czynnej</h2>{grid}
<p>Pobór obejmuje maksymalne obciążenie obiektu i ładowanie przy zerowej generacji.
Eksport łączy moc AC falowników i rozładowanie przy minimalnym poborze obiektu bez EV.
Bilans całkowity kompensuje fazy. Kolumny faz pomijają przepływ przeciwny i zaokrąglają w górę.</p>
<aside><b>{flags}</b> · Ujemna rezerwa oznacza przekroczenie limitu.
Zweryfikuj zachowanie sterowania po utracie komunikacji oraz ograniczenia każdej fazy.</aside>
<h2>Wstępne sprawdzenie zabezpieczeń obwodów AC</h2>{ac}
<p>Min. A wynika z mocy czynnej przy {g.voltage_ln_v} V względem N, cos φ = 1 i równym podziale
dla 3P. Sprawdzono Ib ≥ Min. A, Ib ≤ In ≤ Iz i zdolność wyłączania względem podanego Ik.
Wartości wprowadził operator. Każdy punkt EV ma osobny obwód.</p>
<p>Projektant weryfikuje układ sieci, uziemienie, prądy zwarcia, ochronę przed porażeniem,
selektywność, RCD i detekcję DC, SPD i ochronę odgromową, rozłączanie DC, prąd wsteczny,
wymagania BMS i ochronę pożarową. Rejestr kontroli zawiera plik protection.csv.</p>
<p>Zakres pomija ocenę konstrukcji, przejazdów, słupów, gruntu, zacienienia i uzysków.
Przedmiar PV na stronie 4 nie wycenia wiaty, magazynu, EV ani aparatury AC.</p></section>"""


def export_plant(p, output, console=None):
    folder = deliver(p.package, output)
    root = Path(output)/folder
    old, plan, counts = annotate(root, p)
    schematic, layers = network(root, p)
    for name, data in (("equipment", inventory(p)), ("protection", protections(p))):
        with (root/(name+".csv")).open("x", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(data[0]))
            writer.writeheader()
            writer.writerows(data)
    details = dict(summary=p.summary(), grid=p.grid.model_dump(), field=p.field.model_dump(),
                   tables=p.blocks, **p.review)
    (root/"plant.json").write_text(json.dumps(details, indent=2), encoding="utf-8")
    page = root/"report.html"
    html = page.read_text(encoding="utf-8")
    if html.count(old) != 1 or html.count("</html>") != 1:
        raise ValueError("Unexpected report structure")
    html = html.replace(old, plan).replace("Obrys modułu", "Rzut modułu")
    html = html.replace("</html>", pages(p, schematic)+"</html>")
    html = html.replace("</style>", ".energy svg{height:auto;max-height:133mm}"
                        ".flow{display:grid;grid-template-columns:24% 1fr 18%;gap:16px;"
                        "align-items:center;margin:10px 0}.axis{position:relative;background:#edf2f6}"
                        ".axis div{height:13px}.axis i{position:absolute;height:21px;width:2px;"
                        "background:#16293f;top:-4px}.flow b{text-align:right}"
                        "@media print{section:last-of-type{font-size:13px}}"
                        "@media screen and (max-width:760px){body{margin:8px}section{overflow-x:auto}}"
                        "</style>")
    html = html.replace("Przedmiar · PLN netto", "Przedmiar PV · bez wyceny")
    page.write_text(html, encoding="utf-8")
    if console:
        convert(p.package.dc.plan, root, console, p.package.dc)
        convert_single(root, console, p.package.dc)
        native_network(root, console, counts, layers)
    return folder
