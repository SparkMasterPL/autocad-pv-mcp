import csv
import os
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree

import ezdxf
from shapely import LineString, box

from autocad_pv_mcp.dc import Limits, Position, design
from autocad_pv_mcp.layout import Site, compare
from autocad_pv_mcp.native import check_result, convert
from autocad_pv_mcp.report import export_set
from autocad_pv_mcp.routes import Router, length
from examples.dc_demo import LIMITS, POSITIONS, study


def spec(**changes):
    return Limits(**(LIMITS.model_dump() | changes))


class Routing(unittest.TestCase):
    def test_detour(self):
        site = Site(box(0, 0, 1000, 1000), (box(400, 300, 600, 700),))
        router = Router(site, 30)
        path = router.route((100, 500), (900, 500))
        self.assertGreater(length(path), 800)
        self.assertGreaterEqual(LineString(path).distance(site.keepouts[0]), 30)

    def test_no_route(self):
        router = Router(Site(box(0, 0, 1000, 1000), (box(400, 0, 600, 1000),)), 10)
        with self.assertRaises(ValueError):
            router.route((100, 500), (900, 500))


class DCTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dc = study()
        cls.plan = cls.dc.plan

    def test_modules_once(self):
        ids = [m for c in self.dc.circuits for m in c.ids]
        self.assertEqual(sorted(ids), [r[0] for r in self.plan.rows()])
        self.assertEqual({len(c.ids) for c in self.dc.circuits}, {20})
        self.assertEqual(len(set((c.inverter, c.tracker) for c in self.dc.circuits)), 4)
        self.assertEqual(self.dc.summary()["two_end_runs_m"], 68.508)
        self.assertEqual(self.dc.positions, (POSITIONS[1], POSITIONS[0]))

    def test_paths_and_envelopes(self):
        points = {k: (x+w/2, y+h/2) for k, x, y, w, h, _ in self.plan.rows()}
        for p in self.dc.positions:
            for _, x, y, w, h, _ in self.plan.rows():
                self.assertTrue(p.envelope(LIMITS).disjoint(box(x, y, x+w, y+h)))
        for c in self.dc.circuits:
            inv = self.dc.positions[int(c.inverter[3:])-1].xy
            self.assertEqual(c.first[0], inv)
            self.assertEqual(c.last[0], inv)
            self.assertEqual(c.first[-1], points[c.ids[0]])
            self.assertEqual(c.last[-1], points[c.ids[-1]])
            for path in (c.chain, c.first, c.last):
                line = LineString(path)
                self.assertTrue(self.plan.site.roof.covers(line))
                for k in (*self.plan.site.keepouts, self.plan.site.roof.boundary):
                    self.assertGreaterEqual(line.distance(k), LIMITS.route_clearance_mm)

    def test_voltage_rounding(self):
        self.assertEqual(spec(dc_ceiling_mv=980000, mppt_min_mv=378000).bounds(), (12, 19))
        self.assertEqual(spec(dc_ceiling_mv=980001, mppt_min_mv=378001).bounds(), (13, 20))

    def test_invalid_window(self):
        for args in (dict(mppt_min_mv=840000), dict(voc_cold_mv=40000),
                     dict(input_max_ma=13599), dict(input_isc_max_ma=15199, input_max_ma=15000)):
            with self.assertRaises(ValueError):
                spec(**args).bounds()

    def test_invalid_units(self):
        for v in (0, -1, 0.1, "1234", True):
            with self.assertRaises(ValueError):
                spec(input_max_ma=v)

    def test_insufficient_capacity(self):
        for args in (dict(dc_capacity_wp=8999), dict(trackers=1)):
            with self.assertRaises(ValueError):
                design(self.plan, spec(**args), POSITIONS)

    def test_no_partial_series(self):
        from dataclasses import replace
        with self.assertRaises(ValueError):
            design(replace(self.plan, origins=self.plan.origins[:-1]), LIMITS, POSITIONS)

    def test_reject_invalid_sites(self):
        for pos in [(0, 0), (2000, 2000), (4200, 4200), (2000, 550)]:
            p = Position(x_mm=pos[0], y_mm=pos[1])
            with self.assertRaises(ValueError):
                design(self.plan, LIMITS, POSITIONS+[p])

    def test_report_and_layers(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d) / export_set(self.dc, d)
            doc = ezdxf.readfile(base / "layout.dxf")
            self.assertFalse(doc.audit().has_errors)
            counts = Counter(e.dxf.layer for e in doc.modelspace())
            self.assertEqual(counts, {"PV-ROOF": 1, "PV-EXCLUDE": 2, "PV-MODULE": 80,
                                      "PV-ID": 82, "PV-INV": 2, "PV-STRING": 4, "PV-RUN": 8})
            labels = {e.dxf.text for e in doc.modelspace() if e.dxftype() == "TEXT"}
            with (base / "connections.csv").open() as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(len(rows), 80)
            self.assertEqual(labels - {"INV1", "INV2"}, {r["drawing_id"] for r in rows})
            ElementTree.parse(base / "plan.svg")
            self.assertIn("68.508", (base / "report.html").read_text(encoding="utf-8"))

    def test_fail_incomplete_dwg(self):
        result = b"PVMCP_RESULT=4,1,2,80!"
        for extra in (b"", b"PVMCP_DC=2,4,7,82!"):
            with self.assertRaises(ValueError):
                check_result(result+extra, self.plan, self.dc)

    @unittest.skipUnless(sys.platform == "win32" and os.getenv("PV_TEST_CONSOLE"),
                         "Licensed Autodesk integration")
    def test_native_dc(self):
        with tempfile.TemporaryDirectory(prefix="pv dc ") as d:
            base = Path(d) / export_set(self.dc, d)
            convert(self.plan, base, Path(os.environ["PV_TEST_CONSOLE"]), self.dc)
            self.assertTrue((base / "layout.dwg").is_file())
