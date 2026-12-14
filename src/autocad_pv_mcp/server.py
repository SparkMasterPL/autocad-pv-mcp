"""One operator-selected site per stdio process."""
import argparse
import asyncio
import json
import sys
from importlib.metadata import version
from pathlib import Path
from secrets import token_hex

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations

from .drawing import demo, export, read_site
from .native import convert, native_export
from .dc import Limits, Position, design
from .report import export_set
from .engineering import CATALOG, CableStudy, Prices, Scenario, engineer
from .peers import snapshots
from .bundle import deliver
from .layout import compare
from .audit import Existing, audit
from .traces import Label
from .plant import FieldPlan, Grid, study as plant_study
from .plant_report import export_plant, inventory, protections

READ = ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False)
WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False,
                        idempotent_hint=False, open_world_hint=False)


def create_server(site, output=None, console=None, reference=None):
    server = MCPServer(name="autocad-pv-mcp", version=version("autocad-pv-mcp"),
                       instructions="Preliminary 2D study only. Use operator-supplied dimensions "
                       "and clearances in mm. Confirm before creating files or drawings.")
    plans = {}
    studies = {}
    packages = {}
    projects = {}
    reference = reference or {}

    def study(key):
        if key not in studies:
            raise ToolError("Unknown or expired design. Run pv_design_dc again.")
        return studies[key]

    def lookup(plan_id):
        if plan_id not in plans:
            raise ToolError("Unknown or expired plan. Compare again.")
        return plans[plan_id]

    @server.tool(annotations=READ, structured_output=False)
    def pv_site() -> str:
        """Get the current roof area, XY extents in mm and number of keep-outs."""
        return json.dumps(dict(bounds_mm=site.roof.bounds, area_m2=site.roof.area / 1e6,
                               exclusions=len(site.keepouts)))

    @server.tool(annotations=READ, structured_output=False)
    def pv_compare(short_mm: int, long_mm: int, module_wp: int, edge_mm: int,
                   exclusion_mm: int, gap_x_mm: int, gap_y_mm: int) -> str:
        """Compare axis-aligned portrait and landscape. Use integer dimensions, gaps
        and roof / keep-out clearances in mm and nameplate watts per module.
        Results are ordered by module count. The last 16 plan IDs remain available.
        """
        try:
            variants = compare(site, short_mm, long_mm, module_wp, edge_mm,
                               exclusion_mm, gap_x_mm, gap_y_mm)
        except ValueError as exc:
            raise ToolError(str(exc)) from None
        result = []
        for plan in variants:
            key = token_hex(8)
            plans[key] = plan
            if len(plans) > 16:
                del plans[next(iter(plans))]
            result.append(dict(plan_id=key, **plan.summary()))
        return json.dumps(result)

    @server.tool(annotations=READ, structured_output=False)
    def pv_modules(plan_id: str, offset: int = 0, limit: int = 25) -> str:
        """Page through module IDs and lower-left XY coordinates in mm, up to 100 per call."""
        plan = lookup(plan_id)
        if not (0 <= offset <= len(plan.origins) and 1 <= limit <= 100):
            raise ToolError("Invalid page")
        return json.dumps(dict(**plan.summary(), offset=offset,
                               modules_xy=[(f"M{i:04d}", x, y) for i, (x, y) in
                                           enumerate(plan.origins[offset:offset+limit], offset+1)]))

    @server.tool(annotations=READ, structured_output=False)
    def pv_design_dc(plan_id: str, limits: Limits, candidates: list[Position]) -> str:
        """Assign equal strings, one per MPPT. Require engineered extreme limits in
        integer mV/mA, Wp and mm. Use only designer-approved candidate centres.
        One module type and orientation. Retains the last eight designs separately.
        """
        try:
            dc = design(lookup(plan_id), limits, candidates)
        except ValueError as exc:
            raise ToolError(str(exc)) from None
        key = token_hex(8)
        studies[key] = dc
        if len(studies) > 8:
            del studies[next(iter(studies))]
        return json.dumps(dict(design_id=key, **dc.summary()))

    @server.tool(annotations=READ, structured_output=False)
    def pv_strings(design_id: str, offset: int = 0, limit: int = 4) -> str:
        """Read ordered module IDs, MPPT assignments, voltage bounds and XY lengths for up to 8 strings."""
        dc = study(design_id)
        if not 0 <= offset <= len(dc.circuits) or not 1 <= limit <= 8:
            raise ToolError("Invalid circuit page")
        return json.dumps([dict(**c.info(dc.limits, dc.plan.watt), module_order=c.ids)
                           for c in dc.circuits[offset:offset+limit]])

    @server.tool(annotations=READ, structured_output=False)
    def pv_catalog() -> str:
        """List sourced module, inverter and cable specifications plus configured companion readers."""
        return json.dumps(dict(**CATALOG, pvsol_connected="wiring" in reference,
                               pvmanager_connected="verification" in reference))

    @server.tool(annotations=READ, structured_output=False)
    def pv_engineer(plan_id: str, case: Scenario, candidates: list[Position],
                    settings: CableStudy, prices: Prices | None = None) -> str:
        """Prepare a DC review set. Use supplied engineering extrema, corrected Iz and lengths.
        Prices in grosz are optional. Enforce all configured peer checks. Retain four sets.
        """
        try:
            pkg = engineer(lookup(plan_id), case, candidates, settings, prices, reference)
        except ValueError as exc:
            raise ToolError(str(exc)) from None
        key = token_hex(8)
        packages[key] = pkg
        if len(packages) > 4:
            del packages[next(iter(packages))]
        return json.dumps(dict(package_id=key, **pkg.summary()))

    @server.tool(annotations=READ, structured_output=False)
    def pv_takeoff(package_id: str) -> str:
        """Return material and cost lines in grosz and cable calculations, with peer check scope."""
        if package_id not in packages:
            raise ToolError("Unknown or expired package")
        pkg = packages[package_id]
        return json.dumps(dict(summary=pkg.summary(), items=pkg.lines, circuits=pkg.cables))

    @server.tool(annotations=READ, structured_output=False)
    def pv_review_existing(data: Existing) -> str:
        """Compare existing array counts with operator Wp, optional CAD count and strings.
        When configured use all PV*SOL fields in file order. No synthesis or approval.
        """
        try:
            return json.dumps(audit(data, reference))
        except (ValueError, KeyError, TypeError):
            raise ToolError("Check existing fields and saved wiring identity") from None

    @server.tool(annotations=READ, structured_output=False)
    def pv_plant(field: FieldPlan, case: Scenario, candidates: list[Position],
                 settings: CableStudy, grid: Grid) -> str:
        """Review fixed tilted ground tables or carports in the selected XY boundary.
        Enter site-specific AC protection and connection limits. Inspect all returned flags.
        This concept cannot approve equipment, placement, protection or grid connection.
        """
        try:
            project = plant_study(site, field, case, candidates, settings, grid, reference=reference)
        except ValueError as exc:
            raise ToolError(str(exc)) from None
        key = token_hex(8)
        projects[key] = project
        if len(projects) > 4:
            del projects[next(iter(projects))]
        return json.dumps(dict(project_id=key, **project.summary()))

    @server.tool(annotations=READ, structured_output=False)
    def pv_plant_details(project_id: str) -> str:
        """Read table and bay coordinates, AC checks, equipment and protection register."""
        if project_id not in projects:
            raise ToolError("Unknown or expired project")
        p = projects[project_id]
        return json.dumps(dict(tables=p.blocks, equipment=inventory(p),
                               protections=protections(p), **p.review))

    if output is not None:
        @server.tool(annotations=WRITE, structured_output=False)
        def pv_export_plant(project_id: str, dwg: bool = False) -> str:
            """Export a new plant review directory. Optional DWG checks all three drawings."""
            if project_id not in projects or (dwg and console is None):
                raise ToolError("Check project ID and native export configuration")
            try:
                folder = export_plant(projects[project_id], output, console if dwg else None)
                files = sorted(p.name for p in (Path(output)/folder).iterdir() if p.is_file())
            except Exception:
                raise ToolError("Incomplete plant export. Discard partial files.") from None
            return json.dumps(dict(folder=folder, files=files, dwg_counts_verified=dwg))

        @server.tool(annotations=WRITE, structured_output=False)
        def pv_export_package(package_id: str, dwg: bool = False) -> str:
            """Create a new private review set with prices if supplied, DC drawing, single line,
            BOM, schedules and report. Optional DWG checks both drawings.
            """
            if package_id not in packages or (dwg and console is None):
                raise ToolError("Check package ID and native export configuration")
            try:
                folder = deliver(packages[package_id], output, console if dwg else None)
                files = sorted(p.name for p in (Path(output)/folder).iterdir() if p.is_file())
            except Exception:
                raise ToolError("Incomplete package. Do not rely on partial files.") from None
            return json.dumps(dict(folder=folder, files=files, dwg_counts_verified=dwg))

        @server.tool(annotations=WRITE, structured_output=False)
        def pv_export_dc(design_id: str, dwg: bool = False) -> str:
            """Export DC overlay, schedules, SVG and Polish printable report. Optional
            native DWG requires operator configuration. Draft for qualified review.
            """
            dc = study(design_id)
            if dwg and console is None:
                raise ToolError("No AutoCAD Core Console configured")
            try:
                folder = export_set(dc, output)
                base = Path(output).resolve() / folder
                if dwg:
                    convert(dc.plan, base, console, dc)
                files = sorted(p.name for p in base.iterdir() if p.is_file())
            except Exception:
                raise ToolError("DC export failed. Treat partial files as unverified.") from None
            return json.dumps(dict(folder=folder, files=files, dwg_counts_verified=dwg))

        @server.tool(annotations=WRITE, structured_output=False)
        def pv_export(plan_id: str) -> str:
            """Create layout.dxf and modules.csv in a fresh subfolder of the configured output."""
            plan = lookup(plan_id)
            try:
                folder = export(plan, output)
            except Exception:
                raise ToolError("Export failed. Check output for partial files.") from None
            return json.dumps(dict(folder=folder, **plan.summary()))

    if console is not None:
        @server.tool(annotations=WRITE, structured_output=False)
        def pv_export_dwg(plan_id: str) -> str:
            """Create DWG 2018, DXF and CSV in a new folder. Reopen DWG in AutoCAD
            Core Console to verify units and closed polyline counts on all three layers.
            """
            plan = lookup(plan_id)
            try:
                folder = native_export(plan, output, console)
            except Exception:
                raise ToolError("DWG export or verification failed. Treat partial files as unverified.") from None
            return json.dumps(dict(folder=folder, verified_counts=True, **plan.summary()))

    return server


