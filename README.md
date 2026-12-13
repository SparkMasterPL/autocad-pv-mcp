# AutoCAD PV MCP

[![Tests](https://github.com/SparkMasterPL/autocad-pv-mcp/actions/workflows/test.yml/badge.svg)](https://github.com/SparkMasterPL/autocad-pv-mcp/actions/workflows/test.yml)
[![License](https://img.shields.io/badge/license-MIT-0d716a)](LICENSE)

Compare rooftop photovoltaic layouts from a clean DXF outline in a local
MCP client. Get a module schedule, a drawing with separate CAD layers and,
on Windows with AutoCAD installed, a DWG checked by reopening it.

![Synthetic rooftop with two excluded zones, 80 portrait modules versus 78 landscape modules](examples/preview.svg)

## Try it in a minute

Install from a reviewed release checkout with Python 3.12. Run these commands
from the repository root in an activated virtual environment.

```
python -m pip install .
python examples/make_demo.py
autocad-pv-mcp --demo
```

The last command starts a **stdio server**. It waits for an MCP client.
The generator prints a sample roof DXF path. The built-in demo needs no file.

For a client supporting JSON, use the absolute path to the executable from
your virtual environment if it is outside the client's PATH.

```json
{
  "mcpServers": {
    "autocad-pv": {
      "command": "autocad-pv-mcp",
      "args": ["--demo"]
    }
  }
}
```

Ask the client to do the following.

> Compare portrait and landscape for 1134 × 1762 mm modules rated 450 Wp.
> Keep 600 mm from the roof edge and more than 300 mm from each exclusion.
> Use gaps of 20 mm along X and 40 mm along Y. Show the top layout's
> first five module locations and both DC capacities.

On the synthetic 245 m² roof, the sampled grids fit **80 modules / 36.0 kWp**
and **78 modules / 35.1 kWp**. These dimensions and offsets are example inputs.

## Use your own roof

1. In a separate drawing set millimetres (INSUNITS 4). Place one closed
   LWPOLYLINE on `PV-ROOF`. Add zero to 64 closed LWPOLYLINEs on
   `PV-EXCLUDE` for skylights, vents or access corridors.
2. Use straight, zero-width segments in world XY at Z=0, normal +Z.
   Keep the exclusions entirely inside the boundary. Export just these
   model-space objects as a DXF. Other model-space entities are rejected.
   Use simple polygons with up to 256 vertices and coordinates within
   ±100,000,000 mm. Input is capped at 4 MB.
3. Replace `--demo` with `--site` and the trusted local DXF path as
   separate arguments. Restart the server to load a revised drawing.
   Add `--output-dir` with a pre-existing, private directory to enable
   exports. Each call creates a fresh subfolder. The original stays untouched.

## Native DWG on Windows

With a licensed AutoCAD installation, add `--core-console` and the absolute
path to Autodesk's `accoreconsole.exe` alongside `--output-dir`.
Here is a Codex configuration example. Adjust all paths for your machine.
Create the output folder first. Retain the system path variables shown
below if the host filters the subprocess environment.

```toml
[mcp_servers.autocad-pv]
command = "C:/pv/venv/Scripts/autocad-pv-mcp.exe"
args = ["--site", "C:/pv/roof.dxf", "--output-dir", "C:/pv/output", "--core-console", "C:/Program Files/Autodesk/AutoCAD 2026/accoreconsole.exe"]
env_vars = ["ProgramData", "ProgramFiles", "ProgramFiles(x86)", "CommonProgramFiles", "CommonProgramFiles(x86)", "windir", "COMSPEC", "TMP"]
tool_timeout_sec = 210
```

Ask the client to export the chosen plan as DWG. Core Console converts
a newly generated DXF to DWG 2018 and reopens it in a second process.
The server verifies the AC1032 signature, units and closed polyline counts
on all three layers. The original input DXF never goes to the console.
Tested locally with AutoCAD 2026 on Windows. The desktop editor can stay
closed. No Autodesk component ships with this project.

## Tool reference

| Tool | Purpose | Required option |
| --- | --- | --- |
| `pv_site` | Bounds in mm, area in m² and keep-out count | Always available |
| `pv_compare` | Two plan IDs with dimensions, counts and nominal DC kWp | Always available |
| `pv_modules` | Lower-left XY coordinates, zero-based offset, limit 1–100 | Always available |
| `pv_export` | `layout.dxf` and `modules.csv` | `--output-dir` |
| `pv_export_dwg` | Both files plus a verified `layout.dwg` | Both output and console |

The comparison takes integer `short_mm`, `long_mm` (100–5000 each, short ≤ long),
`module_wp` (1–5000), `edge_mm`, `exclusion_mm`, `gap_x_mm` and `gap_y_mm`
(0–100000). Use an ID from the last 16 plans in the same process.
The schedule contains module ID, left, bottom, width, height and Wp.
Closed module polylines use `PV-MODULE`. See [security notes](SECURITY.md)
before enabling exports or opening private drawings.

## Geometry and limits

Each orientation tries up to nine translations of a rectangular grid
aligned to world X/Y, using the start, centre and end of the available
slack per axis. The first highest count wins. Each footprint must be
covered by the roof, with edge distance at least the requested offset.
Exclusion distance must strictly exceed the specified clearance, even
at zero. Limit each orientation to 2,500 candidate cells per grid.

This is a preliminary plan-view estimate. The grid search may miss denser
arrangements. Use projected footprint dimensions. There is no model for
tilt, terrain, shading, yield, structure, wind, electrical strings or local
rules. A qualified designer must check site data and engineering requirements.

## Verification and contribution

```
python -m pip install build
python -m build
python -m unittest discover -s tests -v
```

Run tests with the package installed. GitHub Actions installs the wheel on
Windows and Linux. The optional native integration test runs only on Windows
with `PV_TEST_CONSOLE` set to the absolute path of a licensed Core Console.
It creates temporary synthetic files. [Contributions](CONTRIBUTING.md) welcome.

Independent MIT-licensed project. AutoCAD is a trademark of Autodesk.
No endorsement by Autodesk or OpenAI is implied.
