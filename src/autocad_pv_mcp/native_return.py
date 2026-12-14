"""Independent checks for returned project members, without editing vendor design tables."""

from base64 import b64decode
from collections import Counter
from hashlib import sha256
from io import BytesIO
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from PIL import Image


def identical_pixels(png, encoded):
    if not encoded:
        return False
    data = b64decode("".join(encoded.split()), validate=True)
    if len(data) > 6_000_000:
        raise ValueError("Oversized embedded image")
    with (
        Image.open(BytesIO(png), formats=["PNG"]) as a,
        Image.open(BytesIO(data), formats=["PNG"]) as b,
    ):
        return (
            a.size == b.size
            and not b.is_animated
            and a.convert("RGBA").tobytes() == b.convert("RGBA").tobytes()
        )


def native_wiring(archive):
    def read(name, root):
        if archive.getinfo(name).file_size > 24_000_000:
            raise ValueError("Unsupported 3D member")
        raw = archive.read(name)
        if b"<!" in raw or b"\0" in raw:
            raise ValueError("Unsupported XML")
        element = ET.fromstring(raw.decode("utf-8-sig"))
        if element.tag != root:
            raise ValueError("Unsupported scene")
        return element

    def uid(raw):
        return (raw or "").strip().strip("{}").casefold()

    geo = "Visu3D/GeometrischeDaten.xml"
    wire = "Visu3D/Modul_Verschaltung.xml"
    if geo not in archive.namelist() and wire not in archive.namelist():
        return dict(status="missing")
    scene = read(geo, "VerschDatenGesamt")
    circuits = read(wire, "Modulverschaltung_PVSol")
    records = scene.findall(".//ModulreihenFormation/ModulreiheSparVar/FormsMRF/Modul")
    records += scene.findall(".//ModulFormation/Module")
    placed = Counter(uid(e.findtext("SignaturXML")) for e in records)
    assigned = Counter()
    topology = []
    inverters = circuits.findall("./Verschaltung/TeilAnlage/WechselRichter")
    for i, inv in enumerate(inverters, 1):
        for j, mppt in enumerate(inv.findall("MPP_Tracker"), 1):
            for k, chain in enumerate(mppt.findall("Strang"), 1):
                ids = [
                    uid(e.findtext("Zugehoerigkeit/GUID_Modul")) for e in chain.findall(".//Modul")
                ]
                if not ids:
                    raise ValueError("Empty circuit")
                topology.append((i, j, k, ids))
                assigned.update(ids)
    valid = bool(placed and "" not in placed and assigned == placed and max(placed.values()) == 1)
    return dict(
        status="assigned_once" if valid else "incomplete_or_conflicting",
        rows=[[i, j, k, len(u)] for i, j, k, u in topology] if valid else [],
        modules=len(records),
        assigned=len(assigned),
        strings=len(topology),
        inverters=len(inverters),
        unassigned=len(placed.keys() - assigned.keys()),
        foreign=len(assigned.keys() - placed.keys()),
        duplicate_assignments=sum(n - 1 for n in assigned.values()),
        topology_sha256=sha256(repr(topology).encode()).hexdigest(),
    )


def check_native(data):
    with ZipFile(BytesIO(data)) as archive:
        return native_wiring(archive)
