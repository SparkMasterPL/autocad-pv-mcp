"""Provenance ledger, exact part matches and net-cost comparison in memory."""

from __future__ import annotations

from datetime import date
from decimal import Decimal as D, ROUND_CEILING, ROUND_HALF_UP
import json
from pathlib import Path
import re
import sqlite3

from .catalog_io import FIELDS, evidence, rows, verified


def number(value, *, positive=False, maximum="1000000000"):
    s = str(value).replace("\u00a0", " ").strip()
    if not re.fullmatch(r"(?:[0-9]{1,3}(?: [0-9]{3})+|[0-9]+)(?:[.,][0-9]{1,6})?", s):
        raise ValueError("Invalid nonnegative decimal")
    n = D(s.replace(" ", "").replace(",", "."))
    if n > D(maximum) or (positive and not n):
        raise ValueError("Out of range")
    return n


def money(amount):
    return amount.quantize(D(".01"), rounding=ROUND_HALF_UP)


def day(value):
    return date.fromisoformat(value).isoformat()


def unit(text):
    u = text.lower().rstrip(".")
    return {
        "szt": "pcs",
        "pcs": "pcs",
        "m": "m",
        "mb": "m",
        "kpl": "set",
        "set": "set",
        "h": "h",
        "opak": "pack",
        "pack": "pack",
    }[u]


def clean(text):
    if not isinstance(text, str) or not text.strip() or len(text) > 200 or not text.isprintable():
        raise ValueError("Invalid identifier")
    return text.strip()


def record(kind, raw):
    if kind not in {"part", "price", "term", "history", "card"} or set(raw) - FIELDS - {"pages"}:
        raise ValueError("Unknown schema")
    r = dict(raw)
    if kind != "term":
        r["sku"] = clean(r["sku"])
    for k in ("brand", "vendor", "article", "group", "name"):
        if k in r:
            r[k] = clean(r[k])
    if kind == "card":
        if not r["pages"]:
            raise ValueError("Unverified reference")
        return r
    if kind != "term":
        r["unit"] = unit(r["unit"])
    if kind == "part":
        if set(r) - {
            "sku",
            "brand",
            "name",
            "unit",
            "group",
            "vendor",
            "article",
            "wp",
            "width_mm",
            "height_mm",
            "ac_w",
        }:
            raise ValueError("Unexpected product fields")
        for key in ("wp", "width_mm", "height_mm", "ac_w"):
            if key in r:
                r[key] = str(number(r[key], positive=True))
        return r
    r["vendor"] = clean(r["vendor"])
    r["start"] = day(r["start"])
    if kind != "history" or r.get("end"):
        r["end"] = day(r["end"])
        if r["end"] < r["start"]:
            raise ValueError("Inverted interval")
    if kind == "term":
        if set(r) - {"vendor", "group", "discount", "start", "end"}:
            raise ValueError("Unexpected discount fields")
        r["discount"] = str(number(r["discount"], maximum="99.9999"))
        return r
    if not re.fullmatch("[A-Z]{3}", r["currency"]):
        raise ValueError("Currency")
    r["net"] = str(number(r["net"], positive=True))
    if kind == "history":
        return r
    if set(r) - {
        "sku",
        "brand",
        "name",
        "unit",
        "vendor",
        "article",
        "group",
        "start",
        "end",
        "basis",
        "currency",
        "net",
        "moq",
        "pack",
        "stock",
        "freight",
        "lead_days",
        "max_qty",
    }:
        raise ValueError("Unexpected pricing fields")
    if r.get("basis") not in {"list", "contract", "fixed"} or "discount" in r:
        raise ValueError("Use separate terms and an explicit price basis")
    for k in ("moq", "pack", "stock", "freight", "lead_days", "max_qty"):
        if k in r:
            n = number(r[k], positive=k in ("moq", "pack", "max_qty"))
            if (k == "lead_days" or (k != "freight" and r["unit"] != "m")) and n != int(n):
                raise ValueError("Fractional count")
            r[k] = str(n)
    return r


