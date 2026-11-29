<#
.SYNOPSIS
    Starts, stops or shows the demonstration API and worker.

.DESCRIPTION
    Runs "python -m app.demo.launcher <action> --api-port <port>" with the
    project's Python and exits with its exit code. All the work is done by
    backend\app\demo\launcher.py; this script sets no environment variable.

    start   starts a second API (default port 8001) and the demonstration
            worker. Both get DEMO_MODE=true in THEIR OWN environment only, so
            the real worker keeps collecting into the real database. Run
            scripts\demo_reset.ps1 once before the first start.
    stop    stops the two processes the launcher recorded, by process id
            only, after checking that each is really one of them.
    status  shows whether they run and what the health endpoint answers.

    Run it from a normal window: the launcher refuses to start when this window
    has APP_ENV=test, APP_ENV=production or DEMO_MODE=true.

    Every row the demonstration API serves is synthetic: demonstration data,
    not real traffic.

    Exit code 0 = done. 1 = failed (start: both processes were stopped again).
    2 = refused.

.PARAMETER Action
    start, stop or status.

.PARAMETER ApiPort
    The port of the demonstration API (default 8001). It must differ from the
    real API's port (API_PORT, 8000) and from LABEL_PAGE_PORT.

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\demo_launch.ps1 -Action start

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\demo_launch.ps1 -Action stop
#>

[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('start', 'stop', 'status')]
    [string]$Action,
    [int]$ApiPort = 8001
)

# StrictMode turns a mistyped variable name into an error instead of an empty
# value. 'Stop' turns every PowerShell error into one that ends the script.
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$RepoRoot = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $RepoRoot '.venv\Scripts\python.exe'

$exitCode = 1
Push-Location -LiteralPath $RepoRoot
try {
    if (-not (Test-Path -LiteralPath $Python)) {
        throw "The project's Python was not found at .venv\Scripts\python.exe. Create the virtual environment first (README.md, Quick start)."
    }

    # Messages on the error stream are let through for this one call; success
    # is judged by the exit code.
    $ErrorActionPreference = 'Continue'
    & $Python -m app.demo.launcher $Action --api-port $ApiPort
    $exitCode = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
} catch {
    Write-Host ''
    Write-Host "demo_launch.ps1 stopped: $($_.Exception.Message)" -ForegroundColor Red
    $exitCode = 1
} finally {
    Pop-Location
}

exit $exitCode
