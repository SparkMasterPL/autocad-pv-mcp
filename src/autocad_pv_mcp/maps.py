"""Explicit Polish building lookup. No fetching arbitrary input URLs or image tracing."""
import csv
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import math
import os
from importlib.metadata import version
from secrets import token_hex
from urllib.error import HTTPError
from pathlib import Path
import re
from tempfile import mkdtemp
from types import SimpleNamespace
from urllib.parse import parse_qs, unquote, urlencode, urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, Request

import ezdxf
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations
from pyproj import Transformer
from shapely import Point, Polygon
from shapely.geometry import shape, mapping
from shapely.affinity import affine_transform

from .drawing import write_dxf, read_site
from .native import convert

WFS = "https://mapy.geoportal.gov.pl/wss/service/PZGIK/EGIB/WFS/UslugaZbiorcza"
ADDRESS = "https://services.gugik.gov.pl/uug/"
SOLAR = "https://solar.googleapis.com/v1/buildingInsights:findClosest"
CRS = "urn:ogc:def:crs:EPSG::2180"
PROJECT = Transformer.from_crs(4326, 2180, always_xy=True)
INVERSE = Transformer.from_crs(2180, 4326, always_xy=True)
NUMBER = r"-?\d{1,3}(?:\.\d{1,16})?"
MAX_BYTES = 4_000_000


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def fetch(url, params, key=None):
    if url not in (ADDRESS, WFS, SOLAR) or bool(key) != (url == SOLAR):
        raise ValueError("Invalid service configuration")
    req = Request(url + "?" + urlencode(params), headers={"Accept": "application/json"})
    if key:
        req.add_header("X-Goog-Api-Key", key)
    with build_opener(NoRedirect()).open(req, timeout=25) as response:
        raw = response.read(MAX_BYTES + 1)
        if response.status != 200 or len(raw) > MAX_BYTES:
            raise ValueError("Missing or oversized response")
    return json.loads(raw.decode("utf-8-sig"))


def lat_lon(lat, lon):
    lat, lon = float(lat), float(lon)
    if not (49-0.1 <= lat <= 55.1 and 14 <= lon <= 24.3):
        raise ValueError("Check latitude and longitude for Poland")
    return lat, lon


def pin(value):
    """Use a selected pin, never a camera centre, business name or navigation route."""
    value = value.strip()
    if len(value) > 4096:
        raise ValueError("Link too long")
    if value.startswith("https://"):
        url = urlsplit(value)
        if (url.netloc.lower() not in {h + "." + t for h in ("google", "www.google", "maps.google")
                                     for t in ("com", "pl")}
                or not (url.path.startswith("/maps/") or url.path in ("", "/", "/maps"))
                or url.path.startswith("/maps/dir")):
            raise ValueError("Use full Google Maps pin URL")
        qs = parse_qs(url.query, max_num_fields=50)
        values = qs.get("query", []) + qs.get("q", [])
        for field in [url.path, *qs.get("data", [])]:
            for a, b in re.findall(r"!3d("+NUMBER+r")!4d("+NUMBER+r")(?=!|/|$)", unquote(field)):
                values.append(a+","+b)
        if len(set(values)) != 1:
            raise ValueError("Use one explicit pin")
        value = values[0]
    match = re.fullmatch(r"\s*("+NUMBER+r")\s*,\s*("+NUMBER+r")\s*", value)
    if not match:
        raise ValueError("Use latitude,longitude")
    return lat_lon(*match.groups())


def locate(value, address):
    if not address:
        short = re.fullmatch(r"https://maps\.app\.goo\.gl/([A-Za-z0-9_-]{4,100})(?:\?[^\s#]{0,512})?", value)
        if short:
            # One request to a fixed host. Only parse the target, never fetch it.
            try:
                with build_opener(NoRedirect()).open(
                        "https://maps.app.goo.gl/" + short[1], timeout=10):
                    raise ValueError("Expand this link in Maps")
            except HTTPError as exc:
                with exc:
                    if exc.code not in (301, 302, 303, 307, 308):
                        raise
                    value = exc.headers["Location"]
        lat, lon = pin(value)
        return Point(PROJECT.transform(lon, lat)), None
    if not 3 <= len(value.strip()) <= 200 or "://" in value or not value.isprintable():
        raise ValueError("Check Polish street address")
    data = fetch(ADDRESS, {"request": "GetAddress", "address": value})
    row, = data["results"].values()
    if data["type"] != "address" or not row.get("number") or float(row["accuracy"]) != 1:
        raise ValueError("Use a full unambiguous address or pin")
    pt = Point(float(row["x"]), float(row["y"]))
    lat_lon(*reversed(INVERSE.transform(pt.x, pt.y)))
    return pt, {k: str(row.get(k) or "")[:100] for k in ("city", "street", "number")}


