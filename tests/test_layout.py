import unittest

from shapely import Polygon, box

from autocad_pv_mcp.drawing import demo
from autocad_pv_mcp.layout import Site, compare


class LayoutTests(unittest.TestCase):
    def plans(self):
        return compare(demo(), 1134, 1762, 450, 600, 300, 20, 40)

    def test_comparison(self):
        p, q = self.plans()
        self.assertEqual((len(p.origins), p.summary()["dc_kwp"]), (80, 36))
        self.assertEqual((q.orientation, len(q.origins)), ("landscape", 78))
        self.assertEqual(p.origins, self.plans()[0].origins)

    def test_every_rectangle(self):
        for plan in self.plans():
            panels = [Polygon(xy) for tag, xy in plan.outlines() if tag == "PV-MODULE"]
            for i, p in enumerate(panels):
                self.assertTrue(plan.site.roof.covers(p))
                self.assertGreaterEqual(p.distance(plan.site.roof.boundary), 600)
                for k in plan.site.keepouts:
                    self.assertGreater(p.distance(k), 300)
                for q in panels[:i]:
                    self.assertGreaterEqual(p.distance(q), 20)

    def test_notch_between_corners(self):
        s = Site(Polygon([(0, 0), (500, 0), (500, 500), (300, 500),
                          (300, 250), (200, 250), (200, 500), (0, 500)]))
        self.assertFalse(compare(s, 500, 500, 80, 0, 0, 0, 0)[0].origins)

    def test_contact_and_exact_edge(self):
        site = Site(box(-1000, -500, 1000, 500), (box(0, -10, 100, 10),))
        self.assertFalse(compare(site, 1000, 1000, 80, 0, 0, 0, 0)[0].origins)
        clear = Site(box(-600, -600, 600, 600))
        self.assertEqual(compare(clear, 1000, 1000, 80, 100, 0, 0, 0)[0].origins,
                         ((-500, -500),))

    def test_grid_cap(self):
        with self.assertRaises(ValueError):
            compare(Site(box(0, 0, 100000, 100000)), 100, 100, 30, 0, 0, 0, 0)

    def test_invalid_specs(self):
        for bad in (-1, 0, 99, 2001, 3.14, True):
            with self.assertRaises(ValueError):
                compare(demo(), bad, 2000, 400, 0, 0, 0, 0)

    def test_bow_tie(self):
        with self.assertRaises(ValueError):
            Site(Polygon([(0, 0), (3, 5), (3, 0), (0, 5)]))

    def test_outside_exclusion(self):
        with self.assertRaises(ValueError):
            Site(box(0, 0, 200, 200), (box(120, 120, 300, 300),))
