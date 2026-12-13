import asyncio
import csv
from importlib.util import find_spec
import json
import os
from pathlib import Path
import tempfile
import unittest
from xml.etree import ElementTree

import ezdxf

from autocad_pv_mcp.bundle import deliver
from autocad_pv_mcp.engineering import engineer, select
from autocad_pv_mcp.peers import snapshots, reconcile
from autocad_pv_mcp.singleline import check_single
from examples.engineering_demo import CASE, SITES, CABLE, PRICES, fixtures, plan


class EngineeringTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plan = plan()
        cls.pkg = engineer(cls.plan, CASE, SITES, CABLE, PRICES)
        cls.limits = CASE.limits(cls.plan)

    def test_voltage_and_capacity(self):
        self.assertEqual(self.limits.voc_cold_mv, 59138)
        self.assertEqual(self.limits.bounds(), (3, 10))
        self.assertEqual(len(self.pkg.dc.positions), 4)
        self.assertEqual([len(c.ids) for c in self.pkg.dc.circuits], [10]*8)
        cold = CASE.model_copy(update={"min_cell_c": -30})
        self.assertLess(cold.limits(self.plan).bounds()[1], 10)

    def test_incompatible_inputs(self):
        for key, value in (("module", "TSM-445NEG9R.28"), ("inverter", "unknown"),
                           ("vmp_max_mv", 44000), ("imp_max_ma", 13000),
                           ("envelope_width_mm", 300), ("isc_design_ma", 9000)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                CASE.model_copy(update={key: value}).limits(self.plan).bounds()

    def test_drop_and_allowances(self):
        c = self.pkg.cables[0]
        self.assertEqual((c["area_mm2"], c["installed_mm"]), (4, c["xy_ends_mm"]+8000))
        # 11 A x (5.09 ohm/km x 0.014713 km x 1.25 + 0.050 ohm)
        self.assertEqual(c["drop_mv"], 1580)
        self.assertEqual(c["vmp_received_min_mv"], 355000-1580)
        first = self.pkg.dc.circuits[0]
        s = CABLE.model_copy(update={"iz4_ma": 14499})
        self.assertEqual(select(first, self.limits, s)["area_mm2"], 6)
        for changes in ({"drop_limit_bp": 1}, {"iz4_ma": 0, "iz6_ma": 0}):
            with self.assertRaisesRegex(ValueError, "eligible"):
                select(first, self.limits, CABLE.model_copy(update=changes))
        with self.assertRaisesRegex(ValueError, "eligible"):
            select(first, self.limits.model_copy(update={"mppt_min_mv": 354000}), CABLE)

    def test_takeoff(self):
        self.assertEqual(self.pkg.summary()["net_pln_gr"], 7501700)
        self.assertEqual([r["quantity"] for r in self.pkg.lines], [80, 4, 94, 46, 80, 80, 1])
        bare = engineer(self.plan, CASE, SITES, CABLE)
        self.assertIsNone(bare.summary()["net_pln_gr"])
        self.assertTrue(all(r["net_gr"] is None for r in bare.lines))
        self.assertEqual(bare.summary()["peers"], dict(pvsol="absent", pvmanager="absent"))

    def test_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)/deliver(self.pkg, tmp)
            self.assertEqual(len(list(root.iterdir())), 13)
            with (root/"bom.csv").open(encoding="utf-8") as f:
                self.assertEqual(sum(int(r["net_gr"]) for r in csv.DictReader(f)), 7501700)
            report = (root/"report.html").read_text(encoding="utf-8")
            self.assertIn("Ceny fikcyjne", report)
            self.assertIn("75 017,00", report)
            self.assertEqual(json.loads((root/"engineering.json").read_text())["summary"],
                             json.loads(json.dumps(self.pkg.summary())))
            tree = ElementTree.parse(root/"single-line.svg")
            self.assertEqual(len(tree.findall(".//{*}path")), 8)
            doc = ezdxf.readfile(root/"single-line.dxf")
            self.assertFalse(doc.audit().has_errors)
            self.assertEqual(len(doc.modelspace().query("TEXT")), 45)
            self.assertEqual(len(doc.modelspace().query("LINE")), 8)

    def test_bad_readback(self):
        check_single(b"PVMCP_SLD=4,8,8,4,45!", 8, 4)
        for raw in (b"", b"PVMCP_SLD=4,8,7,4,45!", b"PVMCP_SLD=6,8,8,4,45!"):
            with self.assertRaises(ValueError):
                check_single(raw, 8, 4)

    def test_missing_peer_fields(self):
        for bad in ({"summary": {}}, {"sav": {}}, {"verification": {"matches": True}}):
            with self.assertRaises(ValueError):
                reconcile(self.pkg.dc, bad)
        for export, digest in (("demo.sav", None), (None, "0"*64), ("demo.sav", "invalid")):
            with self.assertRaises(ValueError):
                asyncio.run(snapshots(None, export, digest))

    @unittest.skipUnless(find_spec("pvprj_mcp") and find_spec("pvmanager_mcp"), "optional peers")
    def test_companion_protocol(self):
        with tempfile.TemporaryDirectory() as d:
            project, sav, digest = fixtures(d)
            ref = asyncio.run(snapshots(project, sav, digest))
            expected = dict(pvsol="count_and_topology_only", pvmanager="file_identity_only")
            self.assertEqual(reconcile(self.pkg.dc, ref), expected)
            ref["wiring"]["string_layout"].reverse()
            with self.assertRaises(ValueError):
                reconcile(self.pkg.dc, ref)
            with self.assertRaises(ValueError):
                asyncio.run(snapshots(None, sav, "0"*64))

    @unittest.skipUnless(os.name == "nt" and os.getenv("PV_TEST_CONSOLE"), "optional AutoCAD")
    def test_checked_dwgs(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)/deliver(self.pkg, d, Path(os.environ["PV_TEST_CONSOLE"]))
            self.assertEqual({p.name for p in folder.glob("*.dwg")}, {"layout.dwg", "single-line.dwg"})
