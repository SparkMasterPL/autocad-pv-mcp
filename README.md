# AutoCAD PV MCP

[![Tests](https://github.com/SparkMasterPL/autocad-pv-mcp/actions/workflows/test.yml/badge.svg)](https://github.com/SparkMasterPL/autocad-pv-mcp/actions/workflows/test.yml)
[![License](https://img.shields.io/badge/license-MIT-0d716a)](LICENSE)

Compare rooftop photovoltaic layouts from a clean DXF outline in a local
MCP client. Get a module schedule, a drawing with separate CAD layers and,
on Windows with AutoCAD installed, a DWG checked by reopening it.

![Synthetic rooftop with two excluded zones, 80 portrait modules versus 78 landscape modules](examples/preview.svg)

The [equipment workflow](#equipment-workflow) adds a schematic, DC cable
checks, quantities, optional costs and two local MCP cross-checks.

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
tool_timeout_sec = 395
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
| `pv_design_dc` | Screen string limits, place inverters and route circuits | Always available |
| `pv_strings` | Ordered module IDs, lengths, MPPT and voltage ranges | Always available |
| `pv_export_dc` | Review set with optional native DWG | `--output-dir` and console for DWG |
| `pv_catalog` | Source-linked equipment and companion availability | Always available |
| `pv_engineer` | Screen the selected layout and retain a package ID | Always available |
| `pv_takeoff` | Cable results, quantities and optional rates by package ID | Always available |
| `pv_export_package` | Export drawings, report and schedules by package ID | `--output-dir` and console for DWG |
| `pv_export` | `layout.dxf` and `modules.csv` | `--output-dir` |
| `pv_export_dwg` | Both files plus a verified `layout.dwg` | Both output and console |

The comparison takes integer `short_mm`, `long_mm` (100–5000 each, short ≤ long),
`module_wp` (1–5000), `edge_mm`, `exclusion_mm`, `gap_x_mm` and `gap_y_mm`
(0–100000). Use an ID from the last 16 plans in the same process.
The schedule contains module ID, left, bottom, width, height and Wp.
Closed module polylines use `PV-MODULE`. See [security notes](SECURITY.md)
before enabling exports or opening private drawings.

## From modules to a DC review set

Run `python -m examples.dc_demo` after installing the package. Or start
the server with `--demo`, use the portrait plan from the example above and
pass its `plan_id` alongside the two fields in [dc-input.json](examples/dc-input.json)
to `pv_design_dc`. The numbers are fictitious test data. Never reuse
them as equipment specifications. The synthetic result assigns four
20-module strings to two inverters with two independent trackers each.

![DC layout on the synthetic roof](examples/dc-plan.svg)

1. Use a single module type, tilt and azimuth. Supply positive integer
   module voltages after temperature and tolerance corrections in **mV**.
   Include the worst-case cold open-circuit voltage and minimum and maximum
   operating voltages. Specify design peak operating and short-circuit
   currents in **mA**, including applicable corrections.
2. Enter the limiting DC ceiling of the system, the MPPT operating interval,
   per-input current limits and the allowed nameplate array power in **Wp**
   per inverter. Use identical inverters and independent, identical MPPTs.
   The server accepts one string per tracker and checks current bounds.
   It requires at least two modules, cold Voc strictly below the ceiling
   and the whole Vmp range within the MPPT window. Startup, power curves,
   individual tracker wattage, parallel strings and real temperature corrections
   require separate engineering. Check the actual manufacturer's manual.
3. Propose 1–8 pre-approved on-roof inverter centres in world XY mm. The
   axis-aligned envelopes include all operator-required service space.
   All candidates must fit strictly inside the roof, mutually clear and
   clear of modules and exclusions. Invalid candidates reject the request.
4. Read `pv_strings` with the resulting `design_id`. Page by offset and limit
   (1–8). The last eight designs survive independently of the layout cache
   until the session ends. Call `pv_export_dc` with that ID. Set `dwg` to
   true only with a configured Core Console. Open `report.html` locally for
   a Polish review sheet with print styles for A3 landscape.

**How the search works.** The server looks for equal-length strings covering
every module exactly once. It prefers fewer inverters, then fewer strings.
It groups consecutive strings into full banks before the final bank.
For this partition it compares four serpentine row/column orders. Each
order uses a minimum-cost assignment of distinct centres to banks and a
visibility graph around buffered exclusions and inset roof boundaries.
The objective adds centre-to-centre lengths and the two terminal runs.
It is a bounded heuristic. Rejection means no result within this search.
The DC extension supports up to 256 modules, 64 strings, 32 trackers per
inverter and 120 buffered graph vertices. A 0.1 mm guard supplements the
positive route clearance.

**Reading the output.** A new folder contains layout.dxf, modules.csv,
connections.csv (drawing labels to module IDs), strings.csv, routes.csv,
design.json, plan.svg and report.html. The additional CAD layers are
`PV-INV`, `PV-STRING`, `PV-RUN` and `PV-ID`. Optional DWG readback verifies
the extra layer counts too. Solid lines connect module centres. Dashed
lines in the SVG indicate the two home runs. The runs may cross one
another and pass under modules or equipment. This conceptual routing
does not specify polarity, pairing, bends, supports, vertical runs, conductor
sizes, harness lengths or protection. Do not use the XY totals as a cable
order. Review the schedules alongside the 2D plan for dense drawings.

## Equipment workflow

![Synthetic DC diagram with eight strings and four inverters](examples/single-line.svg)

1. Start with the demo comparison above and read `pv_catalog`. Supply the best
   layout's `plan_id` alongside the fields in [engineering-input.json](examples/engineering-input.json)
   to `pv_engineer`. Keep the returned `package_id`. The process retains four packages.
2. Call `pv_takeoff` with that ID. The demo has 8 strings of 10 modules,
   4 single-phase inverters and an estimated 94 m of 4 mm² plus 46 m of
   6 mm² cable including spare. This exercises the DC side only. AC phase
   allocation, protection, earthing and permission to connect remain external.
3. Use `pv_export_package` with the same ID. It adds `single-line.svg`,
   `single-line.dxf`, `bom.csv`, `cables.csv` and `engineering.json` to the DC
   set. With `dwg=true` it converts and reopens both drawings. Layer counts
   and units are checked. Inspect dimensioning and connectivity separately.
4. The example uses fictional net prices and totals PLN 75,017.00.
   Supply `basis="operator"` and all rates as integer grosz in the optional
   `prices` object, or omit the object to leave costs blank. Mounting and
   labor scale per module. Other costs are a single allowance. The estimate
   excludes any work or equipment outside these lines and excludes VAT.

### How the screening works

The built-in selection covers [Trina Solar NEG9R.28](https://static.trinasolar.com/sites/default/files/Datasheet_Vertex%20S%2B_NEG9R.28_EN_2024_C_web.pdf#page=2)
440–455 Wp and [Huawei SUN2000 L1](https://solar.huawei.com/dam/asset/view/1e029d00296a4b87a9823fd083db547e.pdf#page=2)
3, 4, 5 and 6 kW. Verify the exact market, model revision and operating
conditions before use. Model dimensions must match the layout. The tool
uses the inverter's recommended maximum PV watts as a hard cap. It rounds
cold Voc up to mV after applying the linear temperature coefficient relative
to 25 °C and the supplied margin in thousandths. Enter independently verified
per-module Vmp and current extrema. Startup and power curves require separate
checks. The demo's margins, temperatures and route allowances are illustrative.

The tool screens [Nexans 4 mm²](https://latrivenetacavi.nexans.com/en/products/industrial-and-logistics/industrial-Dca-class/NPE%C2%AE-SUN-P38533/product~038021106~.html)
then [6 mm²](https://latrivenetacavi.nexans.com/en/products/industrial-and-logistics/industrial-Dca-class/NPE%C2%AE-SUN-P38533/product~038023102~.html).
Enter allowable currents in mA after site-specific [installation and thermal corrections](https://www.electrical-installation.org/enwiki/General_method_for_cable_sizing).
Zero excludes a size. Corrected capacity must cover design Isc. Cable length
sums both terminal runs once, allowances for each end and extra jumper length.
Account independently for supplied module leads, contact resistances and
other series resistance in `other_loop_mohm`. Recheck every jumper on site.

Voltage drop uses maximum operating current times total resistance. Multiply
the listed resistance at 20 °C by installed length in km and
`resistance_permille / 1000`, then add other loop resistance in matching units.
Drop rounds up to mV and must respect both `drop_limit_bp` (50 means 0.50%
of minimum string Vmp) and the minimum MPPT voltage at the inverter.
The purchase estimate adds spare to the total per size and rounds up to metres.
A failed circuit rejects that package. No automatic rerouting is attempted.

### Optional local MCP comparison

Install the reviewed 0.1.0rc1 wheels for [pvprj-mcp](https://github.com/SparkMasterPL/pvprj-mcp)
and/or [pvmanager-mcp](https://github.com/SparkMasterPL/pvmanager-mcp) in this server's
virtual environment. Append the desired options to its startup arguments.

- `--pvsol-project PATH` compares the module count in one field, saved assignment
  audit and ordered inverter / MPPT / string counts and lengths. It cannot
  match physical module positions, identities, models or simulation results.
- Pair `--pvmanager-export PATH` with `--sav-sha256 HEX` from an independent
  trusted record. The reader checks the EXCH marker and exact file fingerprint.
  It does not import structural design, components or prices.

The server reads the chosen files once through fixed local stdio tools.
A failed read stops startup. A mismatched PV*SOL topology stops `pv_engineer`.
Only the equipment workflow applies the comparison. The earlier geometry
and manual DC tools remain independent. Missing readers are reported as
`absent` when their file options are omitted. Use `python examples/engineering_demo.py`
to generate reader fixtures in a new local directory. These synthetic files
exercise the protocol only. Never use them in the vendor applications.

## Geometry and limits

Each orientation tries up to nine translations of a rectangular grid
aligned to world X/Y, using the start, centre and end of the available
slack per axis. The first highest count wins. Each footprint must be
covered by the roof, with edge distance at least the requested offset.
Exclusion distance must strictly exceed the specified clearance, even
at zero. Limit each orientation to 2,500 candidate cells per grid.

This is a preliminary plan-view estimate. The grid search may miss denser
arrangements. Use projected footprint dimensions. There is no model for
tilt, terrain, shading, yield, structure, wind, electrical protection or local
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
