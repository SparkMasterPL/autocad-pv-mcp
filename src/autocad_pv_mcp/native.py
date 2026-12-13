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


def check_result(raw, plan):
    text = raw.decode("utf-16-le", errors="replace") if b"\x00" in raw else raw.decode("ascii", "replace")
    matches = re.findall(r"PVMCP_RESULT=(\d+),(\d+),(\d+),(\d+)!", text)
    expected = (4, 1, len(plan.site.keepouts), len(plan.origins))
    if not matches or any(tuple(map(int, row)) != expected for row in matches):
        raise ValueError("DWG readback mismatch")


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
    base = Path(output).resolve() / folder
    dwg = base / "layout.dwg"
    if dwg.exists():
        raise FileExistsError
    _run(exe, base / "layout.dxf", SAVE)
    with dwg.open("rb") as f:
        if f.read(6) != b"AC1032":
            raise ValueError("Unexpected DWG format")
    check_result(_run(exe, dwg, CHECK), plan)
    return folder
