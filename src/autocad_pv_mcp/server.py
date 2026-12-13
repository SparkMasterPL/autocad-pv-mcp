"""One operator-selected site per stdio process."""
import argparse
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
from .layout import compare

READ = ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False)
WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False,
                        idempotent_hint=False, open_world_hint=False)


def create_server(site, output=None, console=None):
    server = MCPServer(name="autocad-pv-mcp", version=version("autocad-pv-mcp"),
                       instructions="Preliminary 2D study only. Use operator-supplied dimensions "
                       "and clearances in mm. Confirm before creating files or drawings.")
    plans = {}
    studies = {}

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

    if output is not None:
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


def main():
    parser = argparse.ArgumentParser(description="Preliminary PV layouts for one trusted DXF.")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--site", type=Path)
    source.add_argument("--demo", action="store_true")
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--core-console", type=Path)
    args = parser.parse_args()
    if args.core_console:
        exe = args.core_console
        if (sys.platform != "win32" or not args.output_dir or not exe.is_absolute()
                or exe.name.lower() != "accoreconsole.exe" or not exe.is_file()):
            parser.error("Configure a trusted absolute AutoCAD Core Console path and output on Windows.")
    try:
        site = demo() if args.demo else read_site(args.site)
        if args.output_dir and not args.output_dir.is_dir():
            raise ValueError
    except Exception:
        parser.exit(2, "Check trusted DXF boundaries, units and existing output directory.\n")
    create_server(site, args.output_dir, args.core_console).run("stdio")


if __name__ == "__main__":
    main()
