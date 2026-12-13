"""Shortest visibility paths on a conservative 2D cable surface."""
from functools import lru_cache
from heapq import heappop, heappush
from itertools import combinations
from math import dist

from shapely import LineString, Point, prepare, union_all


def length(path):
    return sum(dist(a, b) for a, b in zip(path, path[1:]))


class Router:
    def __init__(self, site, margin):
        # Submillimetre guard against precision loss along buffered boundaries.
        d = margin + 0.1
        self.site = site
        self.margin = margin
        free = site.roof.buffer(-d, join_style="mitre")
        if site.keepouts:
            free = free.difference(union_all([k.buffer(d, join_style="mitre")
                                              for k in site.keepouts]))
        if free.is_empty or free.geom_type not in ("Polygon", "MultiPolygon"):
            raise ValueError("No cable routing surface")
        self.free = free
        prepare(free)
        self.graph = {}
        pieces = [free] if free.geom_type == "Polygon" else free.geoms
        for p in pieces:
            for ring in (p.exterior, *p.interiors):
                for v in ring.coords:
                    self.graph[v] = []
        if len(self.graph) > 120:
            raise ValueError("Simplify routing boundaries to at most 120 buffered vertices")
        for a, b in combinations(self.graph, 2):
            if self.visible(a, b):
                cost = dist(a, b)
                self.graph[a].append((cost, b))
                self.graph[b].append((cost, a))
        self.links = lru_cache(maxsize=512)(self._links)

    def visible(self, a, b):
        return self.free.covers(LineString((a, b)))

    def _links(self, a):
        return [(dist(a, b), b) for b in self.graph if a == b or self.visible(a, b)]

    def route(self, a, b):
        if self.visible(a, b):
            return (a, b)
        if not self.free.covers(Point(a)) or not self.free.covers(Point(b)):
            raise ValueError("Terminal outside cable surface")
        costs = dict((v, d) for d, v in self.links(b))
        queue = [(0.0, a, (a,))]
        seen = set()
        while queue:
            total, node, path = heappop(queue)
            if node in seen:
                continue
            if node == b:
                return path
            seen.add(node)
            for cost, v in (self.links(a) if node == a else self.graph[node]):
                if v not in seen:
                    heappush(queue, (total + cost, v, path + (v,)))
            if node in costs:
                heappush(queue, (total + costs[node], b, path + (b,)))
        raise ValueError("Disconnected cable surface")

    def verify(self, path):
        line = LineString(path)
        if (not self.site.roof.covers(line)
                or self.site.roof.boundary.distance(line) < self.margin
                or any(k.distance(line) < self.margin for k in self.site.keepouts)):
            raise ValueError("Routing clearance failed")
