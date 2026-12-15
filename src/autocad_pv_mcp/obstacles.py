"""Conservative model-space obstacle hints. No annotation content leaves the reader."""

from collections import defaultdict
import re
import unicodedata

import shapely as sh


def marked(value):
    text = unicodedata.normalize("NFKD", value.casefold().replace("ł", "l"))
    text = "".join(c for c in text if not unicodedata.combining(c))
    return bool(
        re.search(
            r"\b(?:skylight|rooflight|lichtkuppel|lichtband|dachfenster|schornstein|"
            r"swietlik|wylaz|klap[ay][\W_]*dym|oddym|komin|chimney|centrala[\W_]*went|"
            r"hvac|klimatyzat|wentyl|wywiew|czerpni|wyrzutni|lufter|ventilat|exhaust|"
            r"roof[\W_]*(?:vent|hatch|drain)|wpust[\W_]*dach|pv[\W_]*exclude|no[\W_]*go|"
            r"keep[\W_]*out|obstacle|przeszkod|wylacze)",
            text.replace("_", " "),
        )
    )


def bind_hints(source, labels, rings, circles):
    """Infer islands by geometric nesting, independent of path order or hatch flags."""
    for group in rings.values():
        if len(group) > 512:
            raise ValueError("Too many rings")
        for key in group:
            shape = source.boundaries[key]
            if any(
                source.boundaries[other].area > shape.area
                and source.boundaries[other].contains_properly(shape)
                for other in group
            ):
                source.hints[key] = "nested_hatch"
    for key in circles:
        source.hints.setdefault(key, "circle")
    if len(labels) > 5000:
        raise ValueError("Too many obstacle labels")
    keys = list(source.boundaries)
    index = sh.STRtree(list(source.boundaries.values()))
    for handle, point, layer in labels:
        # Never turn the entire roof into an obstacle just because it has a label.
        touched = [keys[i] for i in index.query(point, predicate="intersects")]
        candidates = [
            k
            for k in touched
            if any(
                source.boundaries[p].contains_properly(source.boundaries[k])
                for p in touched
                if p != k
            )
        ]
        if len(candidates) == 1:
            source.hints[candidates[0]] = "interior_label"
        elif not any(k in source.hazards for k in touched):
            source.unplaced.append((handle, point))


def suspects(source, key):
    outer = source.boundaries[key]
    return {
        k: reason
        for k, reason in source.hints.items()
        if k != key
        and k not in source.hazards
        and (reason != "circle" or source.layers[k] == source.layers[key])
        and outer.intersection(source.boundaries[k]).area > 1
        and not source.boundaries[k].covers(outer)
    }


def label_groups(source, outer, hits):
    """Report ambiguous containment without relaxing a single exclusion or revealing text."""
    groups = []
    if not hits or not source.unplaced:
        return groups
    keys = sorted(hits)
    tree = sh.STRtree([source.boundaries[k] for k in keys])
    for handle, point in source.unplaced:
        if not outer.covers(point):
            continue
        indices = tree.query(point, predicate="intersects")
        if len(indices) < 2:
            continue
        members = sorted(keys[i] for i in indices)
        if len(members) > 32:
            groups.append(dict(handle=handle, count=len(members), review=True))
        else:
            combined = sh.union_all([source.boundaries[k] for k in members])
            groups.append(dict(handle=handle, count=len(members), members=members,
                               union_m2=round(combined.intersection(outer).area / 1e6, 3),
                               review=True))
        if len(groups) == 100:
            break
    return groups


def describe(source, key):
    if key in source.hazards:
        raise ValueError("Select a roof")
    outer = source.boundaries[key]
    hits = {
        k: source.reasons.get(k, "barred_area" if source.separate else "marked")
        for k in source.hazards
        if (not source.separate or k.startswith(key + "."))
        and source.boundaries[k].intersects(outer)
    }
    hits.update(suspects(source, key))
    unplaced = [handle for handle, p in source.unplaced if outer.covers(p)]
    clipped = [source.boundaries[k].intersection(outer) for k in hits]
    union = sh.union_all(clipped)
    return dict(
        footprints=sum(g.geom_type == "Polygon" for g in sh.get_parts(union)),
        net_excluded_m2=round(union.area / 1e6, 3),
        boundary=key,
        xrefs=source.xrefs,
        skipped=len(source.skipped),
        unresolved_labels=unplaced[:100],
        unresolved_count=len(unplaced),
        label_groups=label_groups(source, outer, hits),
        total=len(hits),
        obstacles=[
            dict(
                key=k,
                reason=hits[k],
                review=k not in source.hazards,
                area_m2=round(source.boundaries[k].intersection(outer).area / 1e6, 3),
                bounds_mm=list(source.boundaries[k].bounds),
            )
            for k in sorted(hits)[:256]
        ],
        scope="Model-space exclusion candidates, not an as-built survey. Verify labels and omitted objects.",
    )


def close_lines(source, segments, add):
    """Use only fully polygonized, explicitly marked LINE groups. Refuse dangling pieces."""
    by_layer = defaultdict(list)
    for e in segments:
        by_layer[e.dxf.layer].append(e)
    for layer, group in by_layer.items():
        key = group[0].dxf.handle
        coords = [(tuple(e.dxf.start)[:2], tuple(e.dxf.end)[:2]) for e in group]
        polygons, *left = sh.polygonize_full([sh.LineString(x) for x in coords])
        if (
            not len(polygons.geoms)
            or any(not x.is_empty for x in left)
            or any(a == b for a, b in coords)
        ):
            source.skipped.append(dict(handle=key, layer=layer, potential_obstacle=True))
            continue
        for n, p in enumerate(polygons.geoms):
            k = f"{key}.L{n}"
            add(k, layer, sh.Polygon(p.exterior), True)
            source.reasons[k] = "closed_marked_lines"
