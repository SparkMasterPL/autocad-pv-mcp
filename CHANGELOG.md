# Changelog

## 0.11.0rc1

- Search a reviewed, time-limited local supplier snapshot. Keep listing prices, verified unit prices, whole-pack prices and warehouse counts separate.
- Consolidate repeated SKUs before applying order minima and optional whole-pack rounding. Report surplus and withhold the goods subtotal for incomplete baskets.
- Report overlapping roof exclusions around ambiguous annotations. Keep all geometry and unresolved warnings.
- Reject duplicate keys in JSON supply profiles. Existing profiles with unique keys require no migration.

## 0.10.0rc1

- Add opt-in trusted catalog ingestion and exact part pricing for underlay proposals.
- Check dated terms, stock and order units, compare vendors and export a separate net draft.

## 0.9.0rc1

- Identify overlapping roof exclusions and expose the reasons and remaining uncertainty.
- Export a calibrated proposal, a separate PVPRJ review copy and read saved frames back into CAD.
- Import complete PV Manager string trees, audit saved 3D assignments and rebuild return schedules.

## 0.8.0rc1

- Add a dedicated underlay mode for native DWG copies, DXF and PVPRJ dimension frames.
- Search for module positions, screen inverter fleets and route preliminary strings, DC and AC.
- Export checked drawings, neutral OBJ and schedules with an offline review page.
- Compare to normalized footprints and uniquely matched PVPRJ string drawings after generation.

## 0.7.0rc1

- Screen one horizontal band in live GUGiK or host-selected ASCII height grids.
- Accept complex boundaries, retain courtyards and support manual keepouts.
- Compare orientation and footprint baselines. Export CAD, CSV, provenance and an offline review sheet.
- Reopen native DWG drawings and verify surface exclusion counts.

## 0.6.0rc1

- Add optional Geoportal lookup by address, WGS84 and Google Maps pins.
- Measure oriented extents, segments and footprint with courtyard exclusions.
- Verify DXF geometry and optional DWG layer counts. Include coordinate provenance.
- Add a separately enabled Google Solar API tool for roof insights.

## 0.5.0rc1

- Rebuild independent source planes from saved string diagrams or normalized outlines.
- Generate projected multi-MWp tables, check overlaps and trace unbranched circuits.
- Compare exported DXF and native DWG vertices against keyed input geometry.

## 0.4.0rc1

- Reconcile existing multi-field schedules, mixed ratings and saved string lengths.
- Model tilted ground tables and carports with parking bay constraints.
- Check AC load and export bounds with optional BESS and EV control loss.
- Add a protection register, network schematic, AC branch checks and extended reports.
- Reopen three native DWGs and verify table, bay and network layers.

## 0.3.0rc1

- Add four tools for equipment data, DC cable screening, material quantities and optional costs.
- Draw a DC single line in SVG and DXF with optional verified native DWG output.
- Compare single-field PV*SOL wiring and check PV Manager file identity through optional local MCP readers.
- Extend the Polish A3 report with the diagram, cable schedule and net cost table.

## 0.2.0rc1

- Add DC string screening, tracker allocation, candidate ranking and 2D routing.
- Add a printable Polish A3 review set and coordinated DXF, SVG and CSV files.
- Reopen native DWGs to verify inverter, string, route and label counts.
- Preserve the original five layout tools and the read-only default.

## 0.1.0rc1

- Compare two axis-aligned module orientations on a simple 2D roof.
- Check exclusion zones and setbacks and page through module coordinates.
- Export DXF and CSV with an optional Windows AutoCAD DWG verification step.
