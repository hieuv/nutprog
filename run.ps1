# Run the app on Windows (PowerShell).
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Definition

if (-not (Test-Path "$root\.venv")) {
    python -m venv "$root\.venv"
}

& "$root\.venv\Scripts\python.exe" "$root\main.py"
