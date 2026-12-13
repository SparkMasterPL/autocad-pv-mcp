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
Native mode starts AutoCAD Core Console only on generated files with fixed
scripts. It can use Autodesk licensing, logs and local startup configuration.
A failed export may leave files. Do not use partial output.
