<#
.SYNOPSIS
    Phase 10: runs the 14 integration steps in TEST mode, or looks at the real
    system read-only.

.DESCRIPTION
    Runs "python scripts\p10_run.py <arguments>" with the project's Python from
    the project root and exits with its exit code. All the work is done by the
    package scripts\p10; this script sets no environment variable and reads no
    file.

    e2e      TEST MODE. From a clean start of the TEST database
             causeway_traffic_test it runs the 14 steps in order (test API on
             127.0.0.1:8011, the collector worker, detection, a forecast cycle,
             the API requests, the app on an emulator if -Emulator is given, a
             MADE-UP waiting-time report, its row in PostgreSQL) and writes
             record.json and record.md into <WorkDir>\<RunName>. It has no
             parameter for a database, an address or a port. PostgreSQL itself
             is verified running, never started. Everything it stores is test
             data: the forecaster is trained on a MADE-UP dataset and the
             report is MADE-UP. Nothing it shows is a result about traffic.
    observe  The REAL system, read-only: at most 4 GET requests to the API on
             127.0.0.1:8000 and read-only SELECTs. It starts, stops and writes
             nothing. Its record says what was SEEN, never "pass".
    counts   Read-only row counts of one database into counts.json.
    cleanup  Ends what a killed e2e run left behind (reads its processes.json).

    Exit codes (e2e): 0 = every step and check passed (step 1 is always written
    pass_verified_not_started). 1 = at least one fail. 2 = refused, nothing was
    started or changed. 3 = no fail, but something was not run (for example no
    emulator: step 12). 4 = stopped by an error or Ctrl+C (clean-up done).
    5 = a guard failed after the start (everything stopped).

.PARAMETER Mode
    e2e, observe, counts or cleanup.

.PARAMETER Who
    Who really runs the command; written into every record line. Required in
    every mode. The owner passes "owner (by hand)".

.PARAMETER RunName
    Letters, digits, '_' and '-'. Default run_<yyyyMMdd>_<HHmmss>Z (UTC).
    Required for cleanup. The run folder is <WorkDir>\<RunName>.

.PARAMETER WorkDir
    Where run folders are made. Default %LOCALAPPDATA%\CausewayP10. A folder
    inside the project is refused.

.PARAMETER Emulator
    e2e: the adb serial of a BOOTED emulator, for example emulator-5554.
    Without it steps 12 and 13 are done without the app (step 12 not_run).
    NOTE: a run with -Emulator removes the app and its sign-in from the
    emulator (a guest made there against another API is lost; the next start
    of your own build makes a new guest).

.PARAMETER AppRehearsal
    e2e, needs -Emulator: only tries the app mechanisms (no worker, no
    external request). Not one of the 14-step runs.

.PARAMETER Regions
    e2e: fixture (default) or project.

.PARAMETER CollectSeconds
    e2e: the collection interval of the test worker, 120 to 600 (default 300).

.PARAMETER MaxPolls
    e2e: 2 or 3 collection cycles in a run (default 3). More is refused.

.PARAMETER DetectorThreads
    e2e: CPU threads of the detector in the test worker (default 4).

.PARAMETER SkipRestartCheck
    e2e: leaves out the restart checks X10-3 and X10-4.

.PARAMETER Container
    The PostgreSQL container for the read-only psql (default causeway-db-1).

.PARAMETER DbUser
    The database role for the read-only psql (default causeway).

.PARAMETER Database
    counts: causeway_traffic (default), causeway_traffic_test or
    causeway_traffic_demo.

.PARAMETER ApiBase
    observe: the address of the real API (default http://127.0.0.1:8000). Only
    127.0.0.1 or localhost is accepted.

.PARAMETER CompareWith
    counts: an earlier counts.json; the differences are printed.

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\p10_run.ps1 -Mode e2e -Who "owner (by hand)"

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\p10_run.ps1 -Mode e2e -Emulator emulator-5554 -Who "owner (by hand)"

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\p10_run.ps1 -Mode observe -Who "owner (by hand)"

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\p10_run.ps1 -Mode counts -RunName before_restart -Who "owner (by hand)"

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\p10_run.ps1 -Mode cleanup -RunName runA -Who "owner (by hand)"
#>

[CmdletBinding()]
param(
    [string]$Mode,
    [string]$Who,
    [string]$RunName,
    [string]$WorkDir,
    [string]$Emulator,
    [switch]$AppRehearsal,
    [string]$Regions,
    [int]$CollectSeconds,
    [int]$MaxPolls,
    [int]$DetectorThreads,
    [switch]$SkipRestartCheck,
    [string]$Container,
    [string]$DbUser,
    [string]$Database,
    [string]$ApiBase,
    [string]$CompareWith
)

# StrictMode turns a mistyped variable name into an error instead of an empty
# value. 'Stop' turns every PowerShell error into one that ends the script.
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$RepoRoot = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $RepoRoot '.venv\Scripts\python.exe'

# Only the parameters that were really given are passed on; the defaults and
# every check (also "-Who is required") live in scripts\p10\main.py.
$names = @{
    Mode = '--mode'; Who = '--who'; RunName = '--run-name'; WorkDir = '--work-dir'
    Emulator = '--emulator'; Regions = '--regions'; CollectSeconds = '--collect-seconds'
    MaxPolls = '--max-polls'; DetectorThreads = '--detector-threads'
    Container = '--container'; DbUser = '--db-user'; Database = '--database'
    ApiBase = '--api-base'; CompareWith = '--compare-with'
}
$arguments = @()
foreach ($key in $names.Keys) {
    if ($PSBoundParameters.ContainsKey($key)) {
        # "--name=value" keeps a value with spaces or a leading '-' in one piece.
        $arguments += ('{0}={1}' -f $names[$key], $PSBoundParameters[$key])
    }
}
if ($AppRehearsal) { $arguments += '--app-rehearsal' }
if ($SkipRestartCheck) { $arguments += '--skip-restart-check' }

$exitCode = 1
Push-Location -LiteralPath $RepoRoot
try {
    if (-not (Test-Path -LiteralPath $Python)) {
        throw "The project's Python was not found at .venv\Scripts\python.exe. Create the virtual environment first (README.md, Quick start)."
    }

    # Messages on the error stream are let through for this one call; success
    # is judged by the exit code.
    $ErrorActionPreference = 'Continue'
    & $Python (Join-Path $RepoRoot 'scripts\p10_run.py') @arguments
    $exitCode = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
} catch {
    Write-Host ''
    Write-Host "p10_run.ps1 stopped: $($_.Exception.Message)" -ForegroundColor Red
    $exitCode = 1
} finally {
    Pop-Location
}

exit $exitCode
