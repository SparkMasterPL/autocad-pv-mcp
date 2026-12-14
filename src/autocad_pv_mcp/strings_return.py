"""Import the Polish desktop string list or the PVPRJ native assignment into a CAD schedule."""

from collections import Counter, defaultdict
from pathlib import Path
import re
from tempfile import mkdtemp

import ezdxf

from .concept_export import difference, table
from .exchange import manager_values


def manager_strings(view):
    """Read paired text rows only, never infer from a partial UI tree."""
    values = manager_values(view)
    rows = []
    numbers = set()
    length = None
    for control in view["controls"]:
        if control.get("type") != "Text":
            continue
        name = control.get("name") or ""
        m = re.fullmatch(r"([1-9]\d{0,2}) M", name)
        if m:
            if length is not None:
                raise ValueError("Orphan string length")
            length = int(m[1])
        elif name.startswith("Inv.") or length is not None:
            m = re.fullmatch(
                r"Inv\. (\d+) - MPP (\d+) - No\. (\d+) \(Inv\. (\d+) Str\. (\d+)\)", name
            )
            if not m or length is None:
                raise ValueError("Malformed string pair")
            inv, mppt, slot, other, seq = map(int, m.groups())
            if inv != other or seq in numbers:
                raise ValueError("Duplicate or inconsistent inverter")
            numbers.add(seq)
            rows.append([inv, mppt, slot, length])
            length = None
    if (
        not rows
        or length is not None
        or numbers != set(range(1, len(rows) + 1))
        or sum(r[3] for r in rows) != values["modules"]
    ):
        raise ValueError("Partial or unassigned string list")
    return values, rows


def compare_strings(plan, rows, values):
    channels = defaultdict(list)
    if not 1 <= len(rows) <= 4096:
        raise ValueError("Unsupported schedule")
    seen = set()
    for i, m, s, n in rows:
        if (i, m, s) in seen or any(type(a) is not int or not 1 <= a <= 999 for a in (i, m, s, n)):
            raise ValueError("Invalid channel")
        seen.add((i, m, s))
        channels[i, m].append(n)
    if sum(r[3] for r in rows) != values["modules"]:
        raise ValueError("Count mismatch")
    saved = dict(
        values,
        strings=len(rows),
        used_mppt=len(channels),
        inverters=len(set(i for i, _ in channels)),
    )
    proposed = sorted(
        [c["inv"], c["mppt"], c["input"], len(c["modules"])] for c in plan["circuits"]
    )
    return dict(
        counts=difference(plan, saved),
        rows=sorted(rows),
        same_topology=sorted(rows) == proposed,
        lengths=dict(Counter(r[3] for r in rows)),
        unequal_parallel_lengths=[list(k) for k, v in sorted(channels.items()) if len(set(v)) > 1],
        scope="String counts by input only. Physical assignment and electrical limits not verified.",
    )


def draw_schedule(result, output):
    """CAD table only. No fictional placement of returned modules."""
    data = result["rows"]
    folder = Path(mkdtemp(prefix="returned-", dir=output))
    table(folder / "strings.csv", "inverter mppt input modules", data)
    doc = ezdxf.new("R2013", units=4)
    layer = "PV-RETURN"
    doc.layers.add(layer, color=4)
    entries = []

    def place(x, y, txt, h):
        doc.modelspace().add_text(txt, height=h, dxfattribs={"insert": (x, y), "layer": layer})
        entries.append((x, y, txt))

    for j, row in enumerate(data):
        col, index = divmod(j, 40)
        dx = col * 226
        if index == 0:
            place(dx, 12, "RETURN / STRING SCHEDULE", 5)
            for x, label in enumerate(["INV", "MPPT", "INPUT", "MODULES"]):
                place(dx + x * 48, 0, label, 4)
        for x, v in enumerate(row):
            place(dx + x * 48, -(index + 1) * 8, str(v), 4)
    path = folder / "strings.dxf"
    doc.saveas(path)
    check = ezdxf.readfile(path)
    restored = [(e.dxf.insert.x, e.dxf.insert.y, e.dxf.text) for e in check.modelspace()]
    if entries != restored:
        raise ValueError("Invalid returned schedule")
    return dict(folder=folder.name, strings=len(data), modules=sum(r[3] for r in data))
