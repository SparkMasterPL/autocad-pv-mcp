"""Synthetic roof with real catalog references and fictional site inputs and prices."""
from hashlib import sha256
import json
from pathlib import Path
from tempfile import mkdtemp
from zipfile import ZipFile

from autocad_pv_mcp.dc import Position
from autocad_pv_mcp.engineering import CableStudy, Prices, Scenario, engineer
from autocad_pv_mcp.drawing import demo
from autocad_pv_mcp.layout import compare

CASE = Scenario(module="TSM-450NEG9R.28", inverter="SUN2000-6KTL-L1", min_cell_c=-15,
                voc_margin_permille=20, vmp_min_mv=35500, vmp_max_mv=51000,
                imp_max_ma=11000, isc_design_ma=14500, envelope_width_mm=1200,
                envelope_height_mm=800, route_clearance_mm=120)
SITES = [Position(x_mm=x, y_mm=550) for x in (2000, 7000, 12000, 18500)]
CABLE = CableStudy(iz4_ma=23000, iz6_ma=30000, resistance_permille=1250,
                   drop_limit_bp=50, extra_per_end_mm=2500, jumper_per_string_mm=3000,
                   other_loop_mohm=50, spare_pct=10)
PRICES = Prices(basis="example", module_gr=32000, inverter_gr=420000, cable4_gr_m=320,
                cable6_gr_m=470, mounting_gr_module=19000, labor_gr_module=18000,
                other_gr_total=250000)


def plan():
    return compare(demo(), 1134, 1762, 450, 600, 300, 20, 40)[0]


def arguments():
    return dict(case=CASE.model_dump(), candidates=[p.model_dump() for p in SITES],
                settings=CABLE.model_dump(), prices=PRICES.model_dump())


def fixtures(folder):
    # Minimal reader fixtures only. Neither file is a usable vendor simulation.
    folder = Path(folder)
    project = folder / "test.pvprj"
    sav = folder / "test.sav"
    modules = "".join(f"<Module><SignaturXML>M{i}</SignaturXML></Module>" for i in range(80))
    wiring = ""
    for inv in range(4):
        wiring += "<WechselRichter>"
        for mppt in range(2):
            wiring += "<MPP_Tracker><Strang>"
            start = 20*inv+10*mppt
            for i in range(start, start+10):
                wiring += f"<Modul><Zugehoerigkeit><GUID_Modul>M{i}</GUID_Modul></Zugehoerigkeit></Modul>"
            wiring += "</Strang></MPP_Tracker>"
        wiring += "</WechselRichter>"
    with ZipFile(project, "x") as z:
        z.writestr("Project.xml", "<PVData><PVModule><Modulfelder><Modulanzahl><Value>80</Value>"
                   "</Modulanzahl></Modulfelder></PVModule></PVData>")
        z.writestr("Visu3D/GeometrischeDaten.xml", "<VerschDatenGesamt><Szene><ModulFormation>"
                   + modules + "</ModulFormation></Szene></VerschDatenGesamt>")
        z.writestr("Visu3D/Modul_Verschaltung.xml", "<Modulverschaltung_PVSol><Verschaltung>"
                   "<TeilAnlage>" + wiring + "</TeilAnlage></Verschaltung></Modulverschaltung_PVSol>")
    payload = bytes(32) + b"EXCH-synthetic"
    with sav.open("xb") as f:
        f.write(payload)
    return project, sav, sha256(payload).hexdigest()


if __name__ == "__main__":
    folder = Path(mkdtemp(prefix="synthetic-", dir="."))
    project, sav, digest = fixtures(folder)
    print(json.dumps(engineer(plan(), CASE, SITES, CABLE, PRICES).summary(), indent=2))
    print(project, sav, digest)
