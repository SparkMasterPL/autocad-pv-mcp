"""Fixed-scope bids. The client renderer uses a positive list of fields."""

from __future__ import annotations

from datetime import date
from decimal import Decimal as D, ROUND_CEILING
import hashlib
from html import escape
import json
from pathlib import Path
from secrets import token_hex

from mcp.server.mcpserver.exceptions import ToolError

from .supply import Ledger, clean, day, money, number, unit


def takeoff(plan):
    summary = plan["summary"]
    if "modules" in plan and len(plan["modules"]) != summary["modules"]:
        raise ValueError("Check module count")
    return [
        (plan["inputs"]["module"], "pcs", summary["modules"]),
        (summary["equipment"]["model"], "pcs", len(plan["stations"])),
        *[(side, "m", plan["quantities"][side]["with_spare_m"]) for side in ("DC", "AC")],
    ]


def fingerprint(plan):
    data = [plan["summary"]["sha256"], plan["summary"]["boundary"], plan["inputs"], takeoff(plan)]
    return hashlib.sha256(
        json.dumps(data, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()
    ).hexdigest()


def quote(book, plan, config, on):
    on = day(on)
    bill_id = fingerprint(plan)
    rules = config.get("bills", {}).get(bill_id, {})
    gaps = []
    if rules.get("scope_reviewed") is not True:
        gaps.append("review_mounting_protection_services_and_scope")
    margin = rules.get("margin_pct", config.get("margin_pct"))
    if margin is None:
        gaps.append("missing_margin")
    else:
        margin = number(margin, maximum="99.99")
    required = {}
    missing = []

    def line(sku, u, n):
        key = clean(sku), unit(u)
        required[key] = required.get(key, D(0)) + number(n, positive=True)

    for i, (sku, u, n) in enumerate(takeoff(plan)):
        if i >= 2:
            wire = rules.get("cables", {}).get(sku)
            if wire is None:
                gaps.append("unmapped_" + sku)
                missing.append(dict(item=sku, route_m=n))
                continue
            n = number(n, positive=True) * number(wire["factor"], positive=True)
            sku = wire["sku"]
        line(sku, u, n)
    for extra in rules.get("extras", []):
        line(extra["sku"], extra["unit"], extra["quantity"])
    items = []
    cost = D(0)
    expiry = []
    for (sku, u), n in required.items():
        comp = book.compare(sku, u, n, on, config.get("fx"))
        if sku == plan["inputs"]["module"]:
            params = plan["inputs"]
            for part in book.history(sku)["parts"]:
                if any(
                    k in part and p in params and D(part[k]) != D(str(params[p]))
                    for k, p in [("wp", "wp"), ("width_mm", "width"), ("height_mm", "height")]
                ):
                    comp = dict(options=[], excluded=["module_differs_from_design"])
                    break
        items.append(dict(sku=sku, unit=u, required=str(n), **comp))
        if comp["options"]:
            choice = comp["options"][0]
            cost += D(choice["cost_pln"])
            expiry.append(choice["valid_until"])
        else:
            gaps.append("unpriced_" + sku)
    result = dict(
        bill_id=bill_id,
        date=on,
        lines=items,
        unassigned=missing,
        gaps=gaps,
        status="incomplete" if gaps else "draft",
        covered_cost_pln=str(money(cost)) if expiry else None,
        margin_pct=str(margin) if margin is not None else None,
    )
    if not gaps:
        sale = (cost / (1 - margin / 100)).quantize(D("0.01"), rounding=ROUND_CEILING)
        result.update(
            valid_until=min(expiry),
            total_net_pln=str(sale),
            gross_profit_pln=str(money(sale - cost)),
        )
    return result


def client_html(result):
    if result["status"] != "draft" or result["gaps"]:
        raise ValueError("Incomplete scope")
    parts = {"m": "m", "pcs": "szt.", "set": "kpl.", "h": "h", "pack": "opak."}
    lines = "".join(
        "<tr><td>"
        + escape(item["sku"])
        + "</td><td>"
        + escape(item["required"])
        + " "
        + parts[item["unit"]]
        + "</td></tr>"
        for item in result["lines"]
    )
    amount = f"{D(result['total_net_pln']):,.2f}".replace(",", " ").replace(".", ",")
    return f"""<!doctype html><html lang="pl"><meta charset="utf-8"><title>Oferta instalacji PV</title>
<style>body{{margin:7% auto;padding:0 6%;max-width:760px;color:#153245;font:17px/1.5 system-ui}}
strong{{color:#006556}}header{{border-top:5px solid #006556;padding-top:1em}}
td,th{{border-bottom:1px solid #cad7df;padding:.7em 0;text-align:left}}
td+td,th+th{{text-align:right}}table{{border-collapse:collapse;width:100%}}</style>
<header><strong>SZKIC DO AKCEPTACJI</strong> · {day(result["date"])}</header>
<h1>Oferta instalacji PV</h1><p>Zakres wyceny obejmuje poniższe pozycje.</p>
<table><thead><tr><th>Pozycja</th><th>Ilość</th></tr></thead><tbody>{lines}</tbody></table>
<h2>Wartość netto <strong>{amount} PLN</strong></h2>
<p>Kalkulacja ważna do {day(result["valid_until"])} włącznie.</p>
<p>Zakres techniczny i warunki handlowe wymagają zatwierdzenia przed złożeniem oferty.</p></html>"""


def load_supply(path: Path):
    from .snapshot import Snapshot, unique

    if path.stat().st_size > 1_000_000:
        raise ValueError("Profile limit")
    config = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)
    book = Ledger()
    for item in config["sources"]:
        book.ingest(path.resolve().parent, item)
    if "snapshot" in config:
        book.snapshot = Snapshot(path.resolve().parent, config["snapshot"])
    return book, config


