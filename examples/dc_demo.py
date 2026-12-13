"""Fictitious limits for automated tests only. Do not select real equipment from these."""
from autocad_pv_mcp.dc import Limits, Position, design
from autocad_pv_mcp.drawing import demo
from autocad_pv_mcp.layout import compare

LIMITS = Limits(voc_cold_mv=49000, vmp_min_mv=31500, vmp_max_mv=40800,
                imp_max_ma=13600, isc_design_ma=15200, dc_ceiling_mv=1000000,
                mppt_min_mv=395000, mppt_max_mv=850000, input_max_ma=16000,
                input_isc_max_ma=20000, dc_capacity_wp=20000, trackers=2,
                envelope_width_mm=1200, envelope_height_mm=800, route_clearance_mm=120)
POSITIONS = [Position(x_mm=x, y_mm=550) for x in (2000, 10000, 18500)]


def study():
    plan = compare(demo(), 1134, 1762, 450, 600, 300, 20, 40)[0]
    return design(plan, LIMITS, POSITIONS)


if __name__ == "__main__":
    import json
    print(json.dumps(study().summary(), indent=2))
