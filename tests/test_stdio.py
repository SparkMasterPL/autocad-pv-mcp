import asyncio
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from examples.make_demo import make


class ProtocolTests(unittest.TestCase):
    def test_bad_path_redacted(self):
        r = subprocess.run([sys.executable, "-m", "autocad_pv_mcp.server",
                            "--site", "PRIVATE_MISSING.dxf"], capture_output=True, timeout=30)
        self.assertEqual(r.returncode, 2)
        self.assertEqual(r.stdout, b"")
        self.assertNotIn(b"PRIVATE_MISSING", r.stderr)

    def test_read_only(self):
        asyncio.run(asyncio.wait_for(self.session(None), timeout=55))

    def test_export(self):
        with tempfile.TemporaryDirectory() as d:
            asyncio.run(asyncio.wait_for(self.session(Path(d)), timeout=55))

    async def session(self, folder):
        args = ["-m", "autocad_pv_mcp.server"]
        if folder:
            site = folder / "source.dxf"
            make(site)
            args.extend(["--site", str(site), "--output-dir", str(folder)])
        else:
            args.append("--demo")
        params = StdioServerParameters(command=sys.executable, args=args)
        async with stdio_client(params) as (reader, writer):
            async with ClientSession(reader, writer) as session:
                await session.initialize()
                tools = (await session.list_tools()).tools
                expected = {"pv_site", "pv_compare", "pv_modules", "pv_design_dc", "pv_strings"}
                if folder:
                    expected.update(("pv_export", "pv_export_dc"))
                self.assertEqual({t.name for t in tools}, expected)
                for tool in tools:
                    self.assertEqual(tool.annotations.read_only_hint, not tool.name.startswith("pv_export"))

                async def invoke(name, **kwargs):
                    result = await session.call_tool(name, kwargs)
                    self.assertFalse(result.is_error)
                    return json.loads(result.content[0].text)

                self.assertEqual((await invoke("pv_site"))["area_m2"], 245)
                params = dict(short_mm=1134, long_mm=1762, module_wp=450, edge_mm=600,
                              exclusion_mm=300, gap_x_mm=20, gap_y_mm=40)
                a, b = await invoke("pv_compare", **params)
                self.assertEqual((a["modules"], b["modules"]), (80, 78))
                key = a["plan_id"]
                page = await invoke("pv_modules", plan_id=key, offset=4, limit=1)
                self.assertEqual(page["modules_xy"][0][0], "M0005")
                bad = await session.call_tool("pv_modules", {"plan_id": key, "limit": 101})
                self.assertTrue(bad.is_error)
                from examples.dc_demo import LIMITS, POSITIONS
                dc = await invoke("pv_design_dc", plan_id=key, limits=LIMITS.model_dump(),
                                  candidates=[p.model_dump() for p in POSITIONS])
                circuits = await invoke("pv_strings", design_id=dc["design_id"])
                self.assertEqual(len(circuits), 4)
                self.assertIn("M0001", [m for c in circuits for m in c["module_order"]])
                if folder:
                    args = {"design_id": dc["design_id"]}
                    bad = await session.call_tool("pv_export_dc", dict(**args, dwg=True))
                    self.assertTrue(bad.is_error)
                    saved_dc = await invoke("pv_export_dc", **args)
                    self.assertEqual(len(saved_dc["files"]), 8)
                    self.assertTrue((folder / saved_dc["folder"] / "report.html").exists())
                    bad = await session.call_tool("pv_export", {"plan_id": "../../bad"})
                    self.assertTrue(bad.is_error)
                    saved = await invoke("pv_export", plan_id=key)
                    self.assertTrue((folder / saved["folder"] / "layout.dxf").is_file())
                    self.assertTrue((folder / saved["folder"] / "modules.csv").is_file())
