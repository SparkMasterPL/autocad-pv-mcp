"""Session-bound Geoportal surface screening and preliminary plan export."""
from datetime import datetime, timezone
from html import escape
import json
from pathlib import Path
import re
from secrets import token_hex

from mcp.server.mcpserver.exceptions import ToolError
from shapely import Polygon, box
from shapely.geometry import shape

from .drawing import export
from .layout import Site, compare
from .maps import Building, WFS
from .native import convert
from .surface import download, parse_grid, MAX_BYTES, COVERAGE, WCS

LIMITS = ("Horizontal screening only. Check roof geometry, load, access, fire paths, "
          "shading and small or flush obstacles before quoting.")


def bounded(path, limit):
    with Path(path).open("rb") as stream:
        raw = stream.read(limit+1)
    if len(raw) > limit:
        raise ValueError("File too large")
    return raw


def snapshot_building(path):
    data = json.loads(bounded(path, 4_000_000))
    geom = shape(data["geometry_en_m"])
    part, total = data["part"], data["parts"]
    if (data["service"] != WFS or data["units"] != "EPSG:2180 E,N m to local XY mm"
            or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,119}", data["building_id"])
            or type(part) is not int or type(total) is not int or not 1 <= part <= total
            or not isinstance(geom, Polygon) or not geom.is_valid or geom.is_empty
            or geom.has_z or getattr(geom, "has_m", False) or len(geom.interiors) > 128
            or not box(0, 0, 1000000, 1000000).covers(geom)):
        raise ValueError("Invalid snapshot")
    date = datetime.fromisoformat(data["retrieved_utc"])
    if date.tzinfo is None:
        raise ValueError("Missing timezone")
    return Building(data["building_id"], geom, date.isoformat(), part, total)


def calculate(building, surface, level, tolerance, rectangles, settings):
    poly, matrix = building.local()
    zones = [Polygon(ring) for ring in poly.interiors]
    if len(rectangles) + len(zones) > 128:
        raise ValueError("Too many zones")
    for x, y, right, top in rectangles:
        if not (0 <= x < right and 0 <= y < top):
            raise ValueError("Invalid bounds")
        zones.append(box(x, y, right, top))
    site = Site(Polygon(poly.exterior), tuple(zones))
    blocked, stats = surface.screen(building, level, tolerance)
    baseline = {p.orientation: len(p.origins) for p in compare(site, **settings)}
    plans = compare(site, **settings, blocked=blocked)
    variants = []
    for plan in plans:
        original = baseline[plan.orientation]
        variants.append(dict(**plan.summary(), footprint_only=original,
                             removed=original-len(plan.origins)))
    info = dict(building=building.summary(), affine_abcdef=matrix, settings=settings,
                manual_xyxy_mm=rectangles, surface=stats, variants=variants,
                auto_level=level is None, scope=LIMITS)
    return plans, blocked, info


