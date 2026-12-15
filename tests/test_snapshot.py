from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest

import shapely as sh

from autocad_pv_mcp.obstacles import describe
from autocad_pv_mcp.quotation import load_supply
from autocad_pv_mcp.underlay import Source


class LocalSnapshot(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.now = datetime(2032, 1, 1, 10, tzinfo=timezone.utc)
        self.row = dict(article="010", name="Example panel", display_pln="60", net_piece="70",
                        full_pack_piece="60", pack=4, minimum=2, stock=8)
        self.input = dict(vendor="Example", observed=self.now.isoformat(), items=[self.row])
        self.cfg = dict(vendor="Example", file="shop.json", approved=True, rows=1,
                        valid_until=(self.now + timedelta(hours=1)).isoformat(),
                        mappings=[dict(sku="Panel", article="010", name="Example panel")])

    def load(self, override=None):
        data = json.dumps(self.input).encode() if override is None else override
        (self.base / "shop.json").write_bytes(data)
        self.cfg.setdefault("sha256", sha256(data).hexdigest())
        profile = self.base / "scope.json"
        profile.write_text(json.dumps(dict(sources=[], snapshot=self.cfg)), encoding="utf-8")
        return load_supply(profile)[0].snapshot

    def buy(self, *counts):
        return self.load().basket([dict(sku="Panel", quantity=n) for n in counts], self.now)

    def test_merge_before_pack_rate(self):
        r = self.buy(1, 3)
        self.assertEqual(r["goods_pln"], "240.00")
        self.assertFalse(r["freight_included"])
        self.assertEqual(r["lines"][0]["basis"], "full_pack_piece")

    def test_surplus_and_display_price(self):
        r = self.buy(1)
        self.assertEqual(r["goods_pln"], "140.00")
        self.assertEqual(r["lines"][0]["surplus"], 1)
        self.assertEqual(self.buy(5)["goods_pln"], "350.00")

    def test_missing_unit_price(self):
        for key in ("net_piece", "full_pack_piece"):
            del self.row[key]
        self.assertIsNone(self.buy(4)["goods_pln"])

    def test_future_and_expiry_are_search_only(self):
        snap = self.load()
        for delta in (-1, 60):
            t = self.now + timedelta(minutes=delta)
            self.assertFalse(snap.search("EXAMPLE 010", 0, 5, True, t)["fresh"])
            result = snap.basket([dict(sku="Panel", quantity=2)], t)
            self.assertIsNone(result["goods_pln"])
            self.assertNotIn("unit_net_pln", result["lines"][0])

    def test_unknown_article_blocks_total(self):
        result = self.load().basket([dict(sku=k, quantity=1) for k in ("Panel", "Other")], self.now)
        self.assertIsNone(result["goods_pln"])
        self.assertFalse(result["goods_complete"])

    def test_online_and_future_delivery_are_separate(self):
        self.row.update(stock=0, online=45, delivery_date="2032-01-02")
        self.assertEqual(self.load().search("", 0, 1, True, self.now)["matches"], 0)
        self.assertIsNone(self.buy(1)["goods_pln"])

    def test_lower_bound_is_not_exact(self):
        del self.row["stock"]
        self.row["stock_gt"] = 20
        self.assertEqual(self.buy(2)["lines"][0]["gap"], "no_exact_stock")

    def test_minimum_exceeds_stock(self):
        self.row["stock"] = 1
        self.assertIsNone(self.buy(1)["goods_pln"])

    def test_operator_pack_rounding_does_not_change_installed_quantity(self):
        self.cfg["mappings"][0]["whole_packs"] = True
        r = self.buy(3, 2)
        line = r["lines"][0]
        self.assertEqual((line["required"], line["ordered"], line["surplus"]), (5, 8, 3))
        self.assertEqual(r["goods_pln"], "480.00")

    def test_enforce_stock_after_rounding(self):
        self.cfg["mappings"][0]["whole_packs"] = True
        self.row["stock"] = 7
        self.assertIsNone(self.buy(5)["goods_pln"])

    def test_ambiguous_pack_rule(self):
        self.cfg["mappings"][0]["whole_packs"] = "false"
        with self.assertRaises(ValueError):
            self.load()

    def test_exact_identity(self):
        self.row["name"] += " revised"
        with self.assertRaises(ValueError):
            self.load()

    def test_review_and_hash(self):
        self.cfg["approved"] = False
        with self.assertRaises(ValueError):
            self.load()
        self.cfg.update(approved=True, sha256="1"*64)
        with self.assertRaises(ValueError):
            self.load()

    def test_row_count_and_duplicates(self):
        self.cfg["rows"] = 2
        with self.assertRaises(ValueError):
            self.load()
        self.input["items"].append(self.row)
        self.cfg.pop("sha256")
        with self.assertRaises(ValueError):
            self.load()

    def test_no_duplicate_keys(self):
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            self.load(b'{"items":[],"items":[]}')

    def test_no_paths_or_terms_from_mcp(self):
        snap = self.load()
        with self.assertRaises(ValueError):
            snap.basket([dict(sku="Panel", quantity=1, net_piece="1")], self.now)
        with self.assertRaises(ValueError):
            snap.search("", 0, 51, True, self.now)
        for qty in (0, -1, 1.5, True, "2"):
            with self.assertRaises(ValueError):
                self.buy(qty)

    def test_interval(self):
        for value in ("2032-01-01T11:00", "2032-01-03T11:00Z", self.now.isoformat()):
            self.cfg["valid_until"] = value
            with self.assertRaises(ValueError):
                self.load()


class RoofGroups(unittest.TestCase):
    def test_overlapping_shapes_do_not_clear_the_warning(self):
        rings = {"R": sh.box(0, 0, 8000, 8000), "A": sh.box(100, 100, 2100, 2100),
                 "B": sh.box(500, 500, 1500, 1500), "C": sh.box(100, 100, 2100, 2100)}
        src = Source("demo", rings, {}, {"A", "B", "C"}, [], 0,
                     unplaced=[("K", sh.Point(800, 900)), ("Z", sh.Point(7000, 7500))])
        r = describe(src, "R")
        self.assertEqual(r["label_groups"], [dict(handle="K", count=3, members=["A", "B", "C"],
                                                   union_m2=4.0, review=True)])
        self.assertEqual(r["unresolved_labels"], ["K", "Z"])
        self.assertEqual(r["total"], 3)
        self.assertEqual(r["net_excluded_m2"], 4.0)
