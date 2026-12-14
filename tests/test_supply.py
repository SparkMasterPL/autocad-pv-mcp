from datetime import date
import hashlib
from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest

from openpyxl import Workbook
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, NameObject, DictionaryObject

from autocad_pv_mcp.catalog_io import rows, evidence
from autocad_pv_mcp.quotation import client_html, fingerprint, load_supply, quote
from autocad_pv_mcp.supply import Ledger

ON = "2031-02-20"
YEAR = dict(start="2031-01-01", end="2031-12-31")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def add(book, kind, **entry):
    data = json.dumps(entry).encode()
    return book.add(kind, digest(data), [("1", entry)])


def price(book, **change):
    return add(
        book,
        "price",
        **(
            dict(
                vendor="PRIVATE-V",
                sku="A",
                basis="fixed",
                unit="pcs",
                currency="PLN",
                net="100",
                freight="0",
                **YEAR,
            )
            | change
        ),
    )


def example():
    return dict(
        inputs=dict(module="A", wp=500),
        summary=dict(sha256="b" * 64, boundary="8C", modules=2, equipment=dict(model="B")),
        stations=[{}],
        quantities=dict(DC={"with_spare_m": 10}, AC={"with_spare_m": 20}, unique_ac_dc_xy_m=999),
    )


def rules(plan):
    return dict(
        scope_reviewed=True,
        cables=dict(DC=dict(sku="C", factor=2), AC=dict(sku="D", factor=1)),
        extras=[dict(sku="E", unit="h", quantity=2)],
    )


def full():
    b = Ledger()
    plan = example()
    for sku, u, n in [
        ("A", "pcs", 100),
        ("B", "pcs", 100),
        ("C", "m", 5),
        ("D", "m", 5),
        ("E", "h", 50),
    ]:
        add(b, "part", sku=sku, unit=u)
        price(b, sku=sku, unit=u, net=n)
    return b, plan, dict(margin_pct=25, bills={fingerprint(plan): rules(plan)})


def pdf():
    writer = PdfWriter()
    page = writer.add_blank_page(350, 200)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F"): font})}
    )
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F 12 Tf 12 140 Td (sku;unit;net) Tj 0 -18 Td (PanelX;pcs;200) Tj ET")
    page[NameObject("/Contents")] = stream
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def spreadsheet(value, format_code="General"):
    book = Workbook()
    tab = book.active
    tab.append(["Kod", "J.m.", "Cena netto"])
    tab.append(["PanelX", "szt.", value])
    tab["C2"].number_format = format_code
    data = BytesIO()
    book.save(data)
    return data.getvalue()


