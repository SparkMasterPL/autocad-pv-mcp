from base64 import b64encode
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile

from PIL import Image

from autocad_pv_mcp.exchange import caption, drawing, manager_check, pvsol_copy, returned
from autocad_pv_mcp.native_return import identical_pixels, check_native
from autocad_pv_mcp.obstacles import describe
from autocad_pv_mcp.proposal import propose
from autocad_pv_mcp.strings_return import compare_strings, draw_schedule, manager_strings
from autocad_pv_mcp.underlay import from_doc
from test_proposal import base, spec
from test_rebuild import xml


class Objects(unittest.TestCase):
    def setUp(self):
        self.doc, self.key = base()
        self.m = self.doc.modelspace()

    def source(self):
        return from_doc(self.doc, "0" * 64)

    def test_hatch_order_and_clearance(self):
        hatch = self.m.add_hatch()
        hatch.paths.add_polyline_path([(100, 100), (210, 100), (210, 520), (100, 520)])
        hatch.paths.add_polyline_path([(0, 0), (3500, 0), (3500, 2200), (0, 2200)])
        h = hatch.dxf.handle + ".0"
        src = self.source()
        self.assertIn(h, src.plane(self.key, [])[1])
        self.assertNotIn(h, src.plane(self.key, [], [h])[1])
        with self.assertRaises(ValueError):
            src.plane(self.key, [h], [h])
        with self.assertRaises(ValueError):
            src.plane(self.key, [], list(src.hazards))

    def test_circles_union(self):
        for r in (90, 90, 70):
            self.m.add_circle((470, 370), r)
        report = describe(self.source(), self.key)
        self.assertEqual((report["total"], report["footprints"]), (4, 2))

    def test_text_to_polyline(self):
        poly = self.m.add_polyline2d([(100, 90), (210, 90), (210, 410), (100, 410)], close=True)
        self.m.add_text("ŚWIETLIK", dxfattribs={"insert": (163, 270)})
        src = self.source()
        self.assertEqual(src.hints[poly.dxf.handle], "interior_label")
        self.assertNotIn(self.key, src.hazards)
        self.assertEqual(describe(src, self.key)["unresolved_count"], 0)

    def test_unmatched_label(self):
        self.m.add_mtext("KLAPA_DYMOWA", dxfattribs={"insert": (353, 111)})
        self.assertEqual(describe(self.source(), self.key)["unresolved_count"], 1)

    def test_block_attribute(self):
        block = self.doc.blocks.new("MEP")
        block.add_circle((0, 0), 50)
        sym = self.m.add_blockref("MEP", (290, 270))
        sym.add_attrib("NAME", "HVAC", insert=(290, 270))
        self.assertIn(sym.dxf.handle, self.source().hazards)

    def test_marked_closed_lines(self):
        pts = [(11, 10), (25, 10), (25, 23), (11, 23), (11, 10)]
        for a, b in zip(pts, pts[1:]):
            self.m.add_line(a, b, dxfattribs={"layer": "A_WYŁAZ"})
        self.assertEqual(len(self.source().plane(self.key, [])[1]), 2)
        self.m.add_line((1, 1), (3, 3), dxfattribs={"layer": "A_WYŁAZ"})
        with self.assertRaises(ValueError):
            self.source().plane(self.key, [])


def view(project, tag):
    return dict(
        project=project,
        controls=[
            dict(name="Łączna moc :  5,00 kWp", type="Text"),
            dict(name="Il. modułów :  10 szt.", type="Text"),
            dict(value=tag, type="Edit"),
            dict(name="10 M", type="Text"),
            dict(name="Inv. 1 - MPP 1 - No. 1 (Inv. 1 Str. 1)", type="Text"),
        ],
    )


