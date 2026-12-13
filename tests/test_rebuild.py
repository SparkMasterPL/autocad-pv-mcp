from pathlib import Path
import json
import os
import tempfile
import unittest
from zipfile import ZipFile

from autocad_pv_mcp.rebuild import Feature, Sheet, compare, export_sheet, read_sheet
from autocad_pv_mcp.rows import Rows
from autocad_pv_mcp.string_plans import plan, read_plans
from autocad_pv_mcp.traces import Label, trace_strings


def synthetic():
    return Rows(name="Zone", module_wp=500, width_mm=1000, projected_depth_mm=2000,
                gap_mm=25, pitch_mm=4000, row_count=1, modules_per_string=3,
                strings_per_row=1, strings_per_inverter=1, origin_mm=(0, 0), angle_deg=0)


def xml():
    def point(x, y, tag="Position"):
        return f"<{tag}><X>{x}</X><Y>{y}</Y></{tag}>"

    def element(k, content):
        return f"<Elements><LayerId>{k}</LayerId><SpecificData>{content}</SpecificData>{point(0,0)}</Elements>"

    def poly(k, pts):
        return element(k, "<Polygon>" + "".join(point(x,y,"Vectors") for x,y in pts) + "</Polygon>")

    layers = ["MODULAREA", "MODULES", "CABLES", "CONFIGURATION"]
    s = "<PlanData>" + "".join(f"<Layers><Id>{i}</Id><Name>{l}</Name></Layers>" for i,l in enumerate(layers))
    for i in range(3):
        x = i * 2
        s += poly(1, [(x,0),(x+1,0),(x+1,2),(x,2),(x,0)])
        s += element(3, f"<Block><BlockName>CONFIGNUMBER</BlockName><Elements><SpecificData>"
                     f"<Text><Text>1.1.1.{i+1}</Text></Text></SpecificData>{point(x,0)}</Elements></Block>")
    return (s + poly(2, [(0.5,1),(2.5,1),(4.5,1)]) + "</PlanData>").encode()


class RebuildTests(unittest.TestCase):
    def test_large(self):
        src = Path(__file__).resolve().parents[1] / "examples/rows.json"
        sheet = Rows.model_validate_json(src.read_bytes()).layout()
        info = sheet.summary()
        self.assertEqual(info["dc_wp"], 4_000_000)
        self.assertEqual(info["counts"], {"MODULE": 6400, "STRING": 320})
        self.assertEqual(info["overlap_pairs"], 0)

    def test_limits(self):
        for update in (dict(pitch_mm=100), dict(row_count=10000)):
            with self.assertRaises(ValueError):
                synthetic().model_copy(update=update).layout()

    def test_schedule(self):
        data = synthetic().layout().model_dump()
        for update in (dict(expected_wp=10), dict(expected_modules=1),
                       dict(features=data["features"]*2)):
            with self.assertRaises(ValueError):
                Sheet.model_validate(dict(data, **update))

    def test_overlap(self):
        features = synthetic().layout().features
        duplicate = features[0].model_copy(update={"key": "Another"})
        s = Sheet(name="Test", features=features+(duplicate,), expected_modules=4, expected_wp=2000)
        self.assertEqual(s.summary()["overlap_pairs"], 1)

    def test_vertex(self):
        s = synthetic().layout()
        records = [(f.key,"PV-"+f.kind, f.kind=="MODULE",list(f.xy)) for f in s.features]
        self.assertEqual(compare(s,records)["vertices"],15)
        for invalid in (records[:-1], records+records):
            with self.assertRaises(ValueError):
                compare(s,invalid)
        for x in (0.02, float("nan")):
            records[0][3][0] = (x,0)
            with self.assertRaises(ValueError):
                compare(s,records)

    def test_xy_input(self):
        for bad in ("=bad", "../path", "A\n", "a,b"):
            with self.assertRaises(ValueError):
                Feature(key=bad, kind="TRACE", xy=[(0,0),(1,1)])
        with self.assertRaises(ValueError):
            Feature(key="X", kind="MODULE", wp=500, xy=[(0,0),(0,1),(1,0),(1,1)])

    def test_plan_reader(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"plan.zip"
            with ZipFile(path,"w") as archive:
                archive.writestr("Visu3D/StrangPlan1.xml",xml())
            s, = read_plans(path,600)
            self.assertEqual(s.expected_wp,1800)
            with ZipFile(path,"a") as archive:
                archive.writestr("Visu3D/StrangPlan2.xml",xml())
            with self.assertRaises(ValueError):
                read_plans(path,600)

    def test_bad_labels(self):
        for bad in (xml().replace(b"1.1.1.1",b"1.1.1.2"), b"<!DOCTYPE x>"+xml(),
                    xml().replace(b"2.5",b"2.7")):
            with self.assertRaises(ValueError):
                plan(bad,1,600)

    def test_dxfs(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"example.json"
            path.write_text(synthetic().layout().model_dump_json())
            s = read_sheet(path)
            a,b = (export_sheet(s,d) for _ in range(2))
            self.assertNotEqual(a["folder"],b["folder"])
            self.assertEqual(a["dxf"]["max_delta_mm"],0)

    def test_chains(self):
        mods = synthetic().layout().features[:3]
        links = tuple(Feature(key=f"A-{i}",kind="TRACE",xy=[(x,1000),(x+1025,1000)])
                      for i,x in enumerate((500,1525)))
        label = Label(name="S1", inverter="A", count=3, anchor=(500,1000))
        sheet = Sheet(name="Test",expected_modules=3,expected_wp=1500,features=mods+links)
        self.assertEqual(trace_strings(sheet,[label],100,100)["S1"],[m.key for m in mods])
        for labels in ([label,label], [label.model_copy(update={"count": 2})], []):
            with self.assertRaises(ValueError):
                trace_strings(sheet,labels,100,100)
        with self.assertRaises(ValueError):
            trace_strings(sheet,[label],100,3000)

    @unittest.skipUnless(os.name=="nt" and os.getenv("PV_TEST_CONSOLE"),"optional AutoCAD")
    def test_native_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            result = export_sheet(synthetic().layout(),d,Path(os.environ["PV_TEST_CONSOLE"]))
            self.assertEqual(result["dwg"]["vertices"],15)