class Supply(unittest.TestCase):
    def setUp(self):
        self.b = Ledger()
        add(self.b, "part", sku="A", unit="pcs")

    def options(self, q=1, fx=None):
        return self.b.compare("A", "pcs", q, ON, fx)["options"]

    def test_exact_discount_and_cheapest_order(self):
        price(self.b, basis="contract", group="G", pack=4, moq=8, freight=10)
        add(self.b, "term", vendor="PRIVATE-V", discount=10, group="G", **YEAR)
        price(self.b, vendor="other", net=119)
        a, b = self.options(6)
        self.assertEqual((a["vendor"], b["ordered"], b["cost_pln"]), ("other", "8", "730.00"))
        self.assertEqual(self.options(8)[0]["vendor"], "PRIVATE-V")

    def test_fixed_net_no_second_discount(self):
        price(self.b)
        add(self.b, "term", vendor="PRIVATE-V", discount=20, **YEAR)
        self.assertEqual(self.options()[0]["cost_pln"], "100.00")

    def test_terms_match_vendor_and_group(self):
        price(self.b, basis="contract", group="G")
        add(self.b, "term", vendor="PRIVATE-V", discount=10, **YEAR)
        add(self.b, "term", vendor="Other", group="G", discount=10, **YEAR)
        self.assertEqual(self.options(), [])

    def test_price_conflict_and_reimport(self):
        self.assertEqual(price(self.b), 1)
        self.assertEqual(price(self.b), 0)
        price(self.b, net="99")
        self.assertFalse(self.options())
        self.assertEqual(len(Ledger(self.b.db.serialize()).history("A")["prices"]), 2)

    def test_expired_supersession_and_future(self):
        price(self.b)
        price(self.b, start="2031-02-01", end="2031-02-19", net=2)
        price(self.b, start="2031-02-21", net=3)
        self.assertFalse(self.options())

    def test_foreign_price_needs_dated_rate(self):
        price(self.b, currency="EUR", net="2,50")
        self.assertFalse(self.options(fx={"EUR": 4, "date": "2031-02-19"}))
        self.assertEqual(self.options(fx={"EUR": 4, "date": ON})[0]["cost_pln"], "10.00")

    def test_quantity_vs_stock(self):
        price(self.b, stock=7, pack=4)
        self.assertFalse(self.options(5))
        with self.assertRaises(ValueError):
            self.options("2.7")

    def test_part_reference_required(self):
        price(self.b, article="0099")
        self.assertFalse(self.options())
        add(self.b, "part", sku="A", unit="pcs", vendor="PRIVATE-V", article="0099")
        self.assertTrue(self.options())
        self.assertFalse(self.b.compare("a", "pcs", 3, ON)["options"])
        self.assertFalse(self.b.compare("A", "m", 3, ON)["options"])

    def test_never_charge_unverified_estimates(self):
        add(
            self.b,
            "history",
            sku="A",
            unit="pcs",
            vendor="archived",
            currency="PLN",
            net="8.321",
            start="2030-01-01",
        )
        self.assertFalse(self.options())
        self.assertEqual(len(self.b.history("A")["reference_only"]), 1)

    def test_malformed_atomic(self):
        with self.assertRaises(ValueError):
            self.b.add(
                "part",
                "a" * 64,
                [("1", dict(sku="B", unit="m")), ("2", dict(sku="C", unit="m", wp=-2))],
            )
        self.assertNotIn("B", [r["sku"] for r in Ledger(self.b.db.serialize()).data["part"]])

    def test_workbook_formula_and_rate_rejected(self):
        for value, style in [("=1+1", "General"), (0.21, "0%")]:
            with self.assertRaises(ValueError):
                list(rows(spreadsheet(value, style), ".xlsx"))

    def test_three_formats(self):
        for suffix, data in [
            (".pdf", pdf()),
            (".xlsx", spreadsheet(200)),
            (".csv", "Kod;J.m.;Cena netto\nPanelX;szt.;200".encode()),
        ]:
            self.assertEqual(list(rows(data, suffix))[0][1]["net"], "200")

    def test_card_pages_verified(self):
        self.assertEqual(evidence(pdf(), "PanelX", ["PanelX"]), {"PanelX": [1]})
        with self.assertRaises(ValueError):
            evidence(pdf(), "PanelY", ["PanelY"])

    def test_import_digest_and_confirmation(self):
        with tempfile.TemporaryDirectory() as folder:
            data = b"sku;unit\nA;pcs\n"
            p = Path(folder) / "list.csv"
            p.write_bytes(data)
            item = dict(kind="part", file=p.name, sha256=digest(data))
            with self.assertRaises(ValueError):
                self.b.ingest(p.parent, item)
            item["approved"] = True
            conf = p.with_suffix(".json")
            conf.write_text(json.dumps(dict(sources=[item])), encoding="utf-8")
            self.assertEqual(load_supply(conf)[0].data["part"][0]["sku"], "A")
            p.write_bytes(data + b"B;m\n")
            with self.assertRaises(ValueError):
                load_supply(conf)

    def test_margin_not_markup_and_no_extra_xy(self):
        b, plan, scope = full()
        res = quote(b, plan, scope, ON)
        self.assertEqual([x["required"] for x in res["lines"]], ["2", "1", "20", "20", "2"])
        self.assertEqual(
            (res["covered_cost_pln"], res["total_net_pln"], res["gross_profit_pln"]),
            ("600.00", "800.00", "200.00"),
        )
        html = client_html(res)
        self.assertIn("800,00 PLN", html)
        for marker in [
            "PRIVATE-V",
            "600.00",
            "margin_pct",
            "marża",
            "25%",
            "discount",
            "sha256",
            "cost_pln",
            "200,00",
            "200.00",
        ]:
            self.assertNotIn(marker, html)

    def test_unapproved_or_changed_bom_holds_export(self):
        b, plan, profile = full()
        plan["quantities"]["AC"]["with_spare_m"] = 22
        result = quote(b, plan, profile, ON)
        self.assertNotIn("total_net_pln", result)
        self.assertIn("unmapped_DC", result["gaps"])
        with self.assertRaises(ValueError):
            client_html(result)

    def test_no_assumed_margin_and_no_outdated_offer(self):
        b, plan, profile = full()
        self.assertNotIn("total_net_pln", quote(b, plan, profile, "2032-01-01"))
        del profile["margin_pct"]
        self.assertIn("missing_margin", quote(b, plan, profile, ON)["gaps"])

    def test_mismatched_power(self):
        b, plan, profile = full()
        add(b, "part", sku="A", unit="pcs", wp=490)
        self.assertIn("unpriced_A", quote(b, plan, profile, ON)["gaps"])

    def test_stale_price_day(self):
        self.assertEqual(date.fromisoformat(ON).isoformat(), ON)
        price(self.b, end=ON)
        self.assertTrue(self.options())
        self.assertFalse(self.b.compare("A", "pcs", 1, "2031-02-21")["options"])