def google_link(point):
    lon, lat = INVERSE.transform(point.x, point.y)
    return "https://www.google.com/maps/search/?" + urlencode(
        {"api": 1, "query": f"{lat:.8f},{lon:.8f}"})


@dataclass(frozen=True)
class Building:
    identifier: str
    polygon: Polygon
    retrieved: str
    part: int = 1
    parts: int = 1

    def frame(self):
        ring = list(self.polygon.minimum_rotated_rectangle.exterior.coords)
        sides = sorted(((math.dist(a, b), math.atan2(b[1]-a[1], b[0]-a[0]) % math.pi)
                        for a, b in zip(ring, ring[1:])))
        length, angle = sides[-1]
        return length, sides[0][0], angle

    def summary(self):
        length, width, angle = self.frame()
        p = self.polygon
        return dict(building_id=self.identifier, part=self.part, parts=self.parts,
                    length_m=round(length, 2), width_m=round(width, 2),
                    footprint_m2=round(p.area, 2), outer_perimeter_m=round(p.exterior.length, 2),
                    perimeter_with_holes_m=round(p.length, 2), holes=len(p.interiors),
                    outer_edges=len(p.exterior.coords)-1,
                    long_axis_grid_bearing_deg=round((90-math.degrees(angle)) % 180, 3) % 180,
                    envelope_fill_pct=round(100*p.area/(length*width), 2),
                    google_maps=google_link(p.representative_point()), retrieved_utc=self.retrieved)

    def edges(self, ring=0):
        if not 0 <= ring <= len(self.polygon.interiors):
            raise ValueError("Unknown ring")
        line = self.polygon.interiors[ring-1] if ring else self.polygon.exterior
        for i, (a, b) in enumerate(zip(line.coords, list(line.coords)[1:]), 1):
            yield dict(edge=i, length_m=round(math.dist(a, b), 3),
                       start_en_m=[round(v, 4) for v in a], end_en_m=[round(v, 4) for v in b])

    def local(self):
        angle = self.frame()[2]
        c, s = math.cos(angle), math.sin(angle)
        left, bottom, _, _ = affine_transform(self.polygon, [c, s, -s, c, 0, 0]).bounds
        matrix = [1000*c, 1000*s, -1000*s, 1000*c, -1000*left, -1000*bottom]
        return affine_transform(self.polygon, matrix), matrix


def buildings(pt, radius):
    if type(radius) is not int or not 1 <= radius <= 100:
        raise ValueError("Use 1 to 100 metres")
    # EPSG:2180 WFS 2.0 BBOX uses northing,easting. GUGiK JSON uses easting,northing.
    bbox = ",".join(f"{n:.3f}" for n in (pt.y-radius, pt.x-radius, pt.y+radius, pt.x+radius))
    data = fetch(WFS, dict(SERVICE="WFS", REQUEST="GetFeature", VERSION="2.0.0",
                           TYPENAMES="ms:budynki", SRSNAME=CRS, BBOX=bbox+","+CRS,
                           COUNT=40, OUTPUTFORMAT="application/json"))
    if (data["type"] != "FeatureCollection" or data["crs"]["properties"]["name"] != CRS
            or len(data["features"]) > 40):
        raise ValueError("Check CRS and response")
    result = []
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for f in data["features"]:
        ident = f["properties"]["ID_BUDYNKU"]
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,119}", ident):
            raise ValueError("Unexpected building identifier")
        geom = shape(f["geometry"])
        if (geom.geom_type not in ("Polygon", "MultiPolygon") or not geom.is_valid
                or geom.is_empty or geom.has_z or getattr(geom, "has_m", False)
                or geom.distance(pt) > radius*math.sqrt(2)+0.01):
            raise ValueError("Check building geometry or axes")
        parts = list(geom.geoms) if geom.geom_type == "MultiPolygon" else [geom]
        for i, poly in enumerate(parts, 1):
            if (len(poly.interiors)>128 or len(poly.exterior.coords)>10000
                    or any(len(h.coords)>10000 for h in poly.interiors)
                    or not 0 < poly.area <= 100_000_000):
                raise ValueError("Unsupported polygon")
            if poly.distance(pt) <= radius:
                result.append(Building(ident, poly, now, i, len(parts)))
    result.sort(key=lambda b: b.polygon.distance(pt))
    truncated = (len(result)>20 or len(data["features"])>=40
                 or str(data.get("numberMatched", "unknown")) != str(len(data["features"])))
    return result[:20], truncated


