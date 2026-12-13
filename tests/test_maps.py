import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from shapely import Point, Polygon, box
from shapely.affinity import rotate, translate
from shapely.geometry import mapping
from autocad_pv_mcp import maps


def sample():
    return translate(rotate(Polygon([(0,0),(40,0),(40,10),(0,10)],
                                    holes=[[(2,2),(4,2),(4,5),(2,5)]]),
                            30, origin=(0,0)), 600000, 500000)


def response(poly):
    return dict(type="FeatureCollection", numberMatched=1,
                crs={"properties": {"name": maps.CRS}},
                features=[dict(properties={"ID_BUDYNKU":"sample-1"}, geometry=mapping(poly))])


class MapsTests(unittest.TestCase):
    def setUp(self):
        self.b = maps.Building("test", sample(), "synthetic")

    def test_selected_pin(self):
        for value in ("52.3, 21.1", "https://maps.google.pl/?q=52.3%2C21.1",
                      "https://www.google.com/maps/place/A/@52.4,21.2,15z/data=!3d52.3!4d21.1!5m1"):
            self.assertEqual(maps.pin(value), (52.3,21.1))
        self.assertAlmostEqual(maps.pin(maps.google_link(Point(600000,500000)))[0],
                               maps.INVERSE.transform(600000,500000)[1], places=7)

    def test_no_camera_or_foreign_url(self):
        for value in ("21.1,52.3", "https://www.google.com/maps/@52.3,21,10z",
                      "https://maps.google.pl.evil.test/?q=52,21", "https://example.test/?q=52,21",
                      "https://www.google.com/maps/?q=52,21&q=53,21",
                      "https://www.google.com/maps/dir/X/Y?q=52,21"):
            with self.assertRaises(ValueError):
                maps.pin(value)

    def test_short_no_follow(self):
        with patch.object(maps,"build_opener") as op:
            op.return_value.open.side_effect=HTTPError("",302,"",
                                {"Location":"https://example.test/?q=52,21"},None)
            with self.assertRaises(ValueError):
                maps.locate("https://maps.app.goo.gl/ABcd?x=1",False)
            op.return_value.open.assert_called_once_with("https://maps.app.goo.gl/ABcd",timeout=10)

    def test_wfs_axis(self):
        with patch.object(maps, "fetch", return_value=response(sample())) as get:
            parts, truncated = maps.buildings(Point(600000,500000),20)
            url, query = get.call_args.args
            self.assertEqual(url,maps.WFS)
            self.assertTrue(query["BBOX"].startswith("499980.000,599980.000,500020.000,600020.000,"))
            self.assertFalse(truncated)
            self.assertEqual(parts[0].identifier,"sample-1")

    def test_refuse_wrong_crs_or_axes(self):
        wrong = response(sample())
        wrong["crs"]["properties"]["name"]="EPSG:4326"
        for data in (wrong,response(box(500000,600000,500005,600005))):
            with patch.object(maps,"fetch",return_value=data),self.assertRaises(ValueError):
                maps.buildings(Point(600000,500000),20)

    def test_exact_address(self):
        data={"type":"address","results":{"1":{"accuracy":"1","number":"1","x":"600000","y":"500000"}}}
        with patch.object(maps,"fetch",return_value=data):
            self.assertEqual(maps.locate("Example 1",True)[0],Point(600000,500000))
            data["results"]["1"]["accuracy"]="0.9"
            with self.assertRaises(ValueError):
                maps.locate("Example 1",True)

    def test_rotated_holes(self):
        a=self.b.summary()
        self.assertEqual([a[k] for k in ("length_m","width_m","footprint_m2","outer_perimeter_m",
                         "perimeter_with_holes_m","long_axis_grid_bearing_deg")],[40,10,394,100,110,60])
        self.assertEqual([v["length_m"] for v in self.b.edges(1)],[2,3,2,3])

    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            result=maps.export_map(self.b,d)
            folder=Path(d)/result["folder"]
            site=maps.read_site(folder/"layout.dxf")
            self.assertAlmostEqual(site.roof.area,400e6,places=1)
            self.assertAlmostEqual(site.keepouts[0].area,6e6,places=1)
            self.assertEqual(len((folder/"edges.csv").read_text().splitlines()),9)
            self.assertTrue(result["site_schema_compatible"])
            self.assertNotEqual(result["folder"],maps.export_map(self.b,d)["folder"])

    def test_non_google_never_gets_key(self):
        with self.assertRaises(ValueError):
            maps.fetch(maps.WFS,{},"fake")
        with self.assertRaises(ValueError):
            maps.fetch("https://example.test",{})

    def test_google_independent_coverage(self):
        data={"center":{"latitude":52,"longitude":21},"solarPotential":{
              "buildingStats":{"groundAreaMeters2":95},"wholeRoofStats":{"areaMeters2":80},
              "roofSegmentStats":[{"stats":{"areaMeters2":25},"pitchDegrees":20}]}}
        with patch.dict(os.environ,GOOGLE_MAPS_API_KEY="fixture"),patch.object(
                maps,"fetch",return_value=data) as get:
            result=maps.solar("52,21")
            self.assertEqual(result["assigned_roof_m2"],80)
            self.assertEqual(result["building_ground_m2"],95)
            self.assertIsNone(result["assigned_ground_m2"])
            self.assertEqual(result["segments"][0]["pitch_deg"],20)
            self.assertNotIn("fixture",json.dumps(result))
            self.assertEqual(get.call_args.args[0],maps.SOLAR)
            data["center"]["latitude"]=53
            with self.assertRaises(ValueError):
                maps.solar("52,21")

    def test_protocol(self):
        asyncio.run(asyncio.wait_for(self.session(),45))

    async def session(self):
        params=StdioServerParameters(command=sys.executable,
                 args=["-m","autocad_pv_mcp.server","--maps","--google-solar"],
                 env={"GOOGLE_MAPS_API_KEY":""})
        async with stdio_client(params) as (r,w):
            async with ClientSession(r,w) as c:
                await c.initialize()
                tools={t.name:t for t in (await c.list_tools()).tools}
                self.assertEqual(set(tools),{"pv_map_buildings","pv_map_edges","pv_google_roof",
                                             "pv_map_surface","pv_map_layout"})
                self.assertTrue(tools["pv_map_buildings"].annotations.open_world_hint)
                self.assertFalse(tools["pv_map_edges"].annotations.open_world_hint)
                for name,args in [("pv_google_roof",dict(location="52,21")),
                                  ("pv_map_edges",dict(handle="invalid")),
                                  ("pv_map_buildings",dict(location="not a pin"))]:
                    self.assertTrue((await c.call_tool(name,args)).is_error)
