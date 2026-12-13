"""Fixed siting and two conservative AC boundary scenarios. All powers are active."""
from dataclasses import dataclass
from math import ceil, cos, radians, sin
from typing import Annotated, Literal

from pydantic import Field
from shapely import box

from .dc import Position, Positive
from .engineering import Input, Package, MODULES, INVERTERS, Nonnegative, engineer, up
from .layout import Layout

Phase = Literal["L1", "L2", "L3", "3P"]
Quantity = Annotated[int, Field(strict=True, ge=1, le=128)]


class Bays(Input):
    count: Quantity
    width_mm: Positive
    depth_mm: Positive
    required_height_mm: Positive
    available_height_mm: Positive


class Table(Input):
    origin: Position
    columns: Quantity
    rows: Quantity
    bays: Bays | None = None


class FieldPlan(Input):
    kind: Literal["ground", "carport"]
    tables: list[Table] = Field(min_length=1, max_length=32)
    tilt_deg: Annotated[int, Field(strict=True, ge=0, le=60)]
    orientation: Literal["portrait", "landscape"]
    gap_x_mm: Nonnegative
    gap_slope_mm: Nonnegative
    edge_mm: Nonnegative
    exclusion_mm: Nonnegative
    between_mm: Nonnegative


class Battery(Input):
    phase: Phase
    usable_wh: Positive
    charge_w: Positive
    discharge_w: Positive


class Chargers(Input):
    points: Quantity
    phase: Phase
    each_w: Positive
    controller_limit_w: Positive


class Branch(Input):
    # Operator-entered design values, including site-specific corrections.
    design_ma: Positive
    breaker_ma: Positive
    ampacity_ma: Positive
    breaking_a: Positive
    fault_a: Positive


class Grid(Input):
    inverter_phases: list[Literal["L1", "L2", "L3"]] = Field(min_length=1, max_length=8)
    base_min_w: tuple[Nonnegative, Nonnegative, Nonnegative]
    base_max_w: tuple[Nonnegative, Nonnegative, Nonnegative]
    import_limit_w: Positive
    export_limit_w: Nonnegative
    import_phase_limit_w: Positive
    export_phase_limit_w: Nonnegative
    voltage_ln_v: Annotated[int, Field(strict=True, ge=100, le=300)]
    pv_branch: Branch
    battery: Battery | None = None
    battery_branch: Branch | None = None
    ev: Chargers | None = None
    ev_point_branch: Branch | None = None


@dataclass(frozen=True)
class Project:
    package: Package
    field: FieldPlan
    grid: Grid
    blocks: list
    review: dict

    def summary(self):
        return dict(**self.package.summary(), kind=self.field.kind, tables=len(self.blocks),
                    bays=sum(len(b["bays"]) for b in self.blocks),
                    **self.review["balance"], flags=self.review["flags"],
                    review_status="CONCEPT_ONLY", price_scope="UNPRICED")


def place(site, field, module):
    if module not in MODULES:
        raise ValueError("Unknown module")
    m = MODULES[module]
    a, b = m["width_mm"], m["length_mm"]
    if field.orientation == "landscape":
        a, b = b, a
    slope = radians(field.tilt_deg)
    h = ceil(b*cos(slope))
    pitch = h + ceil(field.gap_slope_mm*cos(slope))
    if sum(t.rows*t.columns for t in field.tables) > 256:
        raise ValueError("Plant limit is 256 modules")
    origins, blocks, frames = [], [], []
    for i, t in enumerate(field.tables, 1):
        x, y = t.origin.xy
        width = t.columns*a+(t.columns-1)*field.gap_x_mm
        depth = h+(t.rows-1)*pitch
        frame = box(x, y, x+width, y+depth)
        if (max(abs(v) for v in frame.bounds) > 1e8 or not site.roof.covers(frame)
                or site.roof.boundary.distance(frame) < field.edge_mm
                or any(k.distance(frame) <= field.exclusion_mm for k in site.keepouts)
                or any(k.intersects(frame) or k.distance(frame) < field.between_mm for k in frames)):
            raise ValueError(f"T{i:02d} violates the site, exclusion or inter-table clearance")
        frames.append(frame)
        spaces = []
        p = t.bays
        if bool(p) != (field.kind == "carport"):
            raise ValueError("Bays required on carports only")
        if p:
            if (p.count*p.width_mm > width or p.depth_mm > depth
                    or p.available_height_mm < p.required_height_mm or p.count > t.columns*t.rows):
                raise ValueError("Parking width, depth, count or free height conflict")
            left = x+(width-p.count*p.width_mm)/2
            bottom = y+(depth-p.depth_mm)/2
            spaces = [(left+j*p.width_mm, bottom, left+(j+1)*p.width_mm, bottom+p.depth_mm)
                      for j in range(p.count)]
        first = len(origins)+1
        origins.extend((x+col*(a+field.gap_x_mm), y+row*pitch)
                       for row in range(t.rows) for col in range(t.columns))
        blocks.append(dict(table=f"T{i:02d}", extent_mm=frame.bounds, bays=spaces,
                           rise_mm=ceil((b*t.rows+field.gap_slope_mm*(t.rows-1))*sin(slope)),
                           first=f"M{first:04d}", last=f"M{len(origins):04d}"))
    layout = Layout(site, field.orientation, m["wp"], a, h, tuple(origins),
                    (field.edge_mm, field.exclusion_mm, field.gap_x_mm, pitch-h),
                    physical_mm=(a, b))
    return layout, blocks