def report(plan, blocked, info):
    s, b = info["surface"], info["building"]
    width, height = plan.site.roof.bounds[2:]
    def polygon(p):
        coords = " ".join(f"{x:.1f},{y:.1f}" for x,y in list(p.exterior.coords)[:-1])
        return f'<polygon points="{coords}"/>'

    labels = {"portrait":"Pionowo", "landscape":"Poziomo"}
    rows = "".join(f'<tr><th>{labels[v["orientation"]]}</th><td>{v["footprint_only"]}</td>'
                   f'<td>{v["modules"]}</td><td>{v["dc_kwp"]:.3f}</td></tr>'
                   for v in info["variants"])
    panels = "".join(f'<rect x="{x:.1f}" y="{y:.1f}" width="{plan.width}" height="{plan.height}"/>'
                     for x,y in plan.origins)
    edge, zone, gx, gy = plan.clearances
    return f"""<!doctype html><html lang="pl"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>PV · analiza poziomu dachu</title>
<style>
body{{font:16px/1.5 system-ui;color:#172d40;max-width:980px;margin:auto;padding:3vw}}
header{{color:#006e69;font-weight:700;letter-spacing:.12em;border-bottom:2px solid;padding-bottom:1em}}
h1{{font-size:clamp(23px,4vw,36px);line-height:1.2;margin-bottom:0}}
section{{display:grid;grid-template-columns:55% 1fr;gap:3%;align-items:center}}
svg{{width:100%;max-height:58vh;background:#f4f7f9;border-radius:12px}}
table{{width:100%;font-size:clamp(12px,1.4vw,15px);border-collapse:collapse;text-align:right}}
td,th{{border-bottom:1px solid #d0dbe0;padding:9px 3px}}th:first-child{{text-align:left}}
strong{{color:#006e69}}aside{{padding:14px;background:#fff2de;border-left:4px solid #c47213}}
small{{display:block;margin:1em 0;overflow-wrap:anywhere}}
@media(max-width:780px){{section{{display:block}}}} @media print{{body{{font-size:12px}}}}
</style><header>PV / KONCEPCJA WSTĘPNA</header>
<h1>{len(plan.origins)} modułów · {plan.summary()['dc_kwp']:.3f} kWp DC</h1>
<p>{escape(b['building_id'])} · część {b['part']}/{b['parts']} · rzut {b['footprint_m2']} m²
 · układ {labels[plan.orientation].lower()} · {plan.watt} Wp</p>
<section><div><svg role="img" aria-label="Rzut modułów i wyłączeń w lokalnym układzie CAD"
 viewBox="{-width*.03} {-height*.03} {width*1.06} {height*1.06}">
<g transform="translate(0 {height}) scale(1 -1)">
<g fill="#dde7ec" stroke="#43566b" stroke-width="{width/650}">{polygon(plan.site.roof)}</g>
<g fill="#efb566">{''.join(map(polygon,blocked))}</g>
<g fill="#924366">{''.join(map(polygon,plan.site.keepouts))}</g>
<g fill="#007973" stroke="white" stroke-width="32">{panels}</g></g></svg>
<small><strong>■ Moduły</strong>　<b style="color:#a6610f">■ Wyłączenia siatki</b>　
<b style="color:#924366">■ Dziedzińce i strefy ręczne</b></small></div>
<div><h2>Poziom {s['level_m']:g} ± {s['tolerance_m']:g} m</h2>
<p>Wysokość bezwzględna, wybór {'automatyczny' if info['auto_level'] else 'ręczny'}.
W paśmie leży {s['in_band_centres']} z {s['inside_centres']} środków komórek.</p>
<table><tr><th>Układ</th><th>Obrys</th><th>Po filtrze</th><th>kWp</th></tr>{rows}</table>
<p>Wyżej {s['higher_centres']} · niżej {s['lower_centres']} · brak danych {s['missing_centres']}.
Wyłączono też {s['fringe_cells']} komórek brzegowych.</p>
<p>Moduł {plan.width} × {plan.height} mm. Odsunięcie od krawędzi ≥ {edge} mm,
od stref &gt; {zone} mm. Odstępy X/Y {gx}/{gy} mm.</p></div></section>
<aside><b>Przed wyceną</b> potwierdź połacie, spadki, nośność, drogi pożarowe, dostęp i zacienienie.
Siatka 1 m może pomijać świetliki i małe przeszkody. Różnice wysokości mogą oznaczać także roślinność
lub inne poziomy budynku. Wynik dotyczy rzutu poziomego i nie potwierdza możliwości montażu.</aside>
<small>Geoportal.gov.pl / GUGiK EGiB · pobranie obrysu {escape(b['retrieved_utc'])}
 · siatka {escape(s['source'])} · SHA-256 {s['sha256']}. Data pomiaru wymaga potwierdzenia.</small></html>"""


