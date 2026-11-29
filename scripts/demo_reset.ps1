<#
.SYNOPSIS
    Rebuilds the demonstration database causeway_traffic_demo with synthetic data.

.DESCRIPTION
    Runs "python -m app.demo.reset" with DEMO_MODE=true and APP_ENV=development
    set for that ONE command. The values of this PowerShell window are put back
    afterwards, so the real worker and the real API are never switched into
    demonstration mode.

    The reset (backend\app\demo\reset.py) removes and rebuilds ONLY the database
    causeway_traffic_demo on this PC's Docker server. The name is fixed in the
    Python code; this script has no parameter that names a database. In order it:
      1. refuses (exit 2, nothing changed) when the settings do not point to the
         local demonstration database, when the dates are wrong, or while the
         demonstration API or worker is running (stop them first with
         scripts\demo_launch.ps1 -Action stop);
      2. rebuilds the empty database, its 19 tables (Alembic) and the seed;
      3. loads the calendars from offline sources (no network);
      4. writes the generated bundle into ml\data\synthetic\generated\;
      5. loads it: four placeholder regions, synthetic traffic rows and
         synthetic waiting times.

    Everything in the demonstration database is invented ("synthetic"). It is
    never a result. The real database causeway_traffic is not touched.

    Run it from the project root, with Docker Desktop running and the db
    service started (docker compose up -d db).

    Exit code 0 = done. 1 = failed after the rebuild started (run it again).
    2 = refused, nothing changed.

.PARAMETER Seed
    The random seed of the generator (default 20261119). The same seed and the
    same days give the same data.

.PARAMETER Days
    How many Singapore days to generate, ending yesterday (default 56, 7 to 120).

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\demo_reset.ps1

    Rebuilds the demonstration database with the default seed and 56 days.
#>

[CmdletBinding()]
param(
    [int]$Seed = 20261119,
    [int]$Days = 56
)

# StrictMode turns a mistyped variable name into an error instead of an empty
# value. 'Stop' turns every PowerShell error into one that ends the script.
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$RepoRoot = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $RepoRoot '.venv\Scripts\python.exe'
# Printed only. The Python side has its own literal name and takes no name from here.
$DemoDatabaseName = 'causeway_traffic_demo'

$exitCode = 1
$savedDemoMode = [Environment]::GetEnvironmentVariable('DEMO_MODE', 'Process')
$savedAppEnv = [Environment]::GetEnvironmentVariable('APP_ENV', 'Process')

Push-Location -LiteralPath $RepoRoot
try {
    if (-not (Test-Path -LiteralPath $Python)) {
        throw "The project's Python was not found at .venv\Scripts\python.exe. Create the virtual environment first (README.md, Quick start)."
    }

    Write-Host "Resetting the demonstration database '$DemoDatabaseName' (synthetic data only) ..."

    # The two values below exist only in this process and its child; the
    # finally block puts the old values back.
    [Environment]::SetEnvironmentVariable('DEMO_MODE', 'true', 'Process')
    [Environment]::SetEnvironmentVariable('APP_ENV', 'development', 'Process')

    # Python writes its log lines to the error stream. Under 'Stop' some
    # PowerShell 5.1 hosts would treat such a line as a failure, so for this
    # one call messages are let through; success is judged by the exit code.
    $ErrorActionPreference = 'Continue'
    & $Python -m app.demo.reset --seed $Seed --days $Days
    $exitCode = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
} catch {
    Write-Host ''
    Write-Host "demo_reset.ps1 stopped: $($_.Exception.Message)" -ForegroundColor Red
    $exitCode = 1
} finally {
    [Environment]::SetEnvironmentVariable('DEMO_MODE', $savedDemoMode, 'Process')
    [Environment]::SetEnvironmentVariable('APP_ENV', $savedAppEnv, 'Process')
    Pop-Location
}

exit $exitCode
