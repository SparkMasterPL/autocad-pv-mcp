"""Generate a fictitious boundary drawing in a new directory."""
from pathlib import Path
from tempfile import mkdtemp

from autocad_pv_mcp.drawing import demo, write_dxf
from autocad_pv_mcp.layout import compare


def make(path):
    plan = compare(demo(), 1134, 1762, 450, 600, 300, 20, 40)[0]
    write_dxf(path, ((k, p) for k, p in plan.outlines() if k != "PV-MODULE"))


if __name__ == "__main__":
    target = Path(mkdtemp(prefix="roof-", dir=".")) / "roof.dxf"
    make(target)
    print(target)
