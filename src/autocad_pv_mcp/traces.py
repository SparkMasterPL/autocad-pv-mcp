"""Recover simple series chains from trace endpoints and a supplied string schedule."""
from collections import defaultdict

from pydantic import BaseModel, ConfigDict, Field
from shapely import Point, Polygon, STRtree

from .rebuild import Coord, Key, Sheet


class Label(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    name: Key
    inverter: Key
    count: int = Field(strict=True, ge=2, le=512)
    anchor: tuple[Coord, Coord]


def trace_strings(sheet: Sheet, labels: list[Label], endpoint_mm: float, anchor_mm: float):
    """Trace IDs must start with the inverter identifier followed by a hyphen."""
    if not (0 < endpoint_mm <= 5000 and 0 < anchor_mm <= 10000 and 0 < len(labels) <= 2000):
        raise ValueError("Check bounds and label count")
    mods = [f for f in sheet.features if f.kind == "MODULE"]
    centroids = [Polygon(f.xy).centroid for f in mods]
    tree = STRtree(centroids)
    owners, graph = {}, defaultdict(set)
    for f in sheet.features:
        if f.kind != "TRACE":
            continue
        nodes = []
        for pt in (f.xy[0], f.xy[-1]):
            hits = tree.query(Point(pt), predicate="dwithin", distance=endpoint_mm)
            if len(hits) != 1:
                raise ValueError("Unresolved trace endpoint")
            nodes.append(int(hits[0]))
        i, j = nodes
        if i == j:  # annotation or terminal mark
            continue
        owner = f.key.split("-", 1)[0]
        if j in graph[i] or any(owners.setdefault(k, owner) != owner for k in nodes):
            raise ValueError("Duplicate or mixed connection")
        graph[i].add(j)
        graph[j].add(i)
    if len(graph) != len(mods) or any(len(edges) > 2 for edges in graph.values()):
        raise ValueError("Incomplete or branched wiring")
    ends = {k for k, v in graph.items() if len(v) == 1}
    available = {}
    for start in sorted(ends):
        chain = [start]
        previous = None
        while True:
            choices = graph[chain[-1]] - {previous}
            if not choices:
                break
            previous = chain[-1]
            chain.append(choices.pop())
        available[start] = chain
    mapping, assigned = {}, set()
    for label in labels:
        pt = Point(label.anchor)
        possible = [chain for i, chain in available.items() if owners[i] == label.inverter
                    and label.count == len(chain) and pt.distance(centroids[i]) <= anchor_mm]
        if len(possible) != 1 or label.name in mapping or assigned.intersection(possible[0]):
            raise ValueError("Unresolved string label")
        assigned.update(possible[0])
        mapping[label.name] = [mods[i].key for i in possible[0]]
    if len(assigned) != len(mods):
        raise ValueError("Missing or cyclic circuit")
    return mapping
