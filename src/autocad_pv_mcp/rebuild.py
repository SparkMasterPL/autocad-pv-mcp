"""Reproduce independent 2D source frames. Coordinates are always mm."""
import csv
import json
import math
from collections import Counter
from pathlib import Path
from tempfile import mkdtemp
from typing import Annotated, Literal

import ezdxf
from ezdxf import zoom
from pydantic import BaseModel, ConfigDict, Field, model_validator
from shapely import Polygon, STRtree

from .native import SAVE, _run

Key = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,47}$")]
Coord = Annotated[float, Field(strict=True, ge=-1e10, le=1e10, allow_inf_nan=False)]
COLORS = {"MODULE": 4, "STRING": 1, "TRACE": 30, "EV": 3, "FRAME": 8,
          "AC": 5, "DC": 30, "KEEP": 6, "AISLE": 3, "SURFACE": 7}
OPEN = {"TRACE", "STRING", "AC", "DC"}


class Feature(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    key: Key
    kind: Literal["MODULE", "STRING", "TRACE", "EV", "FRAME", "AC", "DC", "KEEP", "AISLE", "SURFACE"]
    xy: tuple[tuple[Coord, Coord], ...] = Field(min_length=2, max_length=4096)
    wp: int = Field(default=0, strict=True, ge=0, le=3000)

    @model_validator(mode="after")
    def check(self):
        if (self.kind == "MODULE") != bool(self.wp):
            raise ValueError("Supply nameplate watts only on modules")
        if any(a == b for a, b in zip(self.xy, self.xy[1:])):
            raise ValueError("Zero-length edge")
        if self.kind not in OPEN:
            if len(self.xy) < 3 or self.xy[0] == self.xy[-1] or not Polygon(self.xy).is_valid:
                raise ValueError("Supply simple outlines without a closing vertex")
        return self


class Sheet(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    name: Key
    expected_modules: int = Field(strict=True, ge=1, le=20000)
    expected_wp: int = Field(strict=True, ge=1)
    features: tuple[Feature, ...] = Field(min_length=1, max_length=40000)

    @model_validator(mode="after")
    def check(self):
        if len({f.key for f in self.features}) != len(self.features):
            raise ValueError("Duplicate entity identifier")
        mods = [f for f in self.features if f.kind == "MODULE"]
        if len(mods) != self.expected_modules or sum(f.wp for f in mods) != self.expected_wp:
            raise ValueError("Module schedule mismatch")
        if sum(len(f.xy) for f in self.features) > 200000:
            raise ValueError("Too many vertices")
        return self

    def summary(self):
        polys = [Polygon(f.xy) for f in self.features if f.kind == "MODULE"]
        tree = STRtree(polys)
        overlaps = 0
        largest = 0.0
        # Count each pair once. Allow tiny numerical boundary slivers.
        for i, shape in enumerate(polys):
            for j in tree.query(shape):
                if i < j:
                    area = shape.intersection(polys[j]).area
                    if area > 1:
                        overlaps += 1
                        largest = max(largest, area)
                        if overlaps >= 1000:
                            break
            if overlaps >= 1000:
                break
        return dict(name=self.name, counts=dict(Counter(f.kind for f in self.features)),
                    dc_wp=self.expected_wp, overlap_pairs=overlaps, truncated=overlaps >= 1000,
                    largest_observed_overlap_mm2=largest,
                    scope="SOURCE_PLANES_ONLY_NO_ELECTRICAL_APPROVAL")


def read_sheet(path):
    if path.suffix.lower() != ".json" or path.stat().st_size > 32_000_000:
        raise ValueError("Use a trusted JSON drawing schedule up to 32 MB")
    return Sheet.model_validate_json(path.read_bytes())


def draw(sheet, folder):
    doc = ezdxf.new("R2010", units=4)
    doc.appids.add("PVRESTORE")
    for kind, color in COLORS.items():
        doc.layers.add("PV-" + kind, color=color)
    doc.layers.add("PV-ID", color=7)
    with (folder / "geometry.csv").open("x", encoding="ascii", newline="") as file:
        rows = csv.writer(file)
        rows.writerow(["key", "kind", "wp", "vertex", "x_mm", "y_mm"])
        for f in sheet.features:
            obj = doc.modelspace().add_lwpolyline(f.xy, close=f.kind not in OPEN,
                                                  dxfattribs={"layer": "PV-" + f.kind})
            obj.set_xdata("PVRESTORE", [(1000, f.key)])
            for i, (x, y) in enumerate(f.xy):
                rows.writerow([f.key, f.kind, f.wp, i, x, y])
            if f.kind == "MODULE":
                c = Polygon(f.xy).centroid
                doc.modelspace().add_text(f.key, height=60, dxfattribs={"layer": "PV-ID"}).set_placement(
                    (c.x - 18 * len(f.key), c.y))
    zoom.extents(doc.modelspace())
    doc.saveas(folder / "layout.dxf")


# Only our own freshly generated model space is opened by the console.
READBACK = r"""(defun pv5 (/ s i f e d x)
(setvar "DIMZIN" 0)
(setq f (open (strcat (getvar "DWGPREFIX") "verify.txt") "w"))
(write-line (itoa (getvar "INSUNITS")) f)
(setq s (ssget "_X" '((0 . "LWPOLYLINE") (410 . "Model"))) i 0)
(repeat (sslength s)
(setq e (entget (ssname s i) '("PVRESTORE")) i (1+ i) d (cdr (assoc 1000 (cdadr (assoc -3 e)))))
(princ (strcat d "|" (cdr (assoc 8 e)) "|" (itoa (logand 1 (cdr (assoc 70 e))))) f)
(foreach x e (if (= 10 (car x)) (princ (strcat "|" (rtos (cadr x) 2 10) "," (rtos (caddr x) 2 10)) f)))
(princ "\n" f))
(write-line "END" f)
(close f))
"""
READBACK = " ".join(READBACK.splitlines()) + "\n(pv5)\n_.QUIT\n_Y\n"


def dwg_features(path):
    with path.open(encoding="ascii") as f:
        if f.readline().strip() != "4":
            raise ValueError("Wrong DWG units")
        for line in f:
            if line.strip() == "END":
                return
            key, layer, closed, *points = line.strip().split("|")
            yield key, layer, int(closed), [tuple(map(float, s.split(","))) for s in points]
    raise ValueError("Incomplete DWG readback")


def dxf_features(path):
    doc = ezdxf.readfile(path)
    if doc.units != 4:
        raise ValueError("Wrong DXF units")
    for e in doc.modelspace().query("LWPOLYLINE"):
        yield e.get_xdata("PVRESTORE")[0].value, e.dxf.layer, e.closed, list(e.get_points("xy"))


def compare(sheet, records):
    remaining = {f.key: f for f in sheet.features}
    maximum = 0.0
    vertices = 0
    for key, layer, closed, points in records:
        f = remaining.pop(key, None)
        if (not f or "PV-" + f.kind != layer or closed != (f.kind not in OPEN)
                or len(points) != len(f.xy)):
            raise ValueError("Missing or inconsistent geometry")
        for a, b in zip(points, f.xy):
            delta = math.dist(a, b)
            if not math.isfinite(delta) or delta > 0.01:
                raise ValueError("Vertex deviation above 0.01 mm")
            maximum = max(maximum, delta)
            vertices += 1
    if remaining:
        raise ValueError("Missing entities")
    return dict(entities=len(sheet.features), vertices=vertices, max_delta_mm=maximum)


def export_sheet(sheet, output, exe=None):
    base = Path(mkdtemp(prefix="pv-", dir=Path(output).resolve()))
    draw(sheet, base)
    path = base / "layout.dxf"
    result = dict(folder=base.name, dxf=compare(sheet, dxf_features(path)))
    if exe:
        _run(exe, path, SAVE)
        dwg = base / "layout.dwg"
        with dwg.open("rb") as file:
            if file.read(6) != b"AC1032":
                raise ValueError("Invalid DWG header")
        _run(exe, dwg, READBACK)
        result["dwg"] = compare(sheet, dwg_features(base / "verify.txt"))
    (base / "comparison.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result