def export_map(building, output, exe=None):
    folder = Path(mkdtemp(prefix="pv-", dir=Path(output).resolve()))
    poly, matrix = building.local()
    rings = [poly.exterior, *poly.interiors]
    outlines = [("PV-EXCLUDE" if i else "PV-ROOF", list(r.coords)[:-1])
                for i, r in enumerate(rings)]
    write_dxf(folder/"layout.dxf", outlines)
    doc = ezdxf.readfile(folder/"layout.dxf")
    actual = list(doc.modelspace())
    if doc.units != 4 or len(actual) != len(outlines):
        raise ValueError("DXF mismatch")
    for entity, (layer, points) in zip(actual, outlines):
        if (not entity.closed or entity.dxf.layer != layer or len(entity) != len(points)
                or any(math.dist(a,b)>0.01 for a,b in zip(entity.get_points("xy"), points))):
            raise ValueError("DXF vertex mismatch")
    compatible = len(rings) <= 129 and all(len(r.coords) <= 4097 for r in rings)
    if compatible:
        read_site(folder/"layout.dxf")
    if exe:
        stub = SimpleNamespace(site=SimpleNamespace(keepouts=rings[1:]), origins=())
        convert(stub, folder, exe)
    with (folder/"edges.csv").open("x", encoding="ascii", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["ring", "edge", "length_m", "E1", "N1", "E2", "N2"])
        for i in range(len(rings)):
            for e in building.edges(i):
                writer.writerow([i, e["edge"], e["length_m"], *e["start_en_m"], *e["end_en_m"]])
    record = dict(folder=folder.name, source="Geoportal.gov.pl / GUGiK EGiB", service=WFS,
                  units="EPSG:2180 E,N m to local XY mm", affine_abcdef=matrix,
                  equation="x=aE+bN+e, y=cE+dN+f", site_schema_compatible=compatible,
                  dwg_layer_counts_verified=bool(exe), dxf_vertices_verified=True,
                  scope="Cadastral footprint only. Verify roof planes, pitch and obstacles.",
                  **building.summary())
    (folder/"source.json").write_text(json.dumps(dict(record, geometry_en_m=mapping(building.polygon)),
                                                indent=2),encoding="utf-8")
    return record


def solar(location):
    key = os.getenv("GOOGLE_MAPS_API_KEY")
    if not key:
        raise ToolError("Configure GOOGLE_MAPS_API_KEY locally before starting the maps server.")
    lat, lon = pin(location)
    data = fetch(SOLAR, {"location.latitude": lat, "location.longitude": lon,
                         "requiredQuality": "LOW"}, key=key)
    potential = data["solarPotential"]
    center = data["center"]
    target = Point(PROJECT.transform(lon, lat))
    point = Point(PROJECT.transform(center["longitude"], center["latitude"]))
    distance = target.distance(point)
    if not math.isfinite(distance) or distance > 51:
        raise ValueError("Check Google building centre")

    def metric(d, key, low=0, high=1e9):
        x = d.get(key)
        if x is None:
            return None
        if type(x) not in (int, float) or not low <= x <= high:
            raise ValueError("Check Google measurement")
        return x

    segments = potential.get("roofSegmentStats", [])
    part = potential.get("wholeRoofStats", {})
    return dict(attribution="Google Maps", google_maps=google_link(point),
                nearest_center_distance_m=round(distance, 2),
                imagery_date=data.get("imageryDate"), imagery_quality=data.get("imageryQuality"),
                building_ground_m2=metric(potential.get("buildingStats", {}), "groundAreaMeters2"),
                assigned_roof_m2=metric(part, "areaMeters2"),
                assigned_ground_m2=metric(part, "groundAreaMeters2"),
                segment_count=len(segments), segments_truncated=len(segments)>100,
                segments=[dict(pitch_deg=metric(s, "pitchDegrees", 0, 90),
                               azimuth_deg=metric(s, "azimuthDegrees", 0, 360),
                               roof_m2=metric(s.get("stats", {}), "areaMeters2"))
                          for s in segments[:100]],
                scope="Nearest Google building only. Verify identity and coverage. No cadastral match.")


