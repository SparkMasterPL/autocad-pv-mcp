import csv
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from xml.etree import ElementTree

import ezdxf

from autocad_pv_mcp.drawing import demo
from autocad_pv_mcp.plant import electrical, Grid, FieldPlan, place, study
from autocad_pv_mcp.plant_report import export_plant
from autocad_pv_mcp.network import native_network
from examples.plant_demo import inputs, arguments


class PlantTests(unittest.TestCase):
    def setUp(self):
        self.site = demo()
        self.params = inputs()
        self.field = self.params["field"]
        self.grid = self.params["grid"]

    def test_tilt_and_identity(self):
        project = study(self.site, **inputs("ground"))
        layout = project.package.dc.plan
        self.assertEqual(layout.height, 1597)
        self.assertEqual(layout.physical_mm, (1134, 1762))
        self.assertEqual([b["first"] for b in project.blocks], ["M0001", "M0011"])
        self.assertEqual({m for c in project.package.dc.circuits for m in c.ids},
                         {m[0] for m in layout.rows()})
        self.assertEqual(len(layout.origins), 20)
        self.assertEqual(project.summary()["dc_kwp"], 9)

    def test_bay_geometry(self):
        project = study(self.site, **self.params)
        self.assertEqual(project.summary()["bays"], 2)
        for k, v in (("depth_mm", 7200), ("count", 3), ("available_height_mm", 2399)):
            with self.subTest(k=k), self.assertRaises(ValueError):
                data = self.field.model_dump()
                data["tables"][0]["bays"][k] = v
                place(self.site, FieldPlan(**data), self.params["case"].module)

    def test_table_guards(self):
        for updates in (dict(kind="ground"), dict(tables=self.field.tables*2),
                        dict(edge_mm=2000), dict(exclusion_mm=250)):
            with self.assertRaises(ValueError):
                place(self.site, self.field.model_copy(update=updates), self.params["case"].module)
        data = arguments()["field"]
        data["tables"][0]["columns"] = 100
        with self.assertRaisesRegex(ValueError, "256"):
            place(self.site, FieldPlan(**data), self.params["case"].module)

    def test_charger_count(self):
        self.params["grid"] = self.grid.model_copy(update={"ev": self.grid.ev.model_copy(
            update={"points": 3})})
        with self.assertRaisesRegex(ValueError, "covered bays"):
            study(self.site, **self.params)

    def test_balance(self):
        result = electrical(self.grid, 1, 6000)
        b = result["balance"]
        self.assertEqual(result["flags"], ["UNMANAGED_TOTAL"])
        self.assertEqual((b["import_w"], b["unmanaged_w"], b["export_w"]), (26000, 36000, 9500))
        self.assertEqual(b["export_phases_w"], [7167, 1167, 1167])
        self.assertEqual(b["ideal_minutes"], 240)
        self.assertEqual(result["branches"][-1]["minimum_ma"], 15943)

    def test_asymmetric_and_protection(self):
        data = arguments()["grid"]
        data["pv_branch"].update(design_ma=1000, breaker_ma=50000, breaking_a=1000)
        data["ev"]["phase"] = "L2"
        result = electrical(Grid(**data), 1, 6000)
        for flag in ("INV1.IB_IN_IZ", "INV1.IB_BELOW_ACTIVE_POWER_FLOOR",
                     "INV1.BREAKING_CAPACITY", "IMPORT_L2", "EV.IB_BELOW_ACTIVE_POWER_FLOOR"):
            self.assertIn(flag, result["flags"])

    def test_optional_assets_and_exact_limit(self):
        g = self.grid.model_copy(update=dict(battery=None, battery_branch=None, ev=None,
                                             ev_point_branch=None, import_limit_w=9000,
                                             export_limit_w=4500, export_phase_limit_w=5500))
        result = electrical(g, 1, 6000)
        self.assertEqual(result["flags"], [])
        self.assertNotIn("unmanaged_w", result["balance"])
        self.assertEqual(result["balance"]["export_phases_w"], [5500, 0, 0])

    def test_bad_electrical_data(self):
        for update in (dict(ev_point_branch=None), dict(battery=None),
                       dict(base_max_w=(100, 100, 100)),
                       dict(ev=self.grid.ev.model_copy(update={"controller_limit_w": 22001}))):
            with self.assertRaises(ValueError):
                electrical(self.grid.model_copy(update=update), 1, 6000)
        with self.assertRaises(ValueError):
            electrical(self.grid, 2, 6000)

    def test_review_set(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)/export_plant(study(self.site, **self.params), d)
            self.assertEqual(len(list(root.iterdir())), 18)
            details = json.loads((root/"plant.json").read_text())
            self.assertEqual(details["flags"], ["UNMANAGED_TOTAL"])
            with (root/"protection.csv").open(encoding="utf-8") as f:
                self.assertEqual({r["circuit"] for r in csv.DictReader(f)},
                                 {"S01", "S02", "INV1", "EV", "PCS", "BESS", "PCC"})
            html = (root/"report.html").read_text(encoding="utf-8")
            self.assertIn("UNMANAGED_TOTAL", html)
            self.assertEqual(html.count('<div class="flow"><span>'), 3)
            self.assertNotIn('<div class="flow"><strong>', html)
            for name in ("network", "layout", "single-line"):
                doc = ezdxf.readfile(root/(name+".dxf"))
                self.assertFalse(doc.audit().has_errors)
            ElementTree.parse(root/"network.svg")
            ms = ezdxf.readfile(root/"layout.dxf").modelspace()
            self.assertEqual(len(ms.query('*[layer=="PV-BAY"]')), 2)

    def test_corrupt_layer_readback(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for name in ("layout", "network"):
                (root/(name+".dwg")).write_bytes(b"AC1032")
            with patch("autocad_pv_mcp.network._run", return_value=b"PVSYS=4,0!"):
                with self.assertRaisesRegex(ValueError, "layer"):
                    native_network(root, "unused", {"PV-TABLE": 1}, {"SYS-AC": 3})

    @unittest.skipUnless(os.name == "nt" and os.getenv("PV_TEST_CONSOLE"), "licensed AutoCAD")
    def test_native_plant(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)/export_plant(study(self.site, **self.params), d, Path(os.environ["PV_TEST_CONSOLE"]))
            self.assertEqual(len(list(root.glob("*.dwg"))), 3)
