"""Startup-only MCP clients for two fixed, locally installed project readers."""
import asyncio
from importlib.metadata import version
import json
import re
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def read_peer(package, source, calls):
    if version(package) != "0.1.0rc1":
        raise ValueError("Unsupported companion version")
    module, option = {"pvprj-mcp": ("pvprj_mcp.server", "--project"),
                      "pvmanager-mcp": ("pvmanager_mcp.server", "--export")}[package]
    params = StdioServerParameters(command=sys.executable,
                                   args=["-I", "-m", module, option, f"source={source}"])
    result = {}
    async with stdio_client(params) as (reader, writer):
        async with ClientSession(reader, writer) as session:
            await session.initialize()
            for key, name, args in calls:
                reply = await session.call_tool(name, args)
                if reply.is_error or len(reply.content) != 1:
                    raise ValueError("Peer read failed")
                result[key] = json.loads(reply.content[0].text)
    return result


async def snapshots(project=None, export=None, digest=None):
    if bool(export) != bool(digest) or (digest and not re.fullmatch("[a-fA-F0-9]{64}", digest)):
        raise ValueError("Pair a SAV with its independent SHA-256")
    data = {}
    async with asyncio.timeout(60):
        if project:
            data.update(await read_peer("pvprj-mcp", project, [
                ("summary", "pvsol_project_summary", {"project": "source"}),
                ("wiring", "pvsol_audit_saved_wiring", {"project": "source"})]))
        if export:
            data.update(await read_peer("pvmanager-mcp", export, [
                ("sav", "pvmanager_inspect_export", {"export": "source"}),
                ("verification", "pvmanager_verify_export",
                 {"export": "source", "expected_sha256": digest})]))
            if (data["verification"]["matches"] is not True
                    or data["sav"]["exch_marker"] is not True
                    or data["sav"]["sha256"] != digest.lower()):
                raise ValueError("Unverified export")
    return data


def reconcile(dc, data):
    status = dict(pvsol="absent", pvmanager="absent")
    if "summary" in data or "wiring" in data:
        summary, w = data.get("summary", {}), data.get("wiring", {})
        count = len(dc.plan.origins)
        layout = [[int(c.inverter[3:]), c.tracker, 1, len(c.ids)] for c in dc.circuits]
        if (summary.get("declared_modules") != count or summary.get("field_count") != 1
                or w.get("status") != "matched" or w.get("module_records") != count
                or w.get("unique_assigned_modules") != count or w.get("string_layout") != layout
                or w.get("inverters") != len(dc.positions) or w.get("strings") != len(layout)
                or w.get("trackers") != len(layout)):
            raise ValueError("PV*SOL single-field count or assigned string topology mismatch")
        status["pvsol"] = "count_and_topology_only"
    if "sav" in data or "verification" in data:
        if (data.get("verification", {}).get("matches") is not True
                or data.get("sav", {}).get("exch_marker") is not True):
            raise ValueError("PV Manager fingerprint mismatch")
        status["pvmanager"] = "file_identity_only"
    return status


async def observed_backup(path,digest):
    """Digest check for operator-selected backups. Never grant EXCH transfer status."""
    async with asyncio.timeout(60):
        result=await read_peer("pvmanager-mcp",path,[
            ("sav","pvmanager_inspect_export",{"export":"source"}),
            ("verification","pvmanager_verify_export",{"export":"source","expected_sha256":digest})])
        if result["verification"]["matches"] is not True or result["sav"]["sha256"]!=digest:
            raise ValueError("Changed backup")
        return dict(sha256=digest,exch_marker=result["sav"]["exch_marker"],
                    scope="File fingerprint only. No binding to application state.")
