import csv
import tempfile
import unittest
from pathlib import Path

import ezdxf
from shapely import Polygon

from autocad_pv_mcp.drawing import demo, export, read_site
from autocad_pv_mcp.layout import compare
from examples.make_demo import make


class DrawingTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "site.dxf"
        make(self.path)

    def test_import(self):
        self.assertTrue(read_site(self.path).roof.equals(demo().roof))
        self.assertEqual(len(read_site(self.path).keepouts), 2)

    def reject(self, change):
        doc = ezdxf.readfile(self.path)
        change(doc)
        doc.saveas(self.path)
        with self.assertRaises(ValueError):
            read_site(self.path)

    def test_wrong_units(self):
        self.reject(lambda d: setattr(d, "units", 6))

    def test_open(self):
        self.reject(lambda d: setattr(d.modelspace()[0], "closed", False))

    def test_extra_entity(self):
        self.reject(lambda d: d.modelspace().add_circle((0, 0), 4))

    def test_wrong_plane(self):
        self.reject(lambda d: setattr(d.modelspace()[0].dxf, "elevation", 500))

    def test_arc(self):
        self.reject(lambda d: d.modelspace()[0].append((0, 8000, 1), format="xyb"))

    def test_two_roofs(self):
        self.reject(lambda d: setattr(d.modelspace()[1].dxf, "layer", "PV-ROOF"))

    def test_roundtrip(self):
        original = self.path.read_bytes()
        plan = compare(read_site(self.path), 1134, 1762, 450, 600, 300, 20, 40)[0]
        dest = self.root / export(plan, self.root)
        self.assertNotEqual(dest.name, export(plan, self.root))
        doc = ezdxf.readfile(dest / "layout.dxf")
        self.assertEqual(doc.units, 4)
        self.assertFalse(doc.audit().has_errors)
        self.assertEqual(len(doc.modelspace()), 83)
        for obj, (layer, pts) in zip(doc.modelspace(), plan.outlines(), strict=True):
            self.assertTrue(obj.closed)
            self.assertEqual(obj.dxf.layer, layer)
            self.assertTrue(Polygon(obj.get_points("xy")).equals(Polygon(pts)))
        with (dest / "modules.csv").open() as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 80)
        self.assertEqual(sum(int(r["Wp"]) for r in rows), 36000)
        self.assertEqual(self.path.read_bytes(), original)
