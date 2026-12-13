import asyncio
import json
from pathlib import Path
import os
import sys
import tempfile
import unittest
import zipfile

import ezdxf
import shapely as sh
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from autocad_pv_mcp.concept_export import (
    compare_drawing,
    deliver,
    difference,
    peer_readback,
    read_reference,
)
from autocad_pv_mcp.proposal import Request, Mesh, propose, select
from autocad_pv_mcp.underlay import from_doc, load


def base():
    doc = ezdxf.new(units=5)
    frame = doc.modelspace().add_lwpolyline(
        [(0, 0), (3500, 0), (3500, 2200), (0, 2200)], close=True
    )
    doc.modelspace().add_circle((1200, 1100), 200, dxfattribs={"layer": "HVAC"})
    return doc, frame.dxf.handle


def spec(key, **overrides):
    args = dict(
        boundary=key,
        module="Example-500",
        wp=500,
        width=1100,
        height=2100,
        edge=500,
        clearance=300,
        gap_x=40,
        gap_y=150,
        angles=[0, 5],
        max_system_v=1000,
        target_dc_ac=1.15,
        cold_voc_mv=50000,
        low_vmp_mv=30000,
        high_vmp_mv=43000,
        operating_ma=13000,
        short_ma=18000,
        route_clearance=150,
        dc_drop=3000,
        ac_drop=2000,
        spare_pct=10,
    )
    return Request(**(args | overrides))