def create_rebuild_server(sheets, output=None, console=None):
    from .rebuild import export_sheet
    from .traces import trace_strings

    server = MCPServer(name="autocad-pv-mcp", version=version("autocad-pv-mcp"),
                       instructions="Separate source planes. Review overlap counts before export.")
    by_name = {s.name: s for s in sheets}
    if not sheets or len(by_name) != len(sheets):
        raise ValueError("Check sheet names")
    info = [s.summary() for s in sheets]

    def get(name):
        if name not in by_name:
            raise ToolError("Unknown drawing")
        return by_name[name]

    @server.tool(annotations=READ, structured_output=False)
    def pv_rebuild_summary() -> str:
        """List source sheets, nameplate watts and overlaps in each 2D reference frame."""
        return json.dumps(info)

    @server.tool(annotations=READ, structured_output=False)
    def pv_rebuild_page(sheet: str, offset: int = 0, limit: int = 25) -> str:
        """Inspect individual outlines, identifiers and coordinates in mm."""
        if offset < 0 or not 1 <= limit <= 100:
            raise ToolError("Check page range")
        items = get(sheet).features[offset:offset+limit]
        return json.dumps([f.model_dump() for f in items])

    @server.tool(annotations=READ, structured_output=False)
    def pv_trace_strings(sheet: str, labels: list[Label], endpoint_mm: float, anchor_mm: float) -> str:
        """Resolve unbranched series paths from TRACE endpoints, inverter prefix and labels.
        Returned identifiers run from the label end. Polarity is not inferred.
        """
        try:
            return json.dumps(trace_strings(get(sheet), labels, endpoint_mm, anchor_mm))
        except ValueError:
            raise ToolError("Unresolved topology. Check geometry, schedule and tolerances.") from None

    if output is not None:
        @server.tool(annotations=WRITE, structured_output=False)
        def pv_export_rebuild(sheet: str, dwg: bool = False) -> str:
            """Recreate one source frame and verify the exported polyline vertices by ID."""
            selected = get(sheet)
            if dwg and console is None:
                raise ToolError("No console configured")
            try:
                return json.dumps(export_sheet(selected, output, console if dwg else None))
            except Exception:
                raise ToolError("Unverified export. Discard partial files.") from None
    return server


