"""Independent count reconciliation. Never convert an audit into a proposed design."""
from collections import Counter
from typing import Annotated, Literal

from pydantic import Field

from .engineering import Input

Count = Annotated[int, Field(strict=True, gt=0, le=1_000_000)]
Watts = Annotated[int, Field(strict=True, gt=0, le=5000)]


class ArrayGroup(Input):
    surface: Literal["ground", "roof", "facade", "carport", "canopy", "other"]
    modules: Count
    module_wp: Watts


class Existing(Input):
    groups: list[ArrayGroup] = Field(min_length=1, max_length=256)
    declared_wp: Annotated[int, Field(strict=True, ge=1, le=10**12)] | None = None
    drawing_modules: Annotated[int, Field(strict=True, ge=0, le=10**9)] | None = None
    string_lengths: list[Count] | None = Field(default=None, min_length=1, max_length=20000)
    expected_strings: Count | None = None


def audit(data, reference=None):
    ref = reference or {}
    fields = [g.modules for g in data.groups]
    n = sum(fields)
    subtotals = Counter()
    for g in data.groups:
        subtotals[g.surface] += g.modules*g.module_wp
    total = sum(subtotals.values())
    flags = []
    if data.drawing_modules is not None and data.drawing_modules != n:
        flags.append("CAD_COUNT")
    if data.declared_wp is not None and total != data.declared_wp:
        flags.append("DECLARED_POWER")
    lengths = data.string_lengths
    source = "operator" if lengths else "missing"
    parallel = None
    trackers = inverters = None
    if "summary" in ref or "wiring" in ref:
        s, w = ref.get("summary", {}), ref.get("wiring", {})
        layout = w.get("string_layout", [])
        if (w.get("status") != "matched" or not layout or len(layout) > 20000
                or s.get("field_count") != len(fields)
                or [int(m["count"]) for m in s.get("module_fields", [])] != fields
                or s.get("declared_modules") != n or w.get("module_records") != n
                or w.get("unique_assigned_modules") != n):
            raise ValueError("Check saved identities and per-field module counts in file order")
        by_tracker = Counter((i, t) for i, t, _, _ in layout)
        inverters = len({i for i, _, _, _ in layout})
        trackers = len(by_tracker)
        if (len({tuple(row[:3]) for row in layout}) != len(layout)
                or len(layout) != w.get("strings") or inverters != w.get("inverters")
                or trackers != w.get("trackers") or any(row[3] < 1 for row in layout)):
            raise ValueError("Inconsistent saved wiring summary")
        native = [row[3] for row in layout]
        if lengths is not None and lengths != native:
            flags.append("STRING_ORDER_OR_LENGTH")
        parallel = sum(q > 1 for q in by_tracker.values())
        lengths = native
        source = "saved_topology"
    if lengths and sum(lengths) != n:
        flags.append("STRING_MODULE_COUNT")
    if data.expected_strings is not None and lengths and data.expected_strings != len(lengths):
        flags.append("STRING_COUNT")
    if not lengths:
        flags.append("NO_STRING_LENGTHS")
    return dict(modules=n, dc_wp=total, surface_wp=dict(subtotals), wiring_source=source,
                drawing_checked=data.drawing_modules is not None, declared_checked=data.declared_wp is not None,
                strings=len(lengths) if lengths else None, string_histogram=dict(Counter(lengths or [])),
                inverters=inverters, trackers=trackers, multi_string_trackers=parallel,
                flags=flags, scope="COUNTS_ONLY_OPERATOR_WATTAGE_NO_DESIGN_APPROVAL")
