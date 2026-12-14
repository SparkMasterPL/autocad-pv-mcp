"""Independent, bounded industrial concept search. Dimensions in millimetres."""

from collections import defaultdict
from functools import lru_cache
import math
from typing import Annotated, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator
import shapely as sh
from shapely import Point, Polygon, LineString
from shapely.affinity import rotate

from .layout import Site, compare

# Deliberately restricted 30 A / 40 A family. See documentation for source & limits.
FAMILY = {"SG36CX-P2": (36, 50, 4), "SG75CX-P2": (75, 105, 8), "SG125CX-P2": (125, 175, 12)}
Positive = Annotated[int, Field(strict=True, gt=0, le=100000)]
Offset = Annotated[int, Field(strict=True, ge=0, le=100000)]
Handle = Annotated[str, Field(pattern=r"^[A-Za-z0-9.]{1,24}$")]
XY = tuple[
    Annotated[float, Field(allow_inf_nan=False, ge=-1e9, le=1e9)],
    Annotated[float, Field(allow_inf_nan=False, ge=-1e9, le=1e9)],
]


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)
    boundary: Handle
    exclude: list[Handle] = Field(default_factory=list, max_length=256)
    cleared: list[Handle] = Field(default_factory=list, max_length=256)
    manual: list[list[XY]] = Field(default_factory=list, max_length=64)
    module: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9 ._-]{0,62}$")
    wp: int = Field(strict=True, gt=0, le=2000)
    width: Positive
    height: Positive
    edge: Offset
    clearance: Offset
    gap_x: Offset
    gap_y: Offset
    angles: list[float] = Field(default_factory=lambda: [0], min_length=1, max_length=8)
    cold_voc_mv: Positive
    low_vmp_mv: Positive
    high_vmp_mv: Positive
    operating_ma: Positive
    short_ma: Positive
    max_system_v: int = Field(strict=True, ge=200, le=1500)
    target_dc_ac: float = Field(ge=0.5, le=1.5)
    route_clearance: Positive
    dc_drop: Offset
    ac_drop: Offset
    spare_pct: float = Field(ge=0, le=50)
    collector: XY | None = None
    stations: list[XY] = Field(default_factory=list, max_length=64)
    max_span: Offset = 0
    aisle: Offset = 0
    module_limit: int | None = Field(default=None, ge=2, le=5000, strict=True)
    exposure: Literal["single", "mixed_unverified"] = "single"

    @model_validator(mode="after")
    def validate_case(self):
        if (
            not self.low_vmp_mv <= self.high_vmp_mv < self.cold_voc_mv
            or self.operating_ma > self.short_ma
            or self.width > self.height
            or bool(self.aisle) != bool(self.max_span)
            or (self.max_span and self.max_span < 1000)
            or any(abs(a) > 180 for a in self.angles)
            or len(set(self.stations)) != len(self.stations)
            or any(not 3 <= len(x) <= 128 for x in self.manual)
        ):
            raise ValueError("Check scenario")
        return self


def balanced(count, parts):
    q, r = divmod(count, parts)
    return [q + 1] * r + [q] * (parts - r)


