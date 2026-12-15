# AutoCAD PV MCP

[![Tests](https://github.com/SparkMasterPL/autocad-pv-mcp/actions/workflows/test.yml/badge.svg)](https://github.com/SparkMasterPL/autocad-pv-mcp/actions/workflows/test.yml)
[![License](https://img.shields.io/badge/license-MIT-0d716a)](LICENSE)

Compare rooftop photovoltaic layouts from a clean DXF outline in a local
MCP client. Get a module schedule, a drawing with separate CAD layers and,
on Windows with AutoCAD installed, a DWG checked by reopening it.

![Synthetic rooftop with two excluded zones, 80 portrait modules versus 78 landscape modules](examples/preview.svg)

The [equipment workflow](#equipment-workflow) adds a schematic, DC cable
checks, quantities, optional costs and two local MCP cross-checks.

[Large arrays and recovered string drawings](#large-arrays-and-recovered-string-drawings)
include a 4 MWp example and native coordinate checks.

[Google Maps pins and Geoportal](#google-maps-pins-and-polish-geoportal-buildings) add optional Polish building measurements and CAD export.

See the optional [private supplier workflow](SUPPLY.md) for catalog imports, price history and reviewed client drafts.
An optional [local shop snapshot](SUPPLY.md#local-shop-snapshot) adds two read-only MCP tools.
Search observed prices and stock, then check an exact goods basket including any spare pieces
from order minima or whole packs. All examples use synthetic data.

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
   LWPOLYLINE on `PV-ROOF`. Add zero to 128 closed LWPOLYLINEs on
   `PV-EXCLUDE` for skylights, vents or access corridors.
2. Use straight, zero-width segments in world XY at Z=0, normal +Z.
   Keep the exclusions entirely inside the boundary. Export just these
   model-space objects as a DXF. Other model-space entities are rejected.
   Use simple polygons with up to 4,096 vertices and coordinates within
   ±100,000,000 mm. Input is capped at 4 MB.
3. Replace `--demo` with `--site` and the trusted local DXF path as
   separate arguments. Restart the server to load a revised drawing.
   Add `--output-dir` with a pre-existing, private directory to enable
   exports. Each call creates a fresh subfolder. The original stays untouched.

## Independent proposals on a pinned drawing

Use a trusted local file and an existing private output directory. With DXF
or a supported PVPRJ omit the console unless native output is needed. Example
for a Windows machine with AutoCAD installed:

```powershell
autocad-pv-mcp --underlay C:\PV\base.dwg --output-dir C:\PV\review --core-console "C:\Program Files\Autodesk\AutoCAD 2026\accoreconsole.exe"
```

1. Call `pv_underlay` for handles and suggested keepouts, paging by offset.
   Call `pv_roof_obstacles` with a boundary handle before generating a layout.
   The `label_groups` field identifies unresolved label handles that fall inside multiple
   exclusions. It reports the area of their clipped union in square metres and preserves
   the review requirement. Annotation text stays local. Review up to 100 groups per response.
   Groups above 32 shapes report only the handle, count and review flag.
   CAD accepts model-space mm/cm/m, closed zero-width planar polylines,
   hatch rings and circles. Bulges are flattened. Marked inserts use bounding
   boxes. Marked linework has to form closed rings. Layer names, block
   attributes and internal layers can indicate mandatory exclusions.
   Nested hatch rings, same-layer circles and uniquely enclosed labels are
   conservative review candidates. The tool reports the number of source
   objects and the deduplicated footprint area separately. The optional
   `cleared` list releases individual review IDs after inspection. It rejects
   hard exclusions, other frames and IDs also in `exclude`. Inspect unmatched
   labels, skipped entities, Xrefs and elevations in the original drawing.
   Unsupported marked obstacles block a proposal. PVPRJ imports only
   MODULAREA and BARREDAREAS geometry from supported dimension plans.
2. Call `pv_propose` with a request like this synthetic example. Replace
   the handle and every electrical design assumption before use.

```
{"request":{"boundary":"2F","exclude":[],"manual":[],"module":"Example-500",
"wp":500,"width":1100,"height":2100,"edge":500,"clearance":300,"gap_x":40,
"gap_y":150,"angles":[0,5],"max_system_v":1000,"target_dc_ac":1.15,
"cold_voc_mv":50000,"low_vmp_mv":30000,"high_vmp_mv":43000,
"operating_ma":13000,"short_ma":18000,"route_clearance":150,
"dc_drop":3000,"ac_drop":2000,"spare_pct":10}}
```

   All XY, footprints and vertical runs are mm. Use projected module sizes.
   Optional manual polygons, fixed inverter stations and AC collector share
   the drawing frame. Pair max_span and aisle to reserve access strips.
   The search ranks two orientations and sampled offsets at each supplied
   angle, then assigns strings, allowing up to 59 removals for feasibility.
   Use module_limit if needed. Maximum 5,000 panels per proposal. Model
   each exposure separately. The solver does not predict energy or shading.
3. Use the returned proposal_id (last four retained). `pv_export_proposal`
   produces a new review.html, proposal.json, geometry and planning CSVs,
   strings, cables, takeoff, DXF and surface.obj (horizontal, metres, Y up,
   local lower left, without module blocks). Optional dwg=true reopens
   generated DWG to verify geometry. LINK represents centre-to-centre runs.
   AC stops at the local collector. DC includes separate conductors. Inspect
   provisional risers, cabinet space, crossings, shared paths and allowances.
4. Call `pv_proposal_exchange` with optional numeric observed totals to
   compute deltas. Transfer OBJ or schedules by an independently verified
   application workflow. `--designer-csv` accepts a normalized geometry.csv
   in the same coordinate system. `pv_compare_drawing` compares module
   centres and footprint overlap and can also read companion evidence via
   --pvsol-project or --pvmanager-export with --sav-sha256 (see below).
   Supported SAV checks establish file identity only. For PVPRJ underlays,
   `pv_compare_saved_plane` takes proposal_id and uniform reference_wp.
   After generation it verifies the source digest, matches one saved string
   drawing by geometry (not sheet number), and checks labels and circuits.
   Read the round-trip workflow below before using a project copy.

### Native review and return

Work in private folders. The output includes an exact millimetre handover
(handover.json), two calibrated PNGs with and without proposed modules,
surface.obj, drawings and schedules. The PNG legend gives the horizontal span
between ticks. Always validate scale against known dimensions. Input files are
selected by the operator at startup. No tool takes paths or drives desktop UI.

**PV*SOL**. Use --underlay original.pvprj and --output-dir with a trusted
local folder. From a proposal, call `pvsol_review_copy`. This supports the
tested PVData v18 premium subset with a blank picture field. It appends a
design caption, embeds a preview and checks every other archive member.
Open the new file in the vendor application and save a separate return copy.
Restart with the same original, adding --pvsol-return returned.pvprj and
--return-sha256 followed by its independently measured lowercase digest.
Regenerate the identical request. Call `pvsol_read_return` with proposal_id
and the known uniform reference_wp. Review the unique matching frame,
footprint and label coincidences, keepout deltas and project-wide 3D wiring.
The comparison uses four-part saved labels and 0.1 mm footprint tolerance.
A matching preview only checks pixels. Use `pvsol_export_return_plane` for
a checked DXF or optional DWG from the saved plan. `pv_export_return_schedule`
without manager_view reconstructs a project-wide schedule in DXF and CSV.
Its inverter, tracker and string indexes follow XML order.

**PV Manager**. Import a backup in the application as a new project.
Use `pvmanager_review_label` to prepare a short identifier for the description
of that copy. Export a backup and import it as another new project. Compare
two redacted views with `pvmanager_check_return`. Only retain distinct project
aliases and the visible description Edit value and totals. A custom
operator_note can check an older note. Unless proposal_label_matched is true
it does not identify a particular generated proposal. To compare strings use
`pvmanager_read_strings` with proposal_id and a redacted view of the complete
Polish string tree. Keep the two totals and ordered text pairs. A minimal
synthetic view for a one-string example follows.

```
{"project":"copy-B","controls":[
  {"type":"Text","name":"Łączna moc : 5,00 kWp"},
  {"type":"Text","name":"Il. modułów : 10 szt."},
  {"type":"Text","name":"10 M"},
  {"type":"Text","name":"Inv. 1 - MPP 1 - No. 1 (Inv. 1 Str. 1)"}]}
```

Pass that view as manager_view to `pv_export_return_schedule` to draw a new
CAD table. Partial trees and inconsistent lengths are rejected. The optional
--pvmanager-backup and --backup-sha256 pair uses the pinned companion reader
for file identity, including backup files without EXCH. The strict transfer
check remains separate. Operator observations cannot authenticate a file.

**Limits**. Neither workflow installs proposed modules, rewrites native MPPT
assignments or runs a simulation. The native project still describes the
original plant until explicitly edited and recalculated in the vendor tool.
The returned CAD schedule carries no guessed physical positions. Verify all
vendor results independently before use.

### Equipment screening limits

The homogeneous fleet search uses three CX-P2 presets. Check current
regional revisions against the [36 kW manual](https://info-support.sungrowpower.com/application/pdf/2023/05/10/SG25_30_33_36_40_50CX-P2-UEN-Ver15-202305.pdf#page=117),
[75 kW data sheet](https://info-support.sungrowpower.com/datasheet-materials/1cb442be-4d2c-4a92-b7b4-99527176776c.pdf#page=2)
and [larger series manual](https://info-support.sungrowpower.com/product-materials/dafd7d69-b2e5-4ddb-9ac8-c62a9d0e2a4e.pdf#page=119).
Screening caps are 50/105/175 kWp DC and 4/8/12 trackers per unit with
at most two equal strings per tracker. Assumed envelopes are 30 A operating,
40 A short circuit per tracker, 200–1,000 V MPP and cold Voc strictly below
the lower of 1,100 V and the supplied system limit. Confirm individual
connector limits, temperature and bifacial factors, full-power window,
protection, cable size and voltage drop separately. These are engineering
review scenarios only. No construction approval or procurement quantities.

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
tool_timeout_sec = 680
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
| `pv_review_existing` | Reconcile existing multi-field schedules and optional saved topology | Always available |
| `pv_plant` | Fixed ground or carport project, optional battery and EV | Always available |
| `pv_plant_details` | Equipment, branches, flags and protection review | Always available |
| `pv_export_plant` | Complete project with optional three checked DWGs | `--output-dir` and console for DWG |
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
Equipment and plant generation apply the single-field comparison. The earlier geometry
and manual DC tools remain independent. Missing readers are reported as
`absent` when their file options are omitted. Use `python examples/engineering_demo.py`
to generate reader fixtures in a new local directory. These synthetic files
exercise the protocol only. Never use them in the vendor applications.

## Checking an existing installation

Use `pv_review_existing` when the design spans different module ratings,
surfaces, unequal strings or several strings on a tracker. For example, pass

```json
{"data":{"groups":[{"surface":"roof","modules":24,"module_wp":410}],
         "declared_wp":9840,"drawing_modules":24,"string_lengths":[12,12]}}
```

With a PV*SOL input, supply every module field in saved order. The reader
checks field counts and placement identities. The tool uses the saved wiring,
flags discrepancies with the optional ordered lengths, and reports string
histograms and counts of trackers with parallel strings. Without a project
file, lengths come from the operator. Missing lengths are reported explicitly.
Wattage, surface classification and CAD quantities are operator inputs.
A count match cannot verify physical location, electrical compatibility or
manufacturer data. This separate audit never changes the proposed layout.

## Plant workflow

![A synthetic AC-coupled BESS, two EV points and the PV inverter](examples/network.svg)

Run with `--demo` or a trusted site DXF. Reuse the `PV-ROOF` boundary layer
as a site polygon and `PV-EXCLUDE` for forbidden areas. These examples target
the built-in site. Set up a private `--output-dir` to enable file writes.

1. Pass [ground.json](examples/ground.json) or [carport.json](examples/carport.json)
   as the arguments to `pv_plant`. Read the project ID, warnings and
   signed-limit scenarios. The last four projects survive for the session.
2. Call `pv_plant_details` with that `project_id` for table extents, bays,
   branch checks, equipment and a protection review register.
3. Call `pv_export_plant` with the same ID. The output adds `plant.json`,
   `equipment.csv`, `protection.csv`, `network.svg` and `network.dxf` to a
   quantity-only DC package. Open `report.html` to print the Polish design
   review. With Core Console and `dwg=true`, three DWGs are reopened.
   The checks cover headers, millimetres and entity counts by layer.
   They cannot certify connections or component suitability.

### Geometry

Provide 1–32 rectangular tables, up to 256 modules combined, in the same
orientation. Coordinates in mm are the low left corner. Tables rise
toward +Y. Project the module height and slope gap separately with
cos(tilt), rounding each upward to a millimetre. The catalog check uses
physical dimensions. Placement is fixed. Clearances protect whole table
envelopes including gaps. Each carport has one centred row of parking
bays. Enter clear headroom after allowances. Read `PV-TABLE` and `PV-BAY`
in the layout or the exact rectangles in `plant.json`. Check shading,
grading, access, column positions, vehicle paths, structure and actual 3D
cable lengths separately. No shadow or structural simulation is performed.

### Power and protection review

The synthetic 9 kWp example includes an AC-coupled 20 kWh battery and two
11 kW EV points. A 12 kW EV limit yields 26 kW import at full load and
battery charging. Without the cap, import reaches 36 kW against 30 kW
available. `UNMANAGED_TOTAL` deliberately stays visible. Check fail-safe
behaviour independently. This tool cannot command an EMS or charger.

- The import bound assumes no PV. Export assumes full inverter and battery
  discharge with minimum base load and no EV demand. No automatic curtailment.
  Positive phase flows round up to watts. Totals net phases before rounding.
  A 3P device is balanced. Otherwise the entire load is on its assigned
  phase. All EV points share a phase model. Each has a separate circuit.
  Match inverter phase order to the resulting INV IDs. Battery minutes
  assume constant discharge without losses or reserve.
- `IMPORT`, `UNMANAGED` and `EXPORT` flags name the scenario and total or
  phase at risk. `IB_BELOW_ACTIVE_POWER_FLOOR` indicates a design current
  below the unity-power-factor lower bound. `IB_IN_IZ` checks the supplied
  current ordering. `BREAKING_CAPACITY` compares the entered breaking
  capacity and prospective fault current. All checks use operator inputs.
  `REVIEW` still requires an engineer. The functional blocks group devices
  for review. The sketch does not specify terminal connections, exact
  protective devices, RCD type, discrimination, bonding or earthing.
- Review applicable editions and local rules with a qualified designer.
  Scope references include [IEC 62548-1](https://webstore.iec.ch/en/publication/64171),
  [IEC 60364-7-722](https://webstore.iec.ch/en/publication/29958) and
  [IEC 62933-5-2](https://webstore.iec.ch/en/publication/68297).
  No code-compliance or commissioning decision is returned.

## Geometry and limits

Each orientation tries up to nine translations of a rectangular grid
aligned to world X/Y, using the start, centre and end of the available
slack per axis. The first highest count wins. Each footprint must be
covered by the roof, with edge distance at least the requested offset.
Exclusion distance must strictly exceed the specified clearance, even
at zero. Limit each orientation to 60,000 candidate cells per grid.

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

## Large arrays and recovered string drawings

These modes use a dedicated MCP tool list instead of the small-site design
workflow. Only use trusted files. Choose one source at launch. For example,
create an empty output directory and run the synthetic 4 MWp case:

```sh
mkdir drawings
autocad-pv-mcp --rows examples/rows.json --output-dir drawings
```

- `--rows` generates rotated projected rows with uniform modules, explicit
  pitch, horizontal gaps, series length and sequential inverter grouping.
  Projected depth and all distances are in mm. Positive angles rotate
  counterclockwise from X. The last inverter can be partially populated.
  This is geometric planning only. No site clipping, shading, voltage,
  tracker or inverter checks are implied. The example uses 6,400 modules
  and 320 strings. Each frame allows up to 20,000 modules.
- `--string-plans saved.pvprj --module-wp 500` reads supported saved
  Visu3D/StrangPlanN.xml diagrams in place. Check the uniform module
  wattage and original plan count separately. Each plan stays in its
  own projected XY frame. Supported subset: metre coordinates, layer
  IDs 0–3, four-sided outlines (0.5–4 m²), unique four-part numeric
  CONFIGNUMBER anchors inside or within 0.1 mm of their panel, and
  ordered cable chains with three or more vertices within 10 mm of
  panel centres. Label or connection ambiguity fails closed. Boundaries,
  carrier frames, two-point strokes and symbols are outside this import.
  This is not a general 3D reader.
- `--rebuild-json sheet.json` accepts a normalized schedule. Repeat the
  flag for additional independent sheets. Convert inserts and units in
  the trusted source application first. This rebuild mode takes normalized data. Use
  the separate --underlay option for trusted native drawings. Minimal example:

```json
{"name":"Zone1","expected_modules":1,"expected_wp":500,
 "features":[{"key":"M1","kind":"MODULE","wp":500,
 "xy":[[0,0],[1100,0],[1100,2000],[0,2000]]}]}
```

Use unique alphanumeric keys (dots, hyphens and underscores allowed
after the first character). MODULE, EV and FRAME are simple polygons
without a repeated closing vertex. STRING and TRACE are open polylines.
Only modules have wattage. All vertices use mm.

1. Call `pv_rebuild_summary` for counts and projected overlaps above
   1 mm². The scan stops at 1,000 pairs per sheet. Review projection
   effects before interpreting overlaps as physical interference.
2. Use `pv_rebuild_page` with the sheet name and an offset for raw geometry.
3. For TRACE records named like INV1-17, `pv_trace_strings` accepts
   labels such as `[{"name":"S1","inverter":"INV1","count":20,"anchor":[100,200]}]`
   and explicit `endpoint_mm` and `anchor_mm` radii. Each trace endpoint
   must identify a single module centre. Strokes within one module are
   ignored. Chains must uniquely fit the supplied inverter, length and
   label position with full coverage. Order starts at the label, with
   no polarity inferred.
4. With output enabled, call `pv_export_rebuild` with a sheet name.
   Set `dwg` true only with a trusted `--core-console` executable
   configured. A new folder contains layout.dxf, geometry.csv and
   comparison.json plus optional layout.dwg and verify.txt. After
   reopening each drawing the adapter checks units, polyline IDs, layers,
   closure and ordered XY vertices within 0.01 mm of the normalized
   model. Verification excludes text appearance and source conversion.
   Discard incomplete exports. Treat outputs as private.

## Google Maps pins and Polish Geoportal buildings

Launch a separate **opt-in network** server:

```sh
mkdir surveys
autocad-pv-mcp --maps --output-dir surveys
```

- Call `pv_map_buildings` with `location` set to decimal latitude,longitude
  or a [Google Maps pin](https://developers.google.com/maps/documentation/urls/get-started).
  Full links with numeric query or !3d/!4d coordinates work without a key.
  A short maps.app.goo.gl link makes one request to Google. Expand it
  manually if it does not return a single explicit pin. Camera centres,
  directions, mixed pins and unsupported links are rejected.
- For a full Polish street address with house number use `address=true`.
  [GUGiK UUG](https://services.gugik.gov.pl/uug/) must return one exact
  numbered result. Coordinates are transformed to EPSG:2180 with PROJ.
  The [national EGiB service](https://mapy.geoportal.gov.pl/wss/service/PZGIK/EGIB/WFS/UslugaZbiorcza)
  supplies building outlines via WFS. Search radius is 1–100 m (default 30).
  Up to 20 parts per query and the most recent 40 handles are retained in
  memory. Partial or empty coverage is possible. Inspect the ID, matched
  address, part, distance and pin before choosing a handle.
- Length and width describe the minimum-area rotated rectangle, not the
  wall dimensions. The long axis is measured clockwise from grid north,
  modulo 180 degrees. Footprint area excludes holes. Call `pv_map_edges`
  with a handle and ring number for actual cadastral segments in metres.
  A wall can comprise several segments. Coordinates use easting,northing.
- With output enabled, `pv_export_map` writes local millimetre geometry
  aligned to the long axis in layout.dxf, a separate PV-EXCLUDE outline
  per courtyard, edges.csv and source.json with the projected source
  vertices and affine transform. It checks all DXF vertices. Set `dwg=true`
  with a trusted `--core-console` for AutoCAD conversion and layer counts.
  Reuse via `--site` only if site_schema_compatible is true and the roof has
  been confirmed. Existing site and design complexity limits still apply.
  Roof overhangs, setbacks, height, pitch and equipment require separate
  evidence. The footprint is a preliminary reference.

Optional `--maps --google-solar` adds a separate `pv_google_roof` request for
a full Google Maps pin or coordinates. This requires an enabled, billable
[Google Solar API](https://developers.google.com/maps/documentation/solar/building-insights)
project and a restricted GOOGLE_MAPS_API_KEY supplied via the host environment.
It reports the closest Google building, imagery metadata, building ground
area, assigned roof coverage and available segment slope and azimuth.
A closest centre can belong to a different property. Always check identity.
Coverage can be partial. Keep Google Maps attribution visible and review
[applicable policies](https://developers.google.com/maps/documentation/solar/policies)
before use. No Google imagery or solar data is exported to CAD.

## Screen one horizontal roof level

Start in `--maps` mode as above. Pick a specific part from `pv_map_buildings`.
The operator can also supply `--map-snapshot survey/source.json` to enable
`pv_map_snapshot` for one trusted export from `pv_export_map`.

1. Call `pv_map_surface` with that handle. By default this sends a bounding
   box in EPSG:2180 to the [GUGiK NMPT](https://www.geoportal.gov.pl/pl/dane/numeryczny-model-pokrycia-terenu-nmpt/)
   WCS for DSM_PL-KRON86-NH. Allow more than 120 seconds on the client.
   For offline replay set `--surface-grid survey/height.asc` on the host.
   Use a trusted ESRI ASCII grid in the same CRS with xllcorner, yllcorner,
   square 1 m cells and northern row first. Independently confirm both
   horizontal and vertical datums, source and survey date. The file format
   does not establish them. Local grids disable the WCS request. The
   location lookup and optional Google tool still use the network.
2. Check missing cells and the five most frequent absolute height bins
   separated by at least 2 m. The half-metre bins are rounded to nearest,
   ties to even. Inspect the levels before using the most frequent bin.
   Select a band in metres with `pv_map_layout`. Example arguments follow.

   ```json
   {
     "handle": "replace_with_selected_handle",
     "short_mm": 1134, "long_mm": 1762, "module_wp": 450,
     "edge_mm": 1000, "exclusion_mm": 500,
     "gap_x_mm": 20, "gap_y_mm": 400, "tolerance_m": 0.6
   }
   ```

   Add `level_m` to override the automatic height. The inclusive half-width
   is 0.1–2 m. Use `manual_xyxy_mm` for rectangular keepouts as a list of
   [left, bottom, right, top] in the rotated drawing frame, e.g.
   `[[3000, 4000, 5200, 7300]]` if entirely inside the boundary.
   The baseline uses the outline, courtyards and manual zones. Both
   orientations are refitted after excluding grid cells that are higher,
   lower, missing, or touching the footprint with a centre outside.
   Adjacent cells merge only into exact rectangles. Exclusion clearance
   also applies to the resulting mask. The two orientations are alternatives.
3. With `--output-dir` set, choose one returned plan ID and call
   `pv_export_concept` with `plan_id` and optional `dwg=true`. Inspect
   layout.dxf (PV-DSM for the mask), modules.csv, concept.json and the
   Polish offline report.html. DWG verification reopens the drawing and
   checks units and counts for all four layers. The DXF is an output,
   not a new input for `--site`. Keep the original survey and grid for
   replay. concept.json includes the grid digest and affine matrix.

Limits per grid are 9 MB, 1,024 rows or columns and 300,000 cells. Up to
15,000 mask rectangles and 128 combined courtyard/manual zones are supported.
The session retains two surfaces and four plans. Invalid or missing grids
stop screening. The tool does not silently substitute the baseline.

**Use for early review only.** A height difference may be a tree, parapet,
other roof plane or equipment. A 1 m grid can miss small and flush obstacles.
The method assumes horizontal footprints, does not classify obstacle types
and does not establish usable capacity on sloping or multi-level roofs.
Verify current dimensions, load capacity, shading, access and required
clearances with a qualified designer before quoting or construction.
