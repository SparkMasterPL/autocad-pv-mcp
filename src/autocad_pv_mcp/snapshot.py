"""Operator-reviewed local catalog. No network, order, or client export operations."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import json
from pathlib import Path

from mcp.server.mcpserver.exceptions import ToolError

from .catalog_io import MAX_ROWS, verified
from .supply import clean, money, number


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate key")
        result[key] = value
    return result


def count(value, minimum=1):
    if type(value) is not int or not minimum <= value <= 10**9:
        raise ValueError("Expected whole pieces")
    return value


def instant(text):
    value = datetime.fromisoformat(text)
    if value.tzinfo is None:
        raise ValueError("Include a timezone")
    return value.astimezone(timezone.utc)


def product(raw):
    allowed = {
        "article", "name", "display_pln", "net_piece", "full_pack_piece", "pack",
        "minimum", "stock", "stock_gt", "online", "delivery_date",
    }
    if not isinstance(raw, dict) or set(raw) - allowed:
        raise ValueError("Unexpected product fields")
    row = {k: clean(raw[k]) for k in ("article", "name")}
    for field in ("display_pln", "net_piece", "full_pack_piece"):
        if raw.get(field) is not None:
            row[field] = str(number(raw[field], positive=True))
    for field in ("minimum", "pack", "stock", "stock_gt", "online"):
        if raw.get(field) is not None:
            row[field] = count(raw[field], int(field in ("minimum", "pack")))
    if "stock" in row and "stock_gt" in row:
        raise ValueError("Ambiguous stock")
    if "full_pack_piece" in row and not {"pack", "net_piece"} <= row.keys():
        raise ValueError("Check pack size and unit price")
    if raw.get("delivery_date") is not None:
        row["delivery_date"] = date.fromisoformat(raw["delivery_date"]).isoformat()
    return row


class Snapshot:
    def __init__(self, base: Path, cfg: dict):
        if cfg.get("approved") is not True:
            raise ValueError("Review required")
        root = base.resolve(strict=True)
        path = Path(cfg["file"])
        if path.anchor or ".." in path.parts or path.suffix.lower() != ".json":
            raise ValueError("Expected relative JSON file")
        source = (root / path).resolve(strict=True)
        if not source.is_relative_to(root):
            raise ValueError("Unexpected path")
        self.digest = cfg["sha256"]
        data = json.loads(verified(source, self.digest), object_pairs_hook=unique)
        if set(data) != {"vendor", "observed", "items"} or data["vendor"] != cfg["vendor"]:
            raise ValueError("Check catalog identity")
        self.vendor = clean(cfg["vendor"])
        self.start, self.end = instant(data["observed"]), instant(cfg["valid_until"])
        if not timedelta(0) < self.end - self.start <= timedelta(days=1):
            raise ValueError("Review the snapshot interval")
        items = data["items"]
        if not isinstance(items, list) or not len(items) == count(cfg["rows"]) <= MAX_ROWS:
            raise ValueError("Check snapshot coverage")
        self.rows = {}
        for raw in items:
            row = product(raw)
            if row["article"] in self.rows:
                raise ValueError("Duplicate article")
            self.rows[row["article"]] = row
        # The file never decides which project SKU an article represents.
        self.mapping = {}
        used = set()
        for item in cfg.get("mappings", []):
            if set(item) - {"sku", "article", "name", "whole_packs"}:
                raise ValueError("Unexpected mapping")
            sku, article = clean(item["sku"]), clean(item["article"])
            whole = item.get("whole_packs", False)
            row = self.rows.get(article)
            if not row or sku in self.mapping or article in used or row["name"] != item["name"]:
                raise ValueError("Review article mapping")
            if type(whole) is not bool or (whole and "pack" not in row):
                raise ValueError("Review order increments")
            self.mapping[sku] = (article, whole)
            used.add(article)

    def metadata(self, now):
        return dict(
            vendor=self.vendor, observed=self.start.isoformat(), valid_until=self.end.isoformat(),
            source_sha256=self.digest, fresh=self.start <= now < self.end, internal_only=True,
        )

    def search(self, query, offset, limit, in_stock, now):
        if len(query) > 120 or offset < 0 or not 1 <= limit <= 50:
            raise ValueError("Search limits")
        terms = query.casefold().split()
        results = []
        for article, row in self.rows.items():
            if in_stock and not (row.get("stock", 0) > 0 or "stock_gt" in row):
                continue
            key = (article + " " + row["name"]).casefold()
            if all(word in key for word in terms):
                results.append(row)
        return dict(**self.metadata(now), total=len(self.rows), matches=len(results),
                    items=results[offset:offset + limit])

    def basket(self, demand, now):
        if not isinstance(demand, list) or not 1 <= len(demand) <= 100:
            raise ValueError("Demand limits")
        totals = {}
        for item in demand:
            if not isinstance(item, dict) or set(item) != {"sku", "quantity"}:
                raise ValueError("Expected SKU and quantity")
            sku = clean(item["sku"])
            totals[sku] = count(totals.get(sku, 0) + count(item["quantity"]))
        result = self.metadata(now)
        lines = []
        for sku, qty in sorted(totals.items()):
            line = dict(sku=sku, required=qty)
            lines.append(line)
            if not result["fresh"]:
                line["gap"] = "outside_validity"
                continue
            if sku not in self.mapping:
                line["gap"] = "no_reviewed_match"
                continue
            article, whole = self.mapping[sku]
            row = self.rows[article]
            line["article"] = row["article"]
            if not {"net_piece", "minimum"} <= row.keys():
                line["gap"] = "missing_unit_price_or_minimum"
                continue
            order = max(qty, row["minimum"])
            if whole:
                order = ((order + row["pack"] - 1) // row["pack"]) * row["pack"]
            line.update(ordered=order, surplus=order - qty)
            if "stock" not in row:
                line["gap"] = "no_exact_stock"
                continue
            if order > row["stock"]:
                line["gap"] = "insufficient_stock"
                continue
            packed = "full_pack_piece" in row and order % row["pack"] == 0
            basis = "full_pack_piece" if packed else "net_piece"
            cost = money(Decimal(row[basis]) * order)
            if cost <= 0:
                raise ValueError("Check price precision")
            line.update(basis=basis, unit_net_pln=row[basis], goods_pln=str(cost))
        complete = all("goods_pln" in line for line in lines)
        result.update(lines=lines, goods_complete=complete, freight_included=False,
                      goods_pln=str(sum(Decimal(x["goods_pln"]) for x in lines)) if complete else None)
        return result


def attach(server, snapshot, response, read):
    @server.tool(annotations=read, structured_output=False)
    def pv_supplier_snapshot(
        query: str = "", offset: int = 0, limit: int = 20, in_stock: bool = False
    ) -> str:
        """Private local search. Check freshness. Display prices can require full packs."""
        try:
            return response(snapshot.search(query, offset, limit, in_stock, datetime.now(timezone.utc)))
        except Exception:
            raise ToolError("Check snapshot search parameters") from None

    @server.tool(annotations=read, structured_output=False)
    def pv_supplier_basket(items: list[dict]) -> str:
        """Private goods only. Each item requires sku and integer quantity in pieces. Excludes freight."""
        try:
            return response(snapshot.basket(items, datetime.now(timezone.utc)))
        except Exception:
            raise ToolError("Check basket input") from None