def main(supply_bundle=None):
    parser = argparse.ArgumentParser(description="Preliminary PV layouts for one trusted DXF.")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--site", type=Path)
    source.add_argument("--demo", action="store_true")
    source.add_argument("--underlay", type=Path)
    source.add_argument("--maps", action="store_true")
    parser.add_argument("--designer-csv",type=Path)
    parser.add_argument("--map-snapshot", type=Path)
    parser.add_argument("--surface-grid", type=Path)
    parser.add_argument("--google-solar", action="store_true")
    source.add_argument("--rebuild-json", type=Path, action="append")
    source.add_argument("--string-plans", type=Path)
    source.add_argument("--rows", type=Path)
    parser.add_argument("--module-wp", type=int)
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--core-console", type=Path)
    parser.add_argument("--pvsol-project", type=Path)
    parser.add_argument("--pvmanager-export", type=Path)
    parser.add_argument("--sav-sha256")
    parser.add_argument("--pvmanager-backup",type=Path)
    parser.add_argument("--backup-sha256")
    parser.add_argument("--pvsol-return",type=Path)
    parser.add_argument("--return-sha256")
    parser.add_argument("--supply",type=Path,help="Local, private purchasing profile for an underlay")
    args = parser.parse_args()
    if args.supply or supply_bundle is not None:
        if not args.underlay or (args.supply and supply_bundle is not None):
            parser.error("Use a single supply profile with an underlay")
        if args.supply:
            from .quotation import load_supply
            try:
                supply_bundle=load_supply(args.supply)
            except Exception:
                parser.exit(2, "Check operator-approved catalog, input format and source hashes.\n")
    if args.pvmanager_backup is not None or args.backup_sha256 is not None:
        import re
        if not (args.underlay and args.pvmanager_backup and
                re.fullmatch("[0-9a-f]{64}",args.backup_sha256 or "")):
            parser.error("Use --underlay, --pvmanager-backup and --backup-sha256 together.")
    if args.pvsol_return is not None or args.return_sha256 is not None:
        import re
        if not (args.underlay and args.pvsol_return and
                re.fullmatch("[0-9a-f]{64}",args.return_sha256 or "")):
            parser.error("Use --underlay, --pvsol-return and --return-sha256 together.")
    if args.designer_csv and not args.underlay:
        parser.error("--designer-csv requires --underlay")
    if args.core_console:
        exe = args.core_console
        if (sys.platform != "win32" or not args.output_dir or not exe.is_absolute()
                or exe.name.lower() != "accoreconsole.exe" or not exe.is_file()):
            parser.error("Configure a trusted absolute AutoCAD Core Console path and output on Windows.")
    if args.maps:
        from .maps import map_server
        if (args.pvsol_project or args.pvmanager_export or args.sav_sha256
                or args.module_wp is not None or (args.output_dir and not args.output_dir.is_dir())):
            parser.error("Use --maps with optional output directory, console and --google-solar.")
        map_server(args.output_dir, args.core_console, args.google_solar,
                   args.map_snapshot, args.surface_grid).run("stdio")
        return
    if args.google_solar or args.map_snapshot or args.surface_grid:
        parser.error("--google-solar, --map-snapshot and --surface-grid require --maps")
    if args.underlay:
        from .underlay import load
        from .concept_server import create
        from .concept_export import read_reference
        if args.module_wp is not None or (args.output_dir and not args.output_dir.is_dir()):
            parser.error("Check output directory. Set module power inside the request.")
        try:
            from .peers import observed_backup
            backup=asyncio.run(observed_backup(args.pvmanager_backup,args.backup_sha256)) if args.pvmanager_backup else None
            peers = asyncio.run(snapshots(args.pvsol_project,args.pvmanager_export,args.sav_sha256))
            reference = read_reference(args.designer_csv) if args.designer_csv else None
            server = create(load(args.underlay, args.core_console), args.output_dir, args.core_console,
                            reference,peers,args.underlay if args.underlay.suffix.lower()==".pvprj" else None,
                            args.pvsol_return,args.return_sha256,backup,supply_bundle)
        except Exception:
            parser.exit(2, "Check trusted underlay, units, available geometry and references.\n")
        server.run("stdio")
        return
    if args.rebuild_json or args.string_plans or args.rows:
        from .rows import Rows
        from .rebuild import read_sheet
        from .string_plans import read_plans
        try:
            if (args.pvsol_project or args.pvmanager_export or args.sav_sha256
                    or (not args.string_plans and args.module_wp is not None)
                    or (args.rebuild_json and (len(args.rebuild_json) > 64 or
                        sum(path.stat().st_size for path in args.rebuild_json) > 64_000_000))
                    or (args.output_dir and not args.output_dir.is_dir())):
                raise ValueError
            if args.rows:
                if args.rows.stat().st_size > 8192:
                    raise ValueError
                sheets = [Rows.model_validate_json(args.rows.read_bytes()).layout()]
            elif args.rebuild_json:
                sheets = [read_sheet(path) for path in args.rebuild_json]
            else:
                sheets = read_plans(args.string_plans, args.module_wp)
            server = create_rebuild_server(sheets, args.output_dir, args.core_console)
        except Exception:
            parser.exit(2, "Check trusted rebuild inputs, scope, units and sheet names.\n")
        server.run("stdio")
        return
    if args.module_wp is not None:
        parser.error("--module-wp requires --string-plans")
    try:
        site = demo() if args.demo else read_site(args.site)
        if args.output_dir and not args.output_dir.is_dir():
            raise ValueError
    except Exception:
        parser.exit(2, "Check trusted DXF boundaries, units and existing output directory.\n")
    try:
        reference = asyncio.run(snapshots(args.pvsol_project, args.pvmanager_export, args.sav_sha256))
    except Exception:
        parser.exit(2, "Check companion wheel versions, local inputs, SAV marker and digest.\n")
    create_server(site, args.output_dir, args.core_console, reference).run("stdio")


if __name__ == "__main__":
    main()
