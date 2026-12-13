"""Conservative series-string screening. All limits are supplied by the designer."""
from collections import Counter
from dataclasses import dataclass
from itertools import groupby
from functools import lru_cache
from math import ceil
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field
from shapely import Point, box

from .layout import Layout
from .routes import Router, length

Positive = Annotated[int, Field(strict=True, gt=0, le=10_000_000)]
Coordinate = Annotated[int, Field(strict=True, ge=-100_000_000, le=100_000_000)]


class Limits(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    voc_cold_mv: Positive
    vmp_min_mv: Positive
    vmp_max_mv: Positive
    imp_max_ma: Positive
    isc_design_ma: Positive
    dc_ceiling_mv: Positive
    mppt_min_mv: Positive
    mppt_max_mv: Positive
    input_max_ma: Positive
    input_isc_max_ma: Positive
    dc_capacity_wp: Positive
    trackers: Annotated[int, Field(strict=True, ge=1, le=32)]
    envelope_width_mm: Positive
    envelope_height_mm: Positive
    route_clearance_mm: Positive

    def bounds(self):
        if not (self.vmp_min_mv <= self.vmp_max_mv < self.voc_cold_mv
                and self.mppt_min_mv < self.mppt_max_mv <= self.dc_ceiling_mv
                and self.imp_max_ma <= self.isc_design_ma
                and self.input_max_ma <= self.input_isc_max_ma):
            raise ValueError("Inconsistent module or inverter limits")
        if self.imp_max_ma > self.input_max_ma or self.isc_design_ma > self.input_isc_max_ma:
            raise ValueError("Current limit exceeded")
        low = max(2, (self.mppt_min_mv + self.vmp_min_mv - 1) // self.vmp_min_mv)
        high = min(self.mppt_max_mv // self.vmp_max_mv,
                   (self.dc_ceiling_mv - 1) // self.voc_cold_mv)
        if high < low:
            raise ValueError("Empty series-length window")
        return low, high


class Position(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    x_mm: Coordinate
    y_mm: Coordinate

    @property
    def xy(self):
        return self.x_mm, self.y_mm

    def envelope(self, spec):
        w, h = spec.envelope_width_mm / 2, spec.envelope_height_mm / 2
        return box(self.x_mm-w, self.y_mm-h, self.x_mm+w, self.y_mm+h)


@dataclass(frozen=True)
class Circuit:
    label: str
    inverter: str
    tracker: int
    ids: tuple[str, ...]
    chain: tuple
    first: tuple
    last: tuple

    def info(self, limits, wp):
        n = len(self.ids)
        return dict(string=self.label, inverter=self.inverter, mppt=self.tracker,
                    modules=n, dc_wp=n*wp, voc_cold_v=n*limits.voc_cold_mv/1000,
                    vmp_min_v=n*limits.vmp_min_mv/1000, vmp_max_v=n*limits.vmp_max_mv/1000,
                    chain_m=round(length(self.chain)/1000, 3),
                    first_run_m=round(length(self.first)/1000, 3),
                    last_run_m=round(length(self.last)/1000, 3))


@dataclass(frozen=True)
class Design:
    plan: Layout
    limits: Limits
    positions: tuple[Position, ...]
    circuits: tuple[Circuit, ...]

    def summary(self):
        return dict(**self.plan.summary(), strings=len(self.circuits),
                    series_count=len(self.circuits[0].ids), window=self.limits.bounds(),
                    inverters=[dict(id=f"INV{i}", xy_mm=p.xy) for i, p in enumerate(self.positions, 1)],
                    two_end_runs_m=round(sum(length(c.first) + length(c.last)
                                             for c in self.circuits)/1000, 3),
                    chain_m=round(sum(length(c.chain) for c in self.circuits)/1000, 3),
                    status="PRELIMINARY_2D_REVIEW_REQUIRED")


def ordered(plan, axis, reverse):
    rows = sorted(plan.rows(), key=lambda row: (row[axis], row[3-axis]))
    for i, (_, group) in enumerate(groupby(rows, key=lambda row: row[axis])):
        for label, x, y, w, h, _ in list(group)[::(-1 if (i + reverse) % 2 else 1)]:
            yield label, (x + w/2, y + h/2)


def design(plan, limits, candidates):
    n = len(plan.origins)
    if not 1 <= n <= 256 or not 1 <= len(candidates) <= 8:
        raise ValueError("DC study requires 1-256 modules and 1-8 candidate centres")
    low, high = limits.bounds()
    options = []
    for size in range(low, min(high, n) + 1):
        slots = min(limits.trackers, limits.dc_capacity_wp // (size * plan.watt))
        if slots and n % size == 0 and n // size <= min(64, slots * len(candidates)):
            options.append((ceil(n / size / slots), n // size, size, slots))
    if not options:
        raise ValueError(f"No complete equal strings in {low}..{high} with available trackers and DC capacity")
    _, count, size, slots = min(options)
    router = Router(plan.site, limits.route_clearance_mm)
    panels = [box(x, y, x+plan.width, y+plan.height) for x, y in plan.origins]
    occupied = []
    for p in candidates:
        env = p.envelope(limits)
        if (not plan.site.roof.contains_properly(env) or not router.free.covers(Point(p.xy))
                or any(env.intersects(obj) for obj in (*plan.site.keepouts, *panels, *occupied))):
            raise ValueError("Invalid inverter envelope or terminal. Check candidates and clearances")
        occupied.append(env)

    results = []
    for axis in (2, 1):
        for reverse in (False, True):
            modules = list(ordered(plan, axis, reverse))
            try:
                result = assign(router, modules, candidates, slots, count, size)
            except ValueError:
                continue
            results.append(result)
    if not results:
        raise ValueError("No complete routing found for the candidate positions and string banks")
    _, used, circuits = min(results, key=lambda item: item[0])
    if Counter(m for c in circuits for m in c.ids) != Counter(k for k, _ in modules):
        raise ValueError("Incomplete module mapping")
    return Design(plan, limits, tuple(used), tuple(circuits))


def assign(router, modules, candidates, slots, count, size):
    # Compare complete assignments. Each candidate can host exactly one bank.
    rows = [modules[i*size:(i+1)*size] for i in range(count)]
    banks = [rows[i:i+slots] for i in range(0, count, slots)]
    costs = []
    for chunks in banks:
        choices = {}
        for idx, p in enumerate(candidates):
            try:
                runs = [(router.route(p.xy, row[0][1]), router.route(p.xy, row[-1][1]))
                        for row in chunks]
                for a, b in runs:
                    router.verify(a)
                    router.verify(b)
            except ValueError:
                continue
            choices[idx] = (sum(length(a)+length(b) for a, b in runs), runs)
        costs.append(choices)

    @lru_cache(maxsize=256)
    def score(i, mask):
        if i == len(banks):
            return 0.0, ()
        best = (float("inf"), ())
        for idx, (cost, _) in costs[i].items():
            bit = 1 << idx
            if not (mask & bit):
                tail, positions = score(i+1, mask | bit)
                best = min(best, (cost+tail, (idx, *positions)))
        return best

    total, selected = score(0, 0)
    if len(selected) != len(banks):
        raise ValueError("No reachable assignment")
    circuits = []
    for i, idx in enumerate(selected):
        runs = costs[i][idx][1]
        for tracker, (row, (a, b)) in enumerate(zip(banks[i], runs, strict=True), 1):
            ids, centres = zip(*row)
            chain = [centres[0]]
            for end in centres[1:]:
                chain.extend(router.route(chain[-1], end)[1:])
            router.verify(chain)
            total += length(chain)
            circuits.append(Circuit(f"S{len(circuits)+1:02d}", f"INV{i+1}",
                                    tracker, ids, tuple(chain), a, b))
    return total, [candidates[i] for i in selected], circuits
