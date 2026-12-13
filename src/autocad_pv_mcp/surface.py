"""Conservative screening of a single horizontal elevation band on a 1 m grid."""
from dataclasses import dataclass
import hashlib
import math
from urllib.parse import urlencode
from urllib.request import build_opener, Request

import numpy as np
from shapely import box, contains_xy, intersects, prepare
from shapely.affinity import affine_transform

from .maps import NoRedirect

WCS = "https://mapy.geoportal.gov.pl/wss/service/PZGIK/NMPT/GRID1/WCS/DigitalSurfaceModel"
COVERAGE = "DSM_PL-KRON86-NH"
MAX_BYTES = 9_000_000


def window(building):
    a, b, c, d = building.polygon.bounds
    bounds = math.floor(a)-2, math.floor(b)-2, math.ceil(c)+2, math.ceil(d)+2
    w, s, e, n = bounds
    if max(e-w, n-s) > 1024 or (e-w)*(n-s) > 300000:
        raise ValueError("Surface window exceeds limit")
    return bounds


def download(building):
    bbox = ",".join(map(str, window(building)))
    params = dict(SERVICE="WCS", VERSION="1.0.0", REQUEST="GetCoverage",
                  FORMAT="image/x-aaigrid", COVERAGE=COVERAGE, BBOX=bbox,
                  CRS="EPSG:2180", RESX=1, RESY=1)
    request = Request(WCS+"?"+urlencode(params, safe="/,:"))
    with build_opener(NoRedirect()).open(request, timeout=120) as response:
        if response.status != 200:
            raise ValueError("Missing surface")
        return response.read(MAX_BYTES+1)


@dataclass(frozen=True)
class Surface:
    west: float
    north: float
    z: np.ndarray
    inside: np.ndarray
    digest: str
    source: str

    def summary(self):
        valid = self.z[self.inside & np.isfinite(self.z)]
        bins, counts = np.unique(np.rint(valid * 2) / 2, return_counts=True)
        peaks = []
        for i in np.argsort(-counts, kind="stable"):
            if all(abs(float(bins[i])-p["level_m"]) >= 2 for p in peaks):
                peaks.append(dict(level_m=float(bins[i]), cells_in_half_metre_bin=int(counts[i])))
                if len(peaks) == 5:
                    break
        return dict(source=self.source, sha256=self.digest, resolution_m=1,
                    inside_centres=int(self.inside.sum()), valid_centres=len(valid),
                    missing_centres=int(self.inside.sum())-len(valid), peaks=peaks,
                    scope="Absolute height bins, not verified roof planes or obstacle types.")

    def screen(self, building, level, tolerance):
        if level is None:
            level = self.summary()["peaks"][0]["level_m"]
        if not math.isfinite(level) or not 0.1 <= tolerance <= 2:
            raise ValueError("Check height band")
        present = np.isfinite(self.z)
        high = self.inside & present & (self.z > level+tolerance)
        low = self.inside & present & (self.z < level-tolerance)
        accepted = self.inside & present & ~high & ~low
        if not accepted.any():
            raise ValueError("Empty band")
        # A partial cell with its centre outside the footprint is not verified.
        y, x = np.where(~accepted)
        west, top = self.west+x, self.north-y
        prepare(building.polygon)
        touched = intersects(building.polygon, box(west, top-1, west+1, top))
        mask = np.zeros_like(accepted)
        mask[y[touched], x[touched]] = True
        _, transform = building.local()
        rectangles = []
        for left, start, right, end in runs(mask):
            cell = box(self.west+left, self.north-end, self.west+right, self.north-start)
            rectangles.append(affine_transform(cell, transform))
            if len(rectangles) > 15000:
                raise ValueError("Too many surface exclusions")
        return tuple(rectangles), dict(level_m=level, tolerance_m=tolerance,
            higher_centres=int(high.sum()), lower_centres=int(low.sum()),
            in_band_centres=int(accepted.sum()), excluded_rectangles=len(rectangles),
            fringe_cells=int((mask & ~self.inside).sum()), **self.summary())


def runs(mask):
    """Join vertically adjacent, identical horizontal spans without filling any gaps."""
    active = {}
    for y, row in enumerate(mask):
        ends = np.flatnonzero(np.diff(np.r_[False, row, False]))
        spans = [tuple(map(int, pair)) for pair in ends.reshape(-1, 2)]
        current = {pair: active.pop(pair, y) for pair in spans}
        for (left, right), start in active.items():
            yield left, start, right, y
        active = current
    for (left, right), start in active.items():
        yield left, start, right, len(mask)


def parse_grid(raw, building, source):
    if not 0 < len(raw) <= MAX_BYTES:
        raise ValueError("Invalid grid size")
    lines = raw.decode("ascii").strip().splitlines()
    headers = {}
    start = 0
    for line in lines[:6]:
        key, value = line.split(maxsplit=1)
        key = key.lower()
        if key not in {"ncols","nrows","xllcorner","yllcorner","cellsize","nodata_value"}:
            break
        if key in headers:
            raise ValueError("Duplicate header")
        headers[key] = value
        start += 1
    cols, rows = int(headers["ncols"]), int(headers["nrows"])
    x, y = float(headers["xllcorner"]), float(headers["yllcorner"])
    if (not math.isfinite(x) or not math.isfinite(y)
            or float(headers["cellsize"]) != 1 or not 1 <= cols <= 1024 or not 1 <= rows <= 1024
            or rows*cols > 300000 or len(lines)-start != rows
            or not box(x,y,x+cols,y+rows).covers(building.polygon)):
        raise ValueError("Expected complete EPSG:2180 1 m window")
    z = np.asarray([line.split() for line in lines[start:]],dtype=float)
    if z.shape != (rows, cols) or not np.isfinite(z).all():
        raise ValueError("Invalid height grid")
    if "nodata_value" in headers:
        z[z == float(headers["nodata_value"])] = np.nan
    z[(z <= -100) | (z > 3000)] = np.nan
    north = y + rows
    inside = contains_xy(building.polygon, x+0.5+np.arange(cols),
                         north-0.5-np.arange(rows)[:,None])
    if (inside & np.isfinite(z)).sum() < 4:
        raise ValueError("No usable coverage")
    return Surface(x, north, z, inside, hashlib.sha256(raw).hexdigest(), source)