class Ledger:
    """Immutable rows addressed by content hash, reviewed interpretation and locator."""

    def __init__(self, blob=None):
        self.db = sqlite3.connect(":memory:", check_same_thread=False)
        self.db.execute("PRAGMA trusted_schema=OFF")
        if blob is None:
            self.db.execute(
                "CREATE TABLE entry(kind, digest, loc, body, PRIMARY KEY(kind,digest,loc))"
            )
        else:
            self.db.deserialize(blob)
            if self.db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                raise ValueError("Catalog integrity")
        self.data = {}
        for kind, sha, loc, body in self.db.execute("SELECT * FROM entry ORDER BY rowid"):
            self.data.setdefault(kind, []).append(dict(json.loads(body), sha256=sha, locator=loc))

    def add(self, kind, digest, records):
        if not re.fullmatch("[0-9a-f]{64}", digest):
            raise ValueError("Source digest")
        batch = []
        with self.db:
            for loc, raw in records:
                row = record(kind, raw)
                body = json.dumps(row, sort_keys=True, ensure_ascii=False, allow_nan=False)
                key = kind, digest, clean(loc)
                old = self.db.execute(
                    "SELECT body FROM entry WHERE kind=? AND digest=? AND loc=?", key
                ).fetchone()
                if old:
                    if old[0] != body:
                        raise ValueError("Conflicting interpretation of the same source")
                    continue
                self.db.execute("INSERT INTO entry VALUES(?,?,?,?)", (*key, body))
                batch.append(dict(row, sha256=digest, locator=loc))
                if len(batch) > 50000:
                    raise ValueError("Limit")
        self.data.setdefault(kind, []).extend(batch)
        return len(batch)

    def ingest(self, base: Path, item: dict):
        file = Path(item["file"])
        if file.is_absolute() or file.drive or ".." in file.parts:
            raise ValueError("Expected relative source")
        path = (base / file).resolve(strict=True)
        if not path.is_relative_to(base.resolve(strict=True)):
            raise ValueError("Unexpected path")
        sha = item["sha256"]
        raw = verified(path, sha)
        kind = item["kind"]
        if kind in {"price", "term", "part"} and item.get("approved") is not True:
            raise ValueError("Purchases and mappings require operator review")
        if kind == "card":
            if path.suffix.lower() != ".pdf":
                raise ValueError("Card must be PDF")
            sku = item["sku"]
            hits = evidence(raw, sku, item["identifiers"])
            return self.add(kind, sha, [(sku, dict(sku=sku, pages=hits))])

        def validated():
            for loc, r in rows(
                raw, path.suffix.lower(), item.get("sheet"), item.get("delimiter", ";")
            ):
                for k, v in item.get("defaults", {}).items():
                    if k in r and r[k] != v:
                        raise ValueError("Source contradicts profile")
                    r[k] = v
                yield loc, r

        return self.add(kind, sha, validated())

    def history(self, sku):
        prices = [row for row in self.data.get("price", []) if row["sku"] == sku]
        refs = [row for row in self.data.get("history", []) if row["sku"] == sku]
        return dict(
            parts=[r for r in self.data.get("part", []) if r["sku"] == sku],
            cards=[r for r in self.data.get("card", []) if r["sku"] == sku],
            prices=sorted(prices, key=lambda r: r["start"], reverse=True),
            reference_only=sorted(refs, key=lambda r: r["start"], reverse=True),
            terms=[
                r
                for r in self.data.get("term", [])
                if any(
                    (r["vendor"], r.get("group")) == (p["vendor"], p.get("group")) for p in prices
                )
            ],
        )

    def compare(self, sku, u, quantity, on, fx=None):
        on = day(on)
        qty = number(quantity, positive=True)
        u = unit(u)
        if u != "m" and int(qty) != qty:
            raise ValueError("Count must be integral")
        matches = [r for r in self.data.get("part", []) if r["sku"] == sku and r["unit"] == u]
        offers = []
        rejected = []
        if not matches:
            return dict(options=[], excluded=["unconfirmed_part_or_unit"])
        if any(
            len({r[key] for r in matches if r.get(key)}) > 1
            for key in ("brand", "wp", "width_mm", "height_mm", "ac_w")
        ):
            return dict(options=[], excluded=["conflicting_part_specifications"])
        prices = [
            r
            for r in self.data.get("price", [])
            if r["sku"] == sku and r["unit"] == u and r["start"] <= on
        ]
        for vendor in sorted({p["vendor"] for p in prices}):
            source = [p for p in prices if p["vendor"] == vendor]
            try:
                price = latest(source, on)
                if price.get("brand") and not any(
                    p.get("brand") == price["brand"] for p in matches
                ):
                    raise ValueError("brand_unverified")
                if price.get("article") and not any(
                    p.get("vendor") == vendor and p.get("article") == price["article"]
                    for p in matches
                ):
                    raise ValueError("article_unverified")
                if "freight" not in price:
                    raise ValueError("missing_line_freight")
                pack = D(price.get("pack", "1"))
                order = (max(qty, D(price.get("moq", "1"))) / pack).to_integral_value(
                    rounding=ROUND_CEILING
                ) * pack
                if any(k in price and order > D(price[k]) for k in ("stock", "max_qty")):
                    raise ValueError("quantity_not_available")
                discount = D(0)
                valid = price["end"]
                term = None
                if price["basis"] == "contract":
                    term = latest(
                        [
                            r
                            for r in self.data.get("term", [])
                            if r["vendor"] == vendor
                            and r.get("group") == price.get("group")
                            and r["start"] <= on
                        ],
                        on,
                    )
                    discount = D(term["discount"])
                    valid = min(valid, term["end"])
                rate = D(1)
                if price["currency"] != "PLN":
                    if not fx or fx.get("date") != on or price["currency"] not in fx:
                        raise ValueError("missing_dated_fx")
                    rate = number(fx[price["currency"]], positive=True, maximum="10000")
                    valid = on
                cost = money(
                    (D(price["net"]) * order * (1 - discount / 100) + D(price["freight"])) * rate
                )
                if cost <= 0:
                    raise ValueError("invalid_total")
                offers.append(
                    dict(
                        vendor=vendor,
                        ordered=str(order),
                        discount_pct=str(discount),
                        rate=str(rate),
                        cost_pln=str(cost),
                        valid_until=valid,
                        price=price,
                        term=term,
                    )
                )
            except ValueError as exc:
                rejected.append(dict(vendor=vendor, reason=str(exc)))
        offers.sort(
            key=lambda r: (
                D(r["cost_pln"]),
                int(D(r["price"].get("lead_days", "9999999999"))),
                r["vendor"],
            )
        )
        return dict(
            options=offers, excluded=rejected or ([] if offers else ["no_valid_purchase_price"])
        )


def latest(rows, on):
    if not rows:
        raise ValueError("missing_terms")
    start = max(r["start"] for r in rows)
    eligible = [r for r in rows if r["start"] == start]
    if (
        len(
            {
                json.dumps(
                    {k: v for k, v in r.items() if k not in ("sha256", "locator")}, sort_keys=True
                )
                for r in eligible
            }
        )
        != 1
    ):
        raise ValueError("conflicting_revision")
    if eligible[0]["end"] < on:
        raise ValueError("expired")
    return eligible[0]