def select(count, req):
    """Cover every accepted module. A tracker never mixes different lengths."""
    minimum = max(2, math.ceil(200000 / req.low_vmp_mv))
    maximum = min(
        (min(1100, req.max_system_v) * 1000 - 1) // req.cold_voc_mv, 1000000 // req.high_vmp_mv, 60
    )
    parallel = min(2, 30000 // req.operating_ma, 40000 // req.short_ma)
    if maximum < minimum or not parallel or count < minimum:
        raise ValueError("No compatible string")
    options = []
    for model, (kw, cap, tracks) in FAMILY.items():
        if kw == 36 and req.operating_ma > 20000:
            continue
        limit = min(cap * 1000 // req.wp, tracks * parallel * maximum)
        for n in range(
            math.ceil(count / limit), min(len(req.stations) or 64, count // minimum) + 1
        ):
            banks = []
            for size in balanced(count, n):
                found = None
                for strings in range(
                    math.ceil(size / maximum), min(size // minimum, tracks * parallel) + 1
                ):
                    lens = balanced(size, strings)
                    # Only combine equal strings, and only if a separate MPPT is unavailable.
                    pairs = max(0, strings - tracks)
                    channels = []
                    for length in sorted(set(lens), reverse=True):
                        qty = lens.count(length)
                        used = min(pairs, qty // 2)
                        pairs -= used
                        channels.extend([[length, length]] * used + [[length]] * (qty - 2 * used))
                    if not pairs:
                        found = channels
                        break
                if found is None:
                    break
                banks.append(found)
            if len(banks) == n:
                ratio = count * req.wp / (1000 * kw * n)
                options.append((abs(ratio - req.target_dc_ac) + 0.02 * n, n, model, banks, ratio))
    if not options:
        raise ValueError("No compatible bank partition")
    _, n, model, banks, ratio = min(options)
    return dict(
        model=model,
        count=n,
        ac_kw=n * FAMILY[model][0],
        dc_ac=round(ratio, 4),
        banks=banks,
        feasible_options=len(options),
    )


def layout(outer, zones, req):
    trials = []
    winner = None
    for angle in dict.fromkeys(req.angles):
        boundary = rotate(outer, -angle, origin=(0, 0))
        masks = [rotate(k, -angle, origin=(0, 0)) for k in zones]
        variants = compare(
            Site(boundary),
            req.width,
            req.height,
            req.wp,
            req.edge,
            req.clearance,
            req.gap_x,
            req.gap_y,
            blocked=masks,
        )
        for layout in variants:
            count = len(layout.origins)
            if count > 5000 and not req.module_limit:
                raise ValueError("Limit 5000 modules per plane")
            trials.append(dict(angle=angle, orientation=layout.orientation, geometric=count))
            count = min(count, req.module_limit or 5000)
            for used in range(count, max(count - 60, 0), -1):
                try:
                    equipment = select(used, req)
                except ValueError:
                    continue
                trials[-1]["assigned"] = used
                score = (used, -abs(equipment["dc_ac"] - req.target_dc_ac), -equipment["count"])
                if not winner or score > winner[0]:
                    winner = (score, layout, angle, equipment)
                break
    if not winner:
        raise ValueError("No feasible layout")
    score, plan, angle, equipment = winner
    modules = {}
    for i, (_, x, y, w, h, _) in enumerate(plan.rows(), 1):
        if i > score[0]:
            break
        modules[i] = rotate(sh.box(x, y, x + w, y + h), angle, origin=(0, 0))
    panels = np.array(list(modules.values()))
    if (
        not sh.covers(outer, panels).all()
        or sh.distance(outer.boundary, panels).min() < req.edge - 0.001
        or (zones and sh.distance(sh.union_all(zones), panels).min() <= req.clearance)
    ):
        raise ValueError("Geometry readback")
    return modules, equipment, dict(angle=angle, orientation=plan.orientation, trials=trials)


class Mesh:
    """Route via shared triangle edges, then remove line-of-sight detours."""

    def __init__(self, outer, zones, margin):
        d = margin + 1
        self.free = outer.buffer(-d).difference(sh.union_all(zones).buffer(d))
        sh.prepare(self.free)
        self.faces = list(sh.constrained_delaunay_triangles(self.free).geoms)
        if not 0 < len(self.faces) <= 30000:
            raise ValueError("No supported routing mesh")
        self.tree = sh.STRtree(self.faces)
        edges = {}
        self.links = defaultdict(list)
        for i, face in enumerate(self.faces):
            points = list(face.exterior.coords)
            for a, b in zip(points, points[1:]):
                key = tuple(sorted((a, b)))
                if key in edges:
                    j = edges.pop(key)
                    mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
                    self.links[i].append((j, mid))
                    self.links[j].append((i, mid))
                else:
                    edges[key] = i
        self.face = lru_cache(maxsize=8192)(self._face)
        self.roots = lru_cache(maxsize=6)(self._roots)

    def _face(self, xy):
        hits = self.tree.query(Point(xy), predicate="intersects")
        if not len(hits):
            raise ValueError("Cable endpoint outside free surface")
        return int(hits[0])

    def _roots(self, target):
        parents = {target: None}
        queue = [target]
        for i in queue:
            for j, mid in self.links[i]:
                if j not in parents:
                    parents[j] = (i, mid)
                    queue.append(j)
        return parents

    def path(self, a, b):
        if a == b:
            return [a]
        if self.free.covers(LineString([a, b])):
            return [a, b]
        t = self.face(b)
        parents = self.roots(t)
        i = self.face(a)
        if i not in parents:
            raise ValueError("Disconnected route")
        path = [a]
        while i != t:
            i, mid = parents[i]
            path.append(mid)
        path.append(b)
        simple = [a]
        for j in range(2, len(path)):
            if not self.free.covers(LineString([simple[-1], path[j]])):
                simple.append(path[j - 1])
        simple.append(b)
        if not self.free.covers(LineString(simple)):
            raise ValueError("No verified cable path")
        return simple


def routing(mesh, modules, equipment, req, angle):
    centers = {k: tuple(v.centroid.coords[0]) for k, v in modules.items()}
    coords = {
        k: tuple(rotate(p.centroid, -angle, origin=(0, 0)).coords[0]) for k, p in modules.items()
    }
    banks = equipment["banks"]

    def order(axis):
        rows = defaultdict(list)
        for k, pos in coords.items():
            rows[round(pos[axis], 3)].append(k)
        return [
            k
            for i, y in enumerate(sorted(rows))
            for k in sorted(rows[y], key=lambda k: coords[k][1 - axis], reverse=bool(i % 2))
        ]

    def cost(ids):
        return sum(math.dist(centers[u], centers[v]) for u, v in zip(ids, ids[1:]))

    ids = min((order(1), order(0)), key=cost)
    groups = []
    for bank in banks:
        group = []
        for tracker, lens in enumerate(bank, 1):
            for channel, n in enumerate(lens, 1):
                group.append((tracker, channel, ids[:n]))
                ids = ids[n:]
        groups.append(group)
    assert not ids
    if req.stations:
        stations = req.stations[: len(banks)]
    else:
        stations = []
        for group in groups:
            points = [centers[k] for _, _, s in group for k in (s[0], s[-1])]
            avg = np.mean(points, axis=0)
            stations.append(min(points, key=lambda x: math.dist(x, avg)))
    hub = req.collector or stations[0]
    for xy in [*stations, hub]:
        mesh.face(xy)
    traces = []
    circuits = []

    def add(kind, label, points, vertical):
        full = [points[0]]
        for x, y in zip(points, points[1:]):
            full.extend(mesh.path(x, y)[1:])
        xy = sum(math.dist(a, b) for a, b in zip(full, full[1:]))
        traces.append(dict(key=label, kind=kind, xy=full, xy_mm=round(xy, 3), drop_mm=vertical))
        return xy

    for i, (group, inv) in enumerate(zip(groups, stations), 1):
        add("AC", f"AC{i}", [inv, hub], req.ac_drop)
        for t, c, keys in group:
            code = f"S{i}.{t}.{c}"
            pts = [centers[k] for k in keys]
            add("LINK", code, pts, 0)
            add("DC", code + "A", [pts[0], inv], req.dc_drop)
            add("DC", code + "B", [pts[-1], inv], req.dc_drop)
            circuits.append(
                dict(
                    key=code,
                    inv=i,
                    mppt=t,
                    input=c,
                    modules=keys,
                    cold_voc_v=len(keys) * req.cold_voc_mv / 1000,
                    vmp_range_v=[len(keys) * v / 1000 for v in (req.low_vmp_mv, req.high_vmp_mv)],
                )
            )
    totals = {}
    for kind in ("AC", "DC", "LINK"):
        runs = [r for r in traces if r["kind"] == kind]
        xy = sum(r["xy_mm"] for r in runs) / 1000
        drop = sum(r["drop_mm"] for r in runs) / 1000
        totals[kind] = dict(
            xy_m=round(xy, 2),
            vertical_m=round(drop, 2),
            with_spare_m=math.ceil((xy + drop) * (1 + req.spare_pct / 100))
            if kind != "LINK"
            else None,
        )
    paths = [LineString(r["xy"]) for r in traces if len(r["xy"]) > 1 and r["kind"] != "LINK"]
    totals["unique_ac_dc_xy_m"] = round(sh.union_all(paths).length / 1000, 2)
    return dict(
        circuits=circuits, traces=traces, stations=stations, collector=hub, quantities=totals
    )


def propose(source, req):
    from .underlay import checked

    from .obstacles import describe

    outer, excluded = source.plane(req.boundary, req.exclude, req.cleared)
    report = describe(source, req.boundary)
    for i, coords in enumerate(req.manual):
        excluded["manual" + str(i)] = checked(Polygon(coords))
    zones = list(excluded.values())
    aisles = []
    if req.max_span:
        x, y, r, t = outer.bounds
        for direction, span in enumerate((r - x, t - y)):
            num = math.ceil((span + req.aisle) / (req.max_span + req.aisle))
            if num > 100 or span <= (num - 1) * req.aisle:
                raise ValueError("Invalid bay dimensions")
            step = (span + req.aisle) / num
            for i in range(1, num):
                end = i * step
                aisles.append(
                    sh.box(x + end - req.aisle, y, x + end, t)
                    if not direction
                    else sh.box(x, y + end - req.aisle, r, y + end)
                )
    modules, equipment, options = layout(outer, zones + aisles, req)
    paths = routing(
        Mesh(outer, zones, req.route_clearance), modules, equipment, req, options["angle"]
    )
    warnings = [
        "Screening only. Verify loads, tilt, shading, access, protection, currents, drop and supports.",
        "LINK lengths are centreline distances. Shared XY is not a tray order.",
    ]
    if any(v["review"] for v in report["obstacles"]):
        warnings.append("Review geometric and text-based exclusions, including any released by ID.")
    if report["unresolved_count"]:
        warnings.append("Unmatched obstacle labels require manual review.")
    if aisles:
        warnings.append("Keep aisles clear of modules. Check all cable crossings separately.")
    if equipment["dc_ac"] < 0.8:
        warnings.append("Low DC/AC ratio. Check smaller inverter options.")
    if not req.stations:
        warnings.append(
            "Provisional risers under modules. Inverter space and drop positions unverified."
        )
    if not req.collector:
        warnings.append("Local AC junction at first riser. No onward feeder.")
    if source.xrefs:
        warnings.append("External references not included.")
    if source.skipped:
        warnings.append("Check omitted or invalid CAD entities against source.")
    if req.exposure == "mixed_unverified":
        warnings.append("Hypothetical single plane. Do not mix exposures in actual strings.")
    summary = dict(
        sha256=source.digest,
        boundary=req.boundary,
        exclusions=list(excluded),
        obstacle_review=report,
        cleared=req.cleared,
        aisles=len(aisles),
        modules=len(modules),
        dc_kwp=len(modules) * req.wp / 1000,
        strings=len(paths["circuits"]),
        mppt=sum(map(len, equipment["banks"])),
        equipment={k: v for k, v in equipment.items() if k != "banks"},
        quantities=paths["quantities"],
        search=options,
        warnings=warnings,
    )
    return dict(
        summary=summary,
        inputs=req.model_dump(),
        outer=outer,
        excluded=excluded,
        modules=modules,
        aisles=aisles,
        **paths,
    )
