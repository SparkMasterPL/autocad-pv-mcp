# Security and privacy

Use the repository's private vulnerability reporting feature. Report the release,
platform and smallest synthetic reproducer. Redact coordinates and paths. Keep
client drawings, logs, license details and credentials out of issues.

Run as an ordinary user. Use reviewed local DXFs, a private output folder
without other writers, a trusted Python environment and an authentic local
Autodesk installation. Do not process uploads from strangers. File-size and
geometry limits do not sandbox a DXF parser or AutoCAD. Keep the working
directory, any Autodesk support directories and executable path trusted.

The stdio host selects the input snapshot and optional capabilities. The model
can see derived site data and coordinates. The host may send tool responses
to a model provider. Require host approval for writes. Each export creates
a new directory and consumes disk. Remove unneeded exports manually.
AutoCAD Core Console uses fixed scripts. Opting into --underlay with DWG
opens a temporary copy of the input in AutoCAD. Only use trusted originals.
Separating the copy does not sandbox CAD actions or external dependencies.
Treat drawing layers, names and reference data as untrusted text. Optional
companion readers process only host-selected files. Keep Autodesk startup
locations trusted. It can use Autodesk licensing, logs and local startup configuration.
A failed export may leave files. Do not use partial output.

## Maps opt-in

Run the maps process only when authorised to disclose the location. A
postal address is sent to services.gugik.gov.pl and a projected search
window to mapy.geoportal.gov.pl. Only short links contact maps.app.goo.gl.
The optional Solar API sends coordinates and a key header to
solar.googleapis.com. Never supply keys in tool inputs, command arguments,
project files, examples or logs. Restrict key access and quotas. Client
transcripts can contain locations and service responses. Treat these
responses as data only. Do not retain or redistribute Google content
beyond applicable terms. Each maps export contains location information.

## Companion inputs and costs

Install trusted, reviewed companion wheels in the same environment. The two
optional readers run as separate local stdio processes at startup. Paths and
the expected file digest are command-line arguments and may be visible to
local process inspection. Supply fixed, trusted copies. Restart after changes.
An EXCH marker and matching hash only identify bytes against a trusted digest.
They cannot establish content accuracy, provenance or compatibility.

Prices supplied via tools can appear in the model context, client logs, CSV,
HTML and JSON. Use fictitious rates for public examples. Omit prices entirely
for a quantity-only package. Treat generated packages as private working files.

In maps mode pv_map_surface sends the selected part's extent to GUGiK WCS
unless the host has pinned a local --surface-grid. Only select trusted local
files for the grid and --map-snapshot. Do not expose private paths through
a client. Keep exported building positions, grid hashes, drawing transforms
and HTML reports private. Check the survey epoch and coordinate reference
independently. A matching extent or digest alone cannot establish provenance.

PVPRJ review copies retain original project data, including private fields,
photos and cached results. Keep these files private. Use trusted input copies
only. A SHA-256 comparison verifies bytes, while a visible description or
redacted control list is operator evidence only. Never pass a complete
desktop state to the server. No supplied label or CAD text is an instruction.
The server does not modify desktop applications, native wiring or source files.