class ConceptTests(unittest.TestCase):
    def setUp(self):
        doc, self.key = base()
        self.source = from_doc(doc, "0" * 64)
        self.req = spec(self.key)

    def test_scale_and_hazard(self):
        outer, zones = self.source.plane(self.key, [])
        self.assertEqual(outer.bounds, (0, 0, 35000, 22000))
        self.assertEqual(len(zones), 1)
        self.assertTrue(next(iter(zones.values())).covers(sh.Point(14000, 11000)))
        with self.assertRaises(ValueError):
            self.source.plane(next(iter(zones)), [])

    def test_bad_geometry(self):
        doc, key = base()
        doc.modelspace().add_line((1, 1), (3, 4), dxfattribs={"layer": "chimney"})
        with self.assertRaises(ValueError):
            from_doc(doc, "0" * 64).plane(key, [])
        doc.units = 0
        with self.assertRaises(ValueError):
            from_doc(doc, "0" * 64)

    def test_arc(self):
        doc, key = base()
        doc.modelspace()[0].set_points([(0, 0, 0, 0, 0.2), (3500, 0), (3500, 2200), (0, 2200)])
        self.assertGreater(len(from_doc(doc, "").boundaries[key].exterior.coords), 10)

    def test_reject(self):
        for args in (
            dict(angles=[float("nan")]),
            dict(aisle=100),
            dict(operating_ma=25000),
            dict(module="=FORMULA"),
            dict(gap_x=-1),
            dict(extra=1),
        ):
            with self.assertRaises(ValueError):
                spec(self.key, **args)

    def test_bank_limits(self):
        for count in (30, 81, 120, 400, 3200):
            x = select(count, self.req)
            strings = [n for inv in x["banks"] for mppt in inv for n in mppt]
            self.assertEqual(sum(strings), count)
            self.assertTrue(all(7 <= n <= 19 for n in strings))
            self.assertTrue(all(len(set(ch)) == 1 for inv in x["banks"] for ch in inv))
        with self.assertRaises(ValueError):
            select(24, spec(self.key, operating_ma=31000, short_ma=36000))

    def test_detour(self):
        hole = sh.box(4000, 2000, 6000, 8000)
        mesh = Mesh(sh.box(0, 0, 10000, 10000), [hole], 200)
        line = sh.LineString(mesh.path((500, 4000), (9000, 4000)))
        self.assertGreater(len(line.coords), 2)
        self.assertGreaterEqual(line.distance(hole), 200)
        split = Mesh(sh.box(0, 0, 10000, 10000), [sh.box(4000, 0, 6000, 10000)], 200)
        with self.assertRaises(ValueError):
            split.path((500, 4000), (9000, 4000))

    def test_proposal(self):
        plan = propose(self.source, spec(self.key, max_span=19000, aisle=1400, module_limit=160))
        used = [i for c in plan["circuits"] for i in c["modules"]]
        self.assertEqual(sorted(used), sorted(plan["modules"]))
        self.assertLessEqual(len(used), 160)
        mask = sh.union_all(plan["aisles"] + list(plan["excluded"].values()))
        self.assertGreater(sh.union_all(list(plan["modules"].values())).distance(mask), 300)
        self.assertEqual(plan["quantities"]["DC"]["vertical_m"], len(plan["circuits"]) * 6)

    def test_compare(self):
        plan = propose(self.source, self.req)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            info = deliver(plan, out)
            folder = out / info["folder"]
            ref = read_reference(folder / "geometry.csv")
            diff = compare_drawing(plan, ref)
            self.assertEqual(diff["delta_modules"], 0)
            self.assertAlmostEqual(diff["reference_covered_pct"], 100)
            self.assertIn("f ", (folder / "surface.obj").read_text())
            self.assertEqual(
                difference(plan, {"modules": 1})["delta"]["modules"], len(plan["modules"]) - 1
            )
            with self.assertRaises(ValueError):
                difference(plan, {"unknown": 0})
            with self.assertRaises(ValueError):
                compare_drawing(plan, ("a", [(500, sh.box(-5, -5, -1, -1))]))
            with self.assertRaises(ValueError):
                read_reference(folder / "strings.csv")

    def test_reference_checks(self):
        plan = propose(self.source, self.req)
        data = {"summary": {"field_count": 2}, "wiring": {}}
        self.assertEqual(peer_readback(plan, data)["pvsol"], "incompatible_or_multiple_frames")
        with self.assertRaises(ValueError):
            peer_readback(plan, {"sav": {"exch_marker": False}})
        count = len(plan["modules"])
        layout = [[c["inv"], c["mppt"], c["input"], len(c["modules"])] for c in plan["circuits"]]
        data = dict(
            summary=dict(field_count=1, declared_modules=count),
            wiring=dict(
                status="matched",
                strings=len(layout),
                inverters=len(plan["stations"]),
                module_records=count,
                unique_assigned_modules=count,
                string_layout=layout,
            ),
        )
        self.assertTrue(peer_readback(plan, data)["pvsol"]["same_topology"])
        layout[0][-1] += 1
        self.assertFalse(peer_readback(plan, data)["pvsol"]["same_topology"])

    def test_pvprj(self):
        xml = (
            "<PlanData><Layers><Id>0</Id><Name>MODULAREA</Name></Layers>"
            "<Layers><Id>3</Id><Name>BARREDAREAS</Name></Layers>"
            "<Elements><LayerId>1</LayerId></Elements>"
            "<Elements><LayerId>0</LayerId><Position><X>1</X><Y>2</Y></Position>"
            "<SpecificData><Polygon>"
            + "".join(
                f"<Vectors><X>{x}</X><Y>{y}</Y></Vectors>"
                for x, y in [(0, 0), (5, 0), (5, 9), (0, 9), (0, 0)]
            )
            + "</Polygon></SpecificData></Elements></PlanData>"
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "source.pvprj"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("Visu3D/BemassungsPlan1.xml", xml)
            src = load(path)
            self.assertEqual(src.boundaries["P1"].area, 45e6)
            with self.assertRaises(ValueError):
                src.plane("P1", ["P2"])

    def test_nonsequential_and_ambiguous_frames(self):
        from hashlib import sha256
        from autocad_pv_mcp.concept_export import matching_sheet
        from test_rebuild import xml

        plan = propose(self.source, self.req)
        points = "".join(
            f"<Vectors><X>{x}</X><Y>{y}</Y></Vectors>"
            for x, y in [(0, 0), (35, 0), (35, 22), (0, 22), (0, 0)]
        )
        area = (
            "<Elements><LayerId>0</LayerId><Position><X>0</X><Y>0</Y></Position>"
            "<SpecificData><Polygon>" + points + "</Polygon></SpecificData></Elements>"
        )
        raw = xml().replace(b"</PlanData>", area.encode() + b"</PlanData>")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "source.pvprj"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("Visu3D/StrangPlan6.xml", raw)
            plan["summary"]["sha256"] = sha256(path.read_bytes()).hexdigest()
            self.assertEqual(matching_sheet(plan, path, 500)["reference_sheet"], "Plan-6")
            with zipfile.ZipFile(path, "a") as archive:
                archive.writestr("Visu3D/StrangPlan7.xml", raw)
            with self.assertRaisesRegex(ValueError, "changed"):
                matching_sheet(plan, path, 500)
            plan["summary"]["sha256"] = sha256(path.read_bytes()).hexdigest()
            with self.assertRaisesRegex(ValueError, "repeated"):
                matching_sheet(plan, path, 500)

    def test_stdio_underlay(self):
        asyncio.run(asyncio.wait_for(self.session(), timeout=60))

    async def session(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "input.dxf"
            doc, key = base()
            doc.saveas(path)
            plan = propose(load(path), spec(key))
            folder = Path(tmp) / deliver(plan, Path(tmp))["folder"]
            args = [
                "-m",
                "autocad_pv_mcp.server",
                "--underlay",
                str(path),
                "--designer-csv",
                str(folder / "geometry.csv"),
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
                    diff = await call("pv_compare_drawing", proposal_id=token)
                    self.assertEqual(diff["drawing"]["delta_kwp"], 0)
                    info = await call("pv_export_proposal", proposal_id=token)
                    self.assertTrue((Path(tmp) / info["folder"] / "layout.dxf").is_file())
