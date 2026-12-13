"""Fictitious equipment settings, no quote, no actual site."""
from autocad_pv_mcp.plant import FieldPlan, Grid
from autocad_pv_mcp.dc import Position
from examples.engineering_demo import CASE, CABLE


def inputs(kind="carport"):
    if kind == "ground":
        tables = [dict(origin=dict(x_mm=2100, y_mm=y), columns=10, rows=1) for y in (900, 9300)]
    else:
        tables = [dict(origin=dict(x_mm=6000, y_mm=1150), columns=5, rows=4,
                       bays=dict(count=2, width_mm=2600, depth_mm=5000,
                                 required_height_mm=2400, available_height_mm=2600))]
    field = FieldPlan(kind=kind, tables=tables, tilt_deg=25 if kind == "ground" else 8,
                      orientation="portrait", gap_x_mm=20, gap_slope_mm=40, edge_mm=700,
                      exclusion_mm=200, between_mm=3000)
    branch = dict(design_ma=28000, breaker_ma=32000, ampacity_ma=38000,
                  breaking_a=10000, fault_a=6000)
    grid = Grid(inverter_phases=["L1"], base_min_w=(500, 500, 500), base_max_w=(3000, 3000, 3000),
                import_limit_w=30000, export_limit_w=12000, voltage_ln_v=230,
                import_phase_limit_w=12000, export_phase_limit_w=8000, pv_branch=branch,
                battery=dict(phase="3P", usable_wh=20000, charge_w=5000, discharge_w=5000),
                battery_branch=dict(branch, design_ma=8500, breaker_ma=10000),
                ev=dict(points=2, phase="3P", each_w=11000, controller_limit_w=12000),
                ev_point_branch=dict(branch, design_ma=16500, breaker_ma=20000))
    return dict(field=field, grid=grid, case=CASE, settings=CABLE,
                candidates=[Position(x_mm=9000 if kind == "ground" else 14000, y_mm=4500)])


def arguments(kind="carport"):
    return {k: v.model_dump() if k != "candidates" else [p.model_dump() for p in v]
            for k, v in inputs(kind).items()}
