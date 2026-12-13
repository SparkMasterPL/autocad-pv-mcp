import asyncio
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import ezdxf
import numpy as np
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from shapely import box, Polygon

from autocad_pv_mcp.maps import Building, export_map
from autocad_pv_mcp.surface import parse_grid, runs, download
from autocad_pv_mcp.survey import calculate, snapshot_building

B = Building("test", box(500000, 500000, 500012, 500010), "2026-01-01T10:00:00+00:00")
SETTINGS = dict(short_mm=900, long_mm=1600, module_wp=380, edge_mm=200,
                exclusion_mm=100, gap_x_mm=50, gap_y_mm=100)


def grid():
    z = np.full((10,12), 160)
    z[0, 0] = 170
    z[2:4, 5:7] = 150
    z[6, 8] = -9999
    header = ("ncols 12\nnrows 10\nxllcorner 500000\nyllcorner 500000\n"
              "cellsize 1\nNODATA_value -9999\n")
    return (header+"\n".join(" ".join(map(str,row)) for row in z)).encode()


class SurfaceTests(unittest.TestCase):
    def setUp(self):
        self.surface = parse_grid(grid(), B, "test")

    def test_compress_exact(self):
        mask = np.random.default_rng(42).integers(0, 2, (27,53)).astype(bool)
        restored = np.zeros_like(mask, dtype=int)
        for x,y,r,t in runs(mask):
            restored[y:t,x:r] += 1
        np.testing.assert_array_equal(mask, restored)

    def test_north_first_and_missing(self):
        blocked, stats = self.surface.screen(B, None, 0.6)
        self.assertEqual(stats["higher_centres"], 1)
        self.assertEqual(stats["lower_centres"], 4)
        self.assertEqual(stats["missing_centres"], 1)
        self.assertEqual(stats["in_band_centres"], 114)
        self.assertEqual(stats["level_m"], 160)
        self.assertEqual(len(blocked), 3)
        from shapely.affinity import affine_transform
        first = affine_transform(box(500000,500009,500001,500010), B.local()[1])
        self.assertTrue(any(first.equals(k) for k in blocked))

    def test_manual_band(self):
        _, stats = self.surface.screen(B, 150, 0.1)
        self.assertEqual(stats["in_band_centres"], 4)
        for level,tolerance in [(200,0.2),(160,-1),(160,3),(float("nan"),1)]:
            with self.assertRaises(ValueError):
                self.surface.screen(B, level, tolerance)

    def test_wrong_grid(self):
        for raw in [grid().replace(b"500000",b"400000"), grid().replace(b"size 1", b"size 2"),
                    grid().replace(b"160", b"nan"), grid().replace(b"160",b"-9999").replace(b"150",b"-9999"),
                    grid()[:-6], grid().replace(b"nrows 10", b"nrows 12")]:
            with self.assertRaises(ValueError):
                parse_grid(raw, B, "test")

    def test_fringe_and_courtyard(self):
        part = Building("test", Polygon(box(500000.8,500000.8,500011.2,500009.2).exterior,
                                        [box(500003,500003,500006,500006).exterior]), B.retrieved)
        surface = parse_grid(grid(), part, "test")
        plans, _, info = calculate(part, surface, None, 0.3, [], SETTINGS)
        self.assertGreater(info["surface"]["fringe_cells"], 0)
        self.assertEqual(len(plans[0].site.keepouts), 1)
        for plan in plans:
            for _,x,y,w,h,_ in plan.rows():
                self.assertGreater(plan.site.keepouts[0].distance(box(x,y,x+w,y+h)), 100)

    def test_exclusions_and_distance(self):
        plans, blocked, info = calculate(B, self.surface, None, 0.6,
                                         [[2200,2400,8200,3900]], SETTINGS)
        for plan,v in zip(plans, info["variants"]):
            self.assertGreater(len(plan.origins),0)
            self.assertGreater(v["removed"],0)
            for _,x,y,w,h,_ in plan.rows():
                m = box(x,y,x+w,y+h)
                self.assertTrue(plan.site.roof.covers(m))
                self.assertGreaterEqual(m.distance(plan.site.roof.boundary), 200)
                self.assertTrue(all(m.distance(p)>100 for p in (*blocked,*plan.site.keepouts)))
        with self.assertRaises(ValueError):
            calculate(B, self.surface, None, 0.6, [[1,2,90000,90000]], SETTINGS)

    def test_fixed_wcs(self):
        with patch("autocad_pv_mcp.surface.build_opener") as build:
            stream = build.return_value.open.return_value.__enter__.return_value
            stream.status,stream.read.return_value = 200,grid()
            self.assertEqual(download(B), grid())
            url = build.return_value.open.call_args.args[0].full_url
            self.assertIn("BBOX=499998,499998,500014,500012", url)
            self.assertIn("COVERAGE=DSM_PL-KRON86-NH", url)

    def test_bad_snapshot(self):
        with tempfile.TemporaryDirectory() as out:
            f = Path(out)/export_map(B,out)["folder"]/"source.json"
            self.assertTrue(snapshot_building(f).polygon.equals(B.polygon))
            data = json.loads(f.read_text())
            data["building_id"] = "<script>"
            f.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                snapshot_building(f)

    def test_offline_protocol(self):
        asyncio.run(asyncio.wait_for(self.session(),45))

    async def session(self):
        with tempfile.TemporaryDirectory() as out:
            path = Path(out)
            snap = path/export_map(B,out)["folder"]/"source.json"
            asc = path/"grid.asc"
            asc.write_bytes(grid())
            params = StdioServerParameters(command=sys.executable, args=[
                "-m","autocad_pv_mcp.server","--maps","--output-dir",out,
                "--map-snapshot",str(snap),"--surface-grid",str(asc)])
            async with stdio_client(params) as (r,w):
                async with ClientSession(r,w) as c:
                    await c.initialize()
                    async def call(name, **args):
                        result = await c.call_tool(name,args)
                        self.assertFalse(result.is_error, result.content[0].text)
                        return json.loads(result.content[0].text)
                    key = (await call("pv_map_snapshot"))["handle"]
                    self.assertTrue((await c.call_tool("pv_map_layout",dict(handle=key,**SETTINGS))).is_error)
                    await call("pv_map_surface", handle=key)
                    result = await call("pv_map_layout",handle=key,**SETTINGS)
                    plan_id = result["plan_ids"]["portrait"]
                    record = await call("pv_export_concept",plan_id=plan_id)
                    root = path/record["folder"]
                    doc = ezdxf.readfile(root/"layout.dxf")
                    self.assertEqual(len(doc.modelspace().query('LWPOLYLINE[layer=="PV-DSM"]')),3)
                    self.assertIn("kWp", (root/"report.html").read_text("utf-8"))
                    self.assertEqual(json.loads((root/"concept.json").read_text())["selected"],"portrait")
                    self.assertEqual(len((root/"modules.csv").read_text().splitlines()),record["modules"]+1)