class Exchange(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        doc, key = base()
        cls.plan = propose(from_doc(doc, "1" * 64), spec(key))

    def test_project_mismatch(self):
        tag = caption(self.plan)
        a, b = view("a", tag), view("b", tag)
        self.assertTrue(manager_check(self.plan, a, b)["unchanged_totals"])
        old = "Test review"
        self.assertFalse(
            manager_check(self.plan, view("a", old), view("b", old), operator_note=old)[
                "proposal_label_matched"
            ]
        )
        with self.assertRaises(ValueError):
            manager_check(self.plan, a, a)
        with self.assertRaises(ValueError):
            manager_check(self.plan, a, view("b", "other"))

    def test_manager_schedule(self):
        totals, rows = manager_strings(view("a", "x"))
        result = compare_strings(self.plan, rows, totals)
        self.assertEqual(result["counts"]["reference"]["modules"], 10)
        self.assertFalse(result["same_topology"])
        with tempfile.TemporaryDirectory() as output:
            self.assertEqual(draw_schedule(result, output)["modules"], 10)
        with self.assertRaises(ValueError):
            compare_strings(self.plan, rows * 2, dict(modules=20))

    def test_malformed_pairs(self):
        for value in ("11 M", "10.5 M", "0 M", ""):
            a = view("a", "x")
            a["controls"][-2]["name"] = value
            with self.assertRaises(ValueError):
                manager_strings(a)

    def test_duplicate_count(self):
        a = view("a", "x")
        a["controls"].append(a["controls"][1])
        with self.assertRaises(ValueError):
            manager_strings(a)

    def test_reencoded_png(self):
        png, meta = drawing(self.plan)
        self.assertEqual(meta["span_mm"], 35000)
        with Image.open(BytesIO(png)) as img:
            output = BytesIO()
            img.save(output, "PNG", compress_level=1)
            self.assertTrue(identical_pixels(png, b64encode(output.getvalue()).decode()))
            img.putpixel((1, 1), (0, 0, 0))
            output = BytesIO()
            img.save(output, "PNG")
            self.assertFalse(identical_pixels(png, b64encode(output.getvalue()).decode()))

    def test_copy_and_return(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "source.pvprj"
            area = (
                "<Elements><LayerId>0</LayerId><Position><X>0</X><Y>0</Y></Position>"
                "<SpecificData><Polygon>"
                + "".join(
                    f"<Vectors><X>{x}</X><Y>{y}</Y></Vectors>"
                    for x, y in [(0, 0), (35, 0), (35, 22), (0, 22), (0, 0)]
                )
                + "</Polygon></SpecificData></Elements>"
            )
            with ZipFile(src, "w") as z:
                z.writestr(
                    "Project.xml",
                    "<PVData><Versionsnummer>18</Versionsnummer>"
                    "<Applikation>ValentinSoftware.PV.PVSOL.premium</Applikation>"
                    "<ProjektdatenV1><Projektbeschreibung><Value>A &amp; B</Value>"
                    "</Projektbeschreibung><Projektabbildung><Value /></Projektabbildung>"
                    "</ProjektdatenV1></PVData>",
                )
                z.writestr(
                    "Visu3D/BemassungsPlan1.xml",
                    "<PlanData><Layers><Id>0</Id><Name>MODULAREA</Name></Layers>"
                    "<Layers><Id>3</Id><Name>BARREDAREAS</Name></Layers>" + area + "</PlanData>",
                )
                z.writestr(
                    "Visu3D/StrangPlan2.xml",
                    xml().replace(b"</PlanData>", area.encode() + b"</PlanData>"),
                )
            digest = sha256(src.read_bytes()).hexdigest()
            plan = dict(self.plan, summary=dict(self.plan["summary"], sha256=digest))
            receipt = pvsol_copy(plan, src, tmp)
            dest = Path(tmp) / receipt["folder"] / receipt["file"]
            result = returned(plan, dest, receipt["sha256"], 500)
            self.assertTrue(result["preview_preserved"])
            sheet = returned(plan, dest, receipt["sha256"], 500, geometry=True)
            self.assertEqual(sheet.name, "Plan-2")
            self.assertEqual(sheet.features[0].kind, "SURFACE")
            self.assertFalse(result["reference"]["matched_all"])
            self.assertEqual(sha256(src.read_bytes()).hexdigest(), digest)
            with self.assertRaises(ValueError):
                returned(plan, dest, digest, 500)
            with self.assertRaises(ValueError):
                pvsol_copy(self.plan, src, tmp)

    def test_malformed_wiring(self):
        buf = BytesIO()
        with ZipFile(buf, "w") as z:
            z.writestr(
                "Visu3D/GeometrischeDaten.xml",
                "<VerschDatenGesamt><ModulFormation>"
                "<Module><SignaturXML>a</SignaturXML></Module></ModulFormation></VerschDatenGesamt>",
            )
            z.writestr(
                "Visu3D/Modul_Verschaltung.xml",
                "<Modulverschaltung_PVSol><Verschaltung>"
                "<TeilAnlage><WechselRichter><MPP_Tracker><Strang>"
                + "<Modul><Zugehoerigkeit><GUID_Modul>a</GUID_Modul></Zugehoerigkeit></Modul>" * 2
                + "</Strang></MPP_Tracker></WechselRichter></TeilAnlage></Verschaltung></Modulverschaltung_PVSol>",
            )
        audit = check_native(buf.getvalue())
        self.assertEqual(audit["duplicate_assignments"], 1)
        self.assertEqual(audit["rows"], [])