def attach(server, find, output, bundle):
    from .server import READ, WRITE

    ledger, profile = bundle

    def now():
        return date.today().isoformat()

    def response(data):
        text = json.dumps(data, ensure_ascii=False, allow_nan=False)
        if len(text) > 150000:
            raise ToolError("Large result. Narrow the catalog outside MCP.")
        return text

    if hasattr(ledger, "snapshot"):
        from .snapshot import attach as attach_snapshot

        attach_snapshot(server, ledger.snapshot, response, READ)

    @server.tool(annotations=READ, structured_output=False)
    def pv_supplier_catalog(query: str = "", offset: int = 0, limit: int = 20) -> str:
        """Private. Search exact parts and linked evidence by SKU, article, name or brand."""
        if offset < 0 or not 1 <= limit <= 50:
            raise ToolError("Page")
        matches = [
            row
            for row in ledger.data.get("part", [])
            if any(
                query.casefold() in row.get(k, "").casefold()
                for k in ("name", "sku", "article", "brand")
            )
        ]
        return response(dict(total=len(matches), parts=matches[offset : offset + limit]))

    @server.tool(annotations=READ, structured_output=False)
    def pv_price_history(sku: str) -> str:
        """Private cost history, dated conditions, technical references and inactive records."""
        return response(ledger.history(sku))

    @server.tool(annotations=READ, structured_output=False)
    def pv_supplier_compare(sku: str, unit: str, quantity: str) -> str:
        """Private. Compare current net line costs in PLN for an exact catalog SKU and unit."""
        try:
            return response(ledger.compare(sku, unit, quantity, now(), profile.get("fx")))
        except Exception:
            raise ToolError("Invalid comparison") from None

    @server.tool(annotations=READ, structured_output=False)
    def pv_supplier_quote(proposal_id: str) -> str:
        """Private. Price a cached proposal. First option per line wins. Review gaps before export."""
        plan = find(proposal_id)
        try:
            return response(quote(ledger, plan, profile, now()))
        except Exception:
            raise ToolError("Check pricing profile and scope") from None

    if output:

        @server.tool(annotations=WRITE, structured_output=False)
        def pv_export_offer(proposal_id: str) -> str:
            """Write only a new client HTML draft for a complete operator-reviewed bill."""
            plan = find(proposal_id)
            try:
                result = quote(ledger, plan, profile, now())
                doc = client_html(result)
                path = Path(output) / ("offer-" + token_hex(10) + ".html")
                with path.open("x", encoding="utf-8") as f:
                    f.write(doc)
                return response(dict(status="draft", file=path.name))
            except Exception:
                raise ToolError(
                    "No verified draft. Check missing inputs, scope and output."
                ) from None