def electrical(grid, count, ac_w):
    if count != len(grid.inverter_phases):
        raise ValueError("Assign exactly one phase to each selected L1 inverter")
    if any(lo > hi for lo, hi in zip(grid.base_min_w, grid.base_max_w)):
        raise ValueError("Base demand range reversed")
    if (bool(grid.battery) != bool(grid.battery_branch)
            or bool(grid.ev) != bool(grid.ev_point_branch)):
        raise ValueError("Pair each optional device with its branch data")
    # Thirds of a watt keep balanced loads exact through summation.
    loads = [3*w for w in grid.base_max_w]
    generation = [-3*w for w in grid.base_min_w]
    rows, flags = [], []

    def branch(name, phase, power, spec, qty=1):
        min_ma = up(power*1000, grid.voltage_ln_v*(3 if phase == "3P" else 1))
        issues = []
        if min_ma > spec.design_ma:
            issues.append("IB_BELOW_ACTIVE_POWER_FLOOR")
        if not spec.design_ma <= spec.breaker_ma <= spec.ampacity_ma:
            issues.append("IB_IN_IZ")
        if spec.breaking_a < spec.fault_a:
            issues.append("BREAKING_CAPACITY")
        rows.append(dict(id=name, phase=phase, units=qty, unit_w=power,
                         minimum_ma=min_ma, **spec.model_dump(), checks=" ".join(issues) or "REVIEW"))
        flags.extend(name+"."+issue for issue in issues)

    def add(target, phase, power):
        for i in range(3):
            target[i] += power if phase == "3P" else 3*power if phase == f"L{i+1}" else 0

    for idx, phase in enumerate(grid.inverter_phases, 1):
        branch(f"INV{idx}", phase, ac_w, grid.pv_branch)
        add(generation, phase, ac_w)
    b, ev = grid.battery, grid.ev
    if b:
        branch("PCS", b.phase, max(b.charge_w, b.discharge_w), grid.battery_branch)
        add(loads, b.phase, b.charge_w)
        add(generation, b.phase, b.discharge_w)
    unmanaged = loads.copy()
    if ev:
        if ev.controller_limit_w > ev.points*ev.each_w:
            raise ValueError("EV limit exceeds installed power")
        branch("EV", ev.phase, ev.each_w, grid.ev_point_branch, ev.points)
        add(loads, ev.phase, ev.controller_limit_w)
        add(unmanaged, ev.phase, ev.points*ev.each_w)
    result = {}
    for key, values, cap, per_phase in (
            ("import", loads, grid.import_limit_w, grid.import_phase_limit_w),
            ("unmanaged", unmanaged, grid.import_limit_w, grid.import_phase_limit_w),
            ("export", generation, grid.export_limit_w, grid.export_phase_limit_w)):
        if key == "unmanaged" and not ev:
            continue
        result[key+"_w"] = up(max(0, sum(values)), 3)
        result[key+"_phases_w"] = [up(max(0, v), 3) for v in values]
        if sum(values) > cap*3:
            flags.append(key.upper()+"_TOTAL")
        flags.extend(f"{key.upper()}_L{i+1}" for i, v in enumerate(values) if v > per_phase*3)
    result.update(bess_wh=b.usable_wh if b else 0,
                  ideal_minutes=b.usable_wh*60//b.discharge_w if b else 0,
                  ev_points=ev.points if ev else 0)
    return dict(balance=result, branches=rows, flags=flags)


def study(site, field, case, candidates, settings, grid, reference=None):
    plan, blocks = place(site, field, case.module)
    limits = case.limits(plan)
    if not 1 <= len(candidates) <= 8:
        raise ValueError("Provide 1 to 8 approved inverter centres")
    for p in candidates:
        env = p.envelope(limits)
        if any(env.intersects(box(*b["extent_mm"])) for b in blocks):
            raise ValueError("Inverter conflicts with a complete table envelope")
    package = engineer(plan, case, candidates, settings, reference=reference)
    grid_check = electrical(grid, len(package.dc.positions), INVERTERS[case.inverter]["ac_w"])
    if field.kind == "carport" and grid.ev and grid.ev.points > sum(len(b["bays"]) for b in blocks):
        raise ValueError("More EV points than covered bays")
    return Project(package, field, grid, blocks, grid_check)