def register(server, selected, selections, output, console, network, read, write, snapshot, grid):
    surfaces, concepts = {}, {}

    def remember(cache, key, item, limit):
        cache[key] = item
        if len(cache) > limit:
            del cache[next(iter(cache))]

    if snapshot:
        @server.tool(annotations=read, structured_output=False)
        def pv_map_snapshot() -> str:
            """Load the operator-selected local source.json from pv_export_map."""
            try:
                b = snapshot_building(snapshot)
                key = token_hex(8)
                remember(selections, key, b, 40)
                return json.dumps(dict(handle=key, **b.summary()))
            except Exception:
                raise ToolError("Invalid host-supplied building snapshot.") from None

    @server.tool(annotations=read if grid else network, structured_output=False)
    def pv_map_surface(handle: str) -> str:
        """Load a 1 m height grid. Unless pinned locally, sends the building bbox to GUGiK.
        Check absolute elevations and missing cells. Retains the last two buildings.
        """
        b = selected(handle)
        surfaces.pop(handle, None)
        try:
            raw = bounded(grid, MAX_BYTES) if grid else download(b)
            surface = parse_grid(raw, b, "local ASCII grid" if grid else COVERAGE)
            origin = dict(service=None if grid else WCS,
                          loaded_utc=datetime.now(timezone.utc).isoformat())
            remember(surfaces, handle, (surface, origin), 2)
            return json.dumps(dict(**surface.summary(), **origin))
        except Exception:
            raise ToolError("No matching 1 m grid. Check extent, CRS, data and WCS availability.") from None

    @server.tool(annotations=read, structured_output=False)
    def pv_map_layout(handle: str, short_mm: int, long_mm: int, module_wp: int,
                      edge_mm: int, exclusion_mm: int, gap_x_mm: int, gap_y_mm: int,
                      level_m: float | None = None, tolerance_m: float = 0.6,
                      manual_xyxy_mm: list[tuple[int,int,int,int]] | None = None) -> str:
        """Screen two horizontal layouts after pv_map_surface. Default level is modal.
        Manual exclusions are [left,bottom,right,top] in pv_export_map local XY mm.
        Inspect the footprint-only baseline and verify the chosen band on site.
        """
        b = selected(handle)
        if handle not in surfaces:
            raise ToolError("Run pv_map_surface on this handle first.")
        surface, origin = surfaces[handle]
        try:
            settings = dict(short_mm=short_mm, long_mm=long_mm, module_wp=module_wp,
                            edge_mm=edge_mm, exclusion_mm=exclusion_mm,
                            gap_x_mm=gap_x_mm, gap_y_mm=gap_y_mm)
            plans, blocked, info = calculate(b, surface, level_m, tolerance_m,
                                             manual_xyxy_mm or [], settings)
            info["surface"].update(origin)
            ids = {}
            for plan in plans:
                key = token_hex(12)
                remember(concepts, key, (plan, blocked, info), 4)
                ids[plan.orientation] = key
            return json.dumps(dict(plan_ids=ids, **info), allow_nan=False)
        except Exception:
            raise ToolError("Check band, site complexity, manual zones and module dimensions.") from None

    if output is not None:
        @server.tool(annotations=write, structured_output=False)
        def pv_export_concept(plan_id: str, dwg: bool = False) -> str:
            """Write one of the last four plans with surface exclusions, report and inputs."""
            if plan_id not in concepts or (dwg and not console):
                raise ToolError("Select a recent plan and configure a console for DWG.")
            plan, blocked, info = concepts[plan_id]
            try:
                folder = export(plan, output, blocked=blocked)
                base = Path(output).resolve() / folder
                if dwg:
                    convert(plan, base, console, dsm_count=len(blocked))
                (base/"concept.json").write_text(json.dumps(dict(**info, selected=plan.orientation),
                                                           indent=2), encoding="utf-8")
                (base/"report.html").write_text(report(plan, blocked, info), encoding="utf-8")
                return json.dumps(dict(folder=folder, dwg_layer_counts_verified=dwg, **plan.summary()))
            except Exception:
                raise ToolError("Unverified concept. Discard partial files.") from None
