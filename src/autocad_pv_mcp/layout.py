"""Axis-aligned rectangular footprints on a horizontal design plane, in mm."""
from dataclasses import dataclass
from math import floor, isfinite

import numpy as np
import shapely
from shapely import Polygon, prepare
from shapely.strtree import STRtree


@dataclass(frozen=True)
class Site:
    roof: Polygon
    keepouts: tuple[Polygon, ...] = ()

    def __post_init__(self):
        if len(self.keepouts) > 128:
            raise ValueError("Too many exclusions")
        for p in (self.roof, *self.keepouts):
            if (not isinstance(p, Polygon) or p.is_empty or p.interiors
                    or p.has_z or len(p.exterior.coords) > 4097
                    or not all(isfinite(x) and abs(x) <= 1e8
                               for point in p.exterior.coords for x in point)
                    or not p.is_valid or p.area <= 0):
                raise ValueError("Invalid 2D boundary")
        if any(not self.roof.covers(k) for k in self.keepouts):
            raise ValueError("Keep exclusions within the roof")


@dataclass(frozen=True)
class Layout:
    site: Site
    orientation: str
    watt: int
    width: int
    height: int
    origins: tuple[tuple[float, float], ...]
    clearances: tuple[int, int, int, int]
    physical_mm: tuple[int, int] | None = None

    def summary(self):
        return dict(orientation=self.orientation, modules=len(self.origins),
                    dc_kwp=len(self.origins) * self.watt / 1000,
                    footprint_mm=[self.width, self.height], module_wp=self.watt)

    def rows(self):
        for i, (x, y) in enumerate(self.origins, 1):
            yield (f"M{i:04d}", x, y, self.width, self.height, self.watt)

    def outlines(self):
        yield "PV-ROOF", list(self.site.roof.exterior.coords)[:-1]
        for k in self.site.keepouts:
            yield "PV-EXCLUDE", list(k.exterior.coords)[:-1]
        for x, y in self.origins:
            yield "PV-MODULE", list(shapely.box(x, y, x + self.width, y + self.height).exterior.coords)[:-1]


def axis(lo, hi, size, gap):
    n = max(0, floor((hi - lo + gap) / (size + gap)))
    slack = hi - lo - n * (size + gap) + gap
    offsets = dict.fromkeys((slack / 2, 0, slack))
    return n, offsets


def compare(site, short_mm, long_mm, module_wp, edge_mm, exclusion_mm, gap_x_mm, gap_y_mm,
            *, blocked=()):
    values = (short_mm, long_mm, module_wp, edge_mm, exclusion_mm, gap_x_mm, gap_y_mm)
    if (any(type(x) is not int or not 0 <= x <= 100000 for x in values)
            or not 100 <= short_mm <= long_mm <= 5000 or not 1 <= module_wp <= 5000):
        raise ValueError("Check integer dimensions and wattage")
    roof = site.roof
    prepare(roof)
    # Query individual boundary segments instead of measuring against every
    # edge of the polygon for each rectangle. Keep exact equality at the edge.
    coords = np.asarray(roof.exterior.coords)
    segments = shapely.linestrings(np.stack([coords[:-1], coords[1:]], axis=1))
    boundary = STRtree(segments)
    obstacles = STRtree((*site.keepouts, *blocked))
    x0, y0, x1, y1 = roof.bounds
    results = []
    for label, w, h in (("portrait", short_mm, long_mm), ("landscape", long_mm, short_mm)):
        nx, xs = axis(x0 + edge_mm, x1 - edge_mm, w, gap_x_mm)
        ny, ys = axis(y0 + edge_mm, y1 - edge_mm, h, gap_y_mm)
        if nx * ny > 60000:
            raise ValueError("More than 60000 grid cells per orientation")
        best = []
        if nx and ny:
            for dx in xs:
                for dy in ys:
                    keep = []
                    for start in range(0, nx * ny, 2048):
                        j, i = np.divmod(np.arange(start, min(start + 2048, nx * ny)), nx)
                        x = x0 + edge_mm + dx + i * (w + gap_x_mm)
                        y = y0 + edge_mm + dy + j * (h + gap_y_mm)
                        panels = shapely.box(x, y, x + w, y + h)
                        allowed = shapely.covers(roof, panels)
                        if edge_mm:
                            nearest = boundary.nearest(panels)
                            allowed[shapely.distance(panels, segments[nearest]) < edge_mm] = False
                        if len(obstacles):
                            # Nearest avoids unbounded pair lists for large exclusion buffers.
                            hit = obstacles.nearest(panels)
                            distances = shapely.distance(panels, obstacles.geometries[hit])
                            allowed[distances <= exclusion_mm] = False
                        keep.extend(zip(x[allowed].tolist(), y[allowed].tolist()))
                    if len(keep) > len(best):
                        best = keep
        results.append(Layout(site, label, module_wp, w, h, tuple(best),
                              (edge_mm, exclusion_mm, gap_x_mm, gap_y_mm)))
    return sorted(results, key=lambda a: -len(a.origins))
