"""Read a narrow subset of trusted saved 2D string diagrams. Never extract ZIP files."""
import re
import xml.etree.ElementTree as ET
from zipfile import ZipFile

from shapely import Point, Polygon, STRtree

from .rebuild import Feature, Sheet


def point(node):
    return tuple(float(node.findtext(axis)) * 1000 for axis in ("X", "Y"))


def plan(data, index, module_wp):
    if b"\x00" in data or b"<!" in data:
        raise ValueError("Unsupported XML")
    root = ET.fromstring(data.decode("utf-8-sig"))
    layers = {l.findtext("Id"): l.findtext("Name") for l in root.findall("Layers")}
    if root.tag != "PlanData" or any(layers.get(str(i)) != k for i, k in
            enumerate(["MODULAREA", "MODULES", "CABLES", "CONFIGURATION"])):
        raise ValueError("Unsupported plan layers")
    modules, labels, cables = [], [], []
    for element in root.findall("Elements"):
        layer = element.findtext("LayerId")
        pos = point(element.find("Position"))
        data = element.find("SpecificData")
        if data.find("Polygon") is not None and layer in ("1", "2"):
            points = [tuple(a + b for a, b in zip(pos, point(v)))
                      for v in data.findall("Polygon/Vectors")]
            if layer == "1":
                if len(points) != 5 or points[0] != points[-1]:
                    raise ValueError("Unsupported module outline")
                poly = Polygon(points)
                if 500_000 <= poly.area <= 4_000_000:
                    modules.append(poly)
            elif len(points) > 2:
                cables.append(points)
        elif layer == "3" and data.findtext("Block/BlockName") == "CONFIGNUMBER":
            item = data.find("Block/Elements")
            key = item.findtext("SpecificData/Text/Text")
            if pos != (0, 0) or not re.fullmatch(r"[1-9]\d*(?:\.[1-9]\d*){3}", key):
                raise ValueError("Unsupported wiring label")
            labels.append((key, Point(point(item.find("Position")))))
    if not 0 < len(modules) == len(labels) <= 20000:
        raise ValueError("Incomplete panel labels")
    # Match the saved label anchor to a unique footprint, including corner anchors.
    tree = STRtree(modules)
    keys = {}
    for key, anchor in labels:
        hits = tree.query(anchor, predicate="dwithin", distance=0.1)
        if len(hits) != 1 or hits[0] in keys:
            raise ValueError("Ambiguous label")
        keys[hits[0]] = key
    features = [Feature(key=keys[i], kind="MODULE", xy=list(m.exterior.coords)[:-1], wp=module_wp)
                for i, m in enumerate(modules)]
    centers = STRtree([m.centroid for m in modules])
    used = set()
    for path in cables:
        ids = []
        for vertex in path:
            hits = centers.query(Point(vertex), predicate="dwithin", distance=10)
            if len(hits) != 1 or hits[0] in used:
                raise ValueError("Ambiguous string vertex")
            ids.append(keys[hits[0]])
            used.add(hits[0])
        prefix = ids[0].rsplit(".", 1)[0]
        if ids != [f"{prefix}.{i+1}" for i in range(len(ids))]:
            raise ValueError("String order mismatch")
        features.append(Feature(key="S" + prefix, kind="STRING", xy=path))
    if len(used) != len(modules):
        raise ValueError("Incomplete string coverage")
    return Sheet(name=f"Plan-{index}", expected_modules=len(modules),
                 expected_wp=len(modules) * module_wp, features=features)


def read_plans(path, module_wp):
    if not module_wp or path.stat().st_size > 256_000_000:
        raise ValueError("Provide trusted diagram archive and uniform watts")
    with ZipFile(path) as archive:
        files = [f for f in archive.infolist()
                 if re.fullmatch(r"Visu3D/StrangPlan[1-9]\d*\.xml", f.filename)]
        if (not 1 <= len(files) <= 64 or sum(f.file_size for f in files) > 48_000_000
                or len({f.filename for f in files}) != len(files)):
            raise ValueError("Unsupported archive")
        sheets = [plan(archive.read(f), int(re.search(r"(\d+)\.xml$", f.filename)[1]), module_wp)
                  for f in sorted(files, key=lambda x: (len(x.filename), x.filename))]
    keys = [f.key for s in sheets for f in s.features]
    if len(keys) != len(set(keys)):
        raise ValueError("Repeated identifier across plans")
    return sheets