def map_server(output=None, console=None, google=False, snapshot=None, grid=None):
    server = MCPServer(name="autocad-pv-mcp", version=version("autocad-pv-mcp"),
                       instructions="Consult source and coverage before using cadastral measurements. "
                       "Confirm the building part before exporting. A footprint is not a roof survey.")
    network = ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=True)
    read = ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False)
    write = ToolAnnotations(read_only_hint=False, destructive_hint=False,
                            idempotent_hint=False, open_world_hint=False)
    selections = {}

    def selected(handle):
        if handle not in selections:
            raise ToolError("Unknown building. Repeat lookup and select a returned part.")
        return selections[handle]

    @server.tool(annotations=network, structured_output=False)
    def pv_map_buildings(location: str, address: bool = False, radius_m: int = 30) -> str:
        """Find Polish building parts via GUGiK. Supply latitude,longitude or Google Maps pin.
        Set address=true only for a Polish postal address. Short links contact Google.
        Dimensions are sides of the minimum rotated envelope, not individual walls.
        """
        try:
            point, matched = locate(location, address)
            candidates, truncated = buildings(point, radius_m)
            entries = []
            for b in candidates:
                handle = token_hex(8)
                entries.append(dict(handle=handle, covers_pin=b.polygon.covers(point),
                                    distance_m=round(point.distance(b.polygon), 2), **b.summary()))
                selections[handle] = b
                if len(selections) > 40:
                    del selections[next(iter(selections))]
            return json.dumps(dict(source="Geoportal.gov.pl / GUGiK EGiB", service=WFS,
                                   matched_address=matched, google_maps=google_link(point),
                                   pin_en_m=[round(point.x, 3), round(point.y, 3)],
                                   crs="EPSG:2180", buildings=entries, possibly_incomplete=truncated,
                                   scope="Plan footprint only. Empty result does not prove absence."))
        except HTTPError as exc:
            raise ToolError(f"Location service HTTP {exc.code}. No verified result.") from None
        except Exception:
            raise ToolError("Check Polish pin, exact address, WFS availability and geometry. "
                            "Expand short links and use a selected pin, not a camera view.") from None

    @server.tool(annotations=read, structured_output=False)
    def pv_map_edges(handle: str, ring: int = 0, offset: int = 0, limit: int = 25) -> str:
        """Return boundary segments in metres. Ring 0 is exterior, 1..n are holes."""
        b = selected(handle)
        if not (0 <= ring <= len(b.polygon.interiors) and offset >= 0 and 1 <= limit <= 100):
            raise ToolError("Check ring and page bounds")
        edges = list(b.edges(ring))
        return json.dumps(dict(ring=ring, total=len(edges), edges=edges[offset:offset+limit]))

    if google:
        @server.tool(annotations=network, structured_output=False)
        def pv_google_roof(location: str) -> str:
            """Billable Google Solar API lookup for one user-supplied lat,lon or full pin.
            Show Google Maps attribution. Do not equate closest centre to a verified site.
            """
            try:
                return json.dumps(solar(location), allow_nan=False)
            except ToolError:
                raise
            except HTTPError as exc:
                raise ToolError(f"Solar API HTTP {exc.code}. Check coverage and key access.") from None
            except Exception:
                raise ToolError("No verified Solar API result. Check pin and service.") from None

    if output is not None:
        @server.tool(annotations=write, structured_output=False)
        def pv_export_map(handle: str, dwg: bool = False) -> str:
            """Save the selected EGiB part, holes, coordinate transform and edges in a fresh directory."""
            b = selected(handle)
            if dwg and not console:
                raise ToolError("Configure a trusted console")
            try:
                return json.dumps(export_map(b, output, console if dwg else None))
            except Exception:
                raise ToolError("Export unverified. Discard partial files.") from None
    from .survey import register
    register(server, selected, selections, output, console, network, read, write, snapshot, grid)
    return server
