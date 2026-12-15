import asyncio
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
import unittest
import sys
import os

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from autocad_pv_mcp.proposal import propose
from autocad_pv_mcp.underlay import load
from test_proposal import spec, base


class QuoteSession(unittest.TestCase):
    def test_pricing_stdio(self):
        asyncio.run(asyncio.wait_for(self.pricing_session(), timeout=60))

    async def pricing_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "input.dxf"
            doc, key = base()
            doc.saveas(path)
            plan = propose(load(path), spec(key))

            from hashlib import sha256
            from autocad_pv_mcp.quotation import fingerprint

            parts = {
                "Example-500": "pcs",
                plan["summary"]["equipment"]["model"]: "pcs",
                "wire": "m",
            }
            catalog = "sku;unit\n" + "".join(f"{key};{u}\n" for key, u in parts.items())
            prices = "sku;unit;net\n" + "".join(f"{key};{u};10\n" for key, u in parts.items())
            sources = []
            for kind, text in [("part", catalog), ("price", prices)]:
                target = Path(tmp) / (kind + ".csv")
                target.write_bytes(text.encode())
                sources.append(
                    dict(
                        file=target.name,
                        kind=kind,
                        approved=True,
                        sha256=sha256(target.read_bytes()).hexdigest(),
                    )
                )
            sources[1]["defaults"] = dict(
                vendor="ConfidentialShop",
                basis="fixed",
                start="2020-01-01",
                end="2090-12-31",
                currency="PLN",
                freight="0",
            )
            reviewed = dict(
                scope_reviewed=True, cables={k: dict(sku="wire", factor=1) for k in ("DC", "AC")}
            )
            cfg = Path(tmp) / "scope.json"
            now = datetime.now(timezone.utc)
            raw = json.dumps(dict(
                vendor="LocalExample", observed=now.isoformat(),
                items=[dict(article="010", name="Demo", minimum=1, stock=3, net_piece="9")]
            )).encode()
            (Path(tmp) / "sample.json").write_bytes(raw)
            snapshot = dict(file="sample.json", sha256=sha256(raw).hexdigest(), rows=1,
                            approved=True, vendor="LocalExample",
                            valid_until=(now + timedelta(hours=1)).isoformat(),
                            mappings=[dict(sku="Test", article="010", name="Demo")])
            cfg.write_text(
                json.dumps(
                    dict(sources=sources, snapshot=snapshot, margin_pct="17",
                         bills={fingerprint(plan): reviewed})
                ),
                encoding="utf-8",
            )
            args = [
                "-m",
                "autocad_pv_mcp.server",
                "--underlay",
                str(path),
                "--supply",
                str(cfg),
                "--output-dir",
                tmp,
            ]
            async with stdio_client(
                StdioServerParameters(
                    command=sys.executable,
                    args=args,
                    env={"PYTHONPATH": os.environ["PYTHONPATH"]}
                    if os.environ.get("PYTHONPATH")
                    else None,
                )
            ) as (r, w):
                async with ClientSession(r, w) as c:
                    await c.initialize()

                    async def call(name, **kwargs):
                        result = await c.call_tool(name, kwargs)
                        self.assertFalse(result.is_error, result.content[0].text)
                        return json.loads(result.content[0].text)

                    self.assertEqual((await call("pv_underlay"))["total"], 2)
                    result = await call("pv_propose", request=spec(key).model_dump())
                    token = result["proposal_id"]
                    self.assertEqual((await call("pv_supplier_catalog"))["total"], 3)
                    snap = await call("pv_supplier_snapshot", query="010")
                    self.assertEqual(snap["matches"], 1)
                    basket = await call("pv_supplier_basket", items=[dict(sku="Test", quantity=2)])
                    self.assertEqual(basket["goods_pln"], "18.00")
                    self.assertEqual(len((await call("pv_price_history", sku="wire"))["prices"]), 1)
                    self.assertEqual(
                        (await call("pv_supplier_compare", sku="wire", unit="m", quantity="6"))[
                            "options"
                        ][0]["cost_pln"],
                        "60.00",
                    )
                    priced = await call("pv_supplier_quote", proposal_id=token)
                    self.assertEqual(priced["status"], "draft")
                    exported = await call("pv_export_offer", proposal_id=token)
                    content = (Path(tmp) / exported["file"]).read_text(encoding="utf-8")
                    self.assertNotIn("ConfidentialShop", content)
                    self.assertNotIn("LocalExample", content)
                    self.assertIn("Wartość netto", content)
