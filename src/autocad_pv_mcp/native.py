"""Convert only our own newly generated geometry using a fixed script."""
from pathlib import Path
import re
import subprocess

SAVE = """(setvar "FILEDIA" 0)
(command "_.SAVEAS" "_2018" (strcat (getvar "DWGPREFIX") "layout.dwg"))
_.QUIT
_Y
"""
CHECK = """(defun pvc (layer / s) (setq s (ssget "_X" (list '(0 . "LWPOLYLINE") (cons 8 layer) '(70 . 1)))) (if s (sslength s) 0))
(princ (strcat "PVMCP_RESULT=" (itoa (getvar "INSUNITS")) "," (itoa (pvc "PV-ROOF")) "," (itoa (pvc "PV-EXCLUDE")) "," (itoa (pvc "PV-MODULE")) "!"))
_.QUIT
_Y
"""


EXTRA = """(defun pvn (layer kind / s) (setq s (ssget "_X" (list (cons 0 kind) (cons 8 layer)))) (if s (sslength s) 0))
(princ (strcat "PVMCP_DC=" (itoa (pvc "PV-INV")) "," (itoa (pvn "PV-STRING" "LWPOLYLINE")) "," (itoa (pvn "PV-RUN" "LWPOLYLINE")) "," (itoa (pvn "PV-ID" "TEXT")) "!"))
"""
DC_CHECK = CHECK.replace("_.QUIT", EXTRA + "_.QUIT")


def check_result(raw, plan, dc=None):
    text = raw.decode("utf-16-le", errors="replace") if b"\x00" in raw else raw.decode("ascii", "replace")
    matches = re.findall(r"PVMCP_RESULT=(\d+),(\d+),(\d+),(\d+)!", text)
    expected = (4, 1, len(plan.site.keepouts), len(plan.origins))
    if not matches or any(tuple(map(int, row)) != expected for row in matches):
        raise ValueError("DWG readback mismatch")
    if dc is not None:
        matches = re.findall(r"PVMCP_DC=(\d+),(\d+),(\d+),(\d+)!", text)
        inv, strings = len(dc.positions), len(dc.circuits)
        expected = (inv, strings, 2*strings, len(plan.origins)+inv)
        if not matches or any(tuple(map(int, row)) != expected for row in matches):
            raise ValueError("DC readback mismatch")


def _run(exe, source, script):
    with source.with_suffix(".scr").open("x", encoding="ascii") as f:
        f.write(script)
    scr = source.with_suffix(".scr")
    try:
        result = subprocess.run([str(exe), "/i", str(source), "/s", str(scr)],
                                cwd=source.parent, check=True, timeout=90,
                                stdin=subprocess.DEVNULL, capture_output=True,
                                creationflags=subprocess.CREATE_NO_WINDOW)
        return result.stdout
    finally:
        scr.unlink(missing_ok=True)


def native_export(plan, output, exe):
    from .drawing import export

    folder = export(plan, output)
    convert(plan, Path(output).resolve() / folder, exe)
    return folder


def convert(plan, base, exe, dc=None, *, dsm_count=None):
    dwg = base / "layout.dwg"
    if dwg.exists():
        raise FileExistsError
    _run(exe, base / "layout.dxf", SAVE)
    with dwg.open("rb") as f:
        if f.read(6) != b"AC1032":
            raise ValueError("Unexpected DWG format")
    script = DC_CHECK if dc else CHECK
    if dsm_count is not None:
        extra = '(princ (strcat "PVMCP_DSM=" (itoa (pvc "PV-DSM")) "!"))\n'
        script = script.replace("_.QUIT", extra+"_.QUIT")
    raw = _run(exe, dwg, script)
    check_result(raw, plan, dc)
    if dsm_count is not None:
        text = raw.decode("utf-16-le" if b"\x00" in raw else "ascii", errors="replace")
        matches = re.findall(r"PVMCP_DSM=(\d+)!", text)
        if not matches or any(int(i) != dsm_count for i in matches):
            raise ValueError("Surface exclusion count mismatch")
