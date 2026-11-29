<#
.SYNOPSIS
    Phase 1 environment check for the Causeway traffic prediction project.

.DESCRIPTION
    Reports which of the required development tools are installed, their
    versions, and whether they meet the minimum this project needs.
    It only READS your system. It installs and changes nothing.

    Exit code 0 = every compulsory item is OK.
    Exit code 1 = at least one compulsory item needs attention.

    The fix for every item is described in docs/setup_windows.md. Each result
    names the section of that guide to read.

    Checked against: Python 3.13.x, Flutter 3.47 or newer (pinned 3.47.9),
    WSL 2.1.5 or newer, Android API 36 (docs/architecture.md section 4).

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\check_env.ps1
#>

$ErrorActionPreference = 'Continue'

# Versions this project is developed against (docs/architecture.md section 4).
# Keep in sync with docs/setup_windows.md.
$MinPython     = [version]'3.13'
$MaxPython     = [version]'3.14'    # exclusive upper bound: use 3.13.x
$MinFlutter    = [version]'3.47'    # anything older is reported as OUTDATED
$PinnedFlutter = '3.47.9'           # the exact version the project is pinned to
$MinWsl        = [version]'2.1.5'   # minimum for the Docker Desktop WSL 2 backend

$Guide    = 'docs/setup_windows.md'
$RepoRoot = Split-Path -Parent $PSScriptRoot

$results = New-Object System.Collections.Generic.List[object]

function Add-Result {
    param([string]$Tool, [string]$Need, [string]$Status, [string]$Detail, [string]$Section = '')
    $results.Add([pscustomobject]@{ Tool = $Tool; Need = $Need; Status = $Status; Detail = $Detail; Section = $Section })
}

function Get-FirstLine {
    # Runs a native command through cmd so stderr text is captured without
    # PowerShell 5.1 turning it into error records.
    # -Pattern picks the first line matching a regex (some tools print
    # warnings before their version line).
    param([string]$CommandLine, [string]$Pattern = '.')
    $out = cmd /c "$CommandLine 2>&1"
    if ($null -eq $out) { return '' }
    $lines = @($out) | Where-Object { $_ -and $_.ToString().Trim() }
    $line = $lines | Where-Object { $_ -match $Pattern } | Select-Object -First 1
    if (-not $line) { $line = $lines | Select-Object -First 1 }
    if (-not $line) { return '' }
    return $line.ToString().Trim()
}

function Test-OnPath {
    param([string]$Name)
    return [bool](Get-Command $Name -ErrorAction SilentlyContinue)
}

# ---------------- Python ----------------
# 'python' on a fresh Windows 11 is a 0-byte Microsoft Store placeholder, so
# the py launcher is checked first and the placeholder is reported separately.
$pythonDetail = ''
$pythonStatus = 'MISSING'
$storeAliasOnly = $false
$pythonCmd = Get-Command python -ErrorAction SilentlyContinue
if ($pythonCmd -and $pythonCmd.Source -like '*\WindowsApps\*') {
    try { $storeAliasOnly = ((Get-Item -LiteralPath $pythonCmd.Source -ErrorAction Stop).Length -eq 0) } catch { $storeAliasOnly = $true }
}

if (Test-OnPath 'py') {
    $list = @(cmd /c "py -0p 2>&1") | ForEach-Object { $_.ToString() }
    $found313 = @($list | Where-Object { $_ -match '(?<![\d.])3\.13(?!\d)' })
    if ($found313.Count -gt 0) {
        $v = Get-FirstLine 'py -3.13 --version' '^Python\s+\d'
        if ($v -match '^Python\s+3\.13\.\d+') {
            $pythonStatus = 'OK'
            $pythonDetail = "$v (run it as: py -3.13)"
        } else {
            $pythonStatus = 'ERROR'
            $pythonDetail = "py lists 3.13 but 'py -3.13 --version' answered: $v"
        }
    } elseif (@($list | Where-Object { $_ -match 'No installed Python' }).Count -gt 0) {
        $pythonDetail = 'py launcher present but no Python installed'
    } else {
        $pythonStatus = 'WRONG VERSION'
        $pythonDetail = 'Installed: ' + ((@($list) | Where-Object { $_.Trim() } | ForEach-Object { $_.Trim() }) -join '; ')
    }
} elseif ($pythonCmd -and -not $storeAliasOnly) {
    $v = Get-FirstLine 'python --version' '^Python\s+\d'
    if ($v -match '(\d+\.\d+)\.\d+') {
        $ver = [version]$Matches[1]
        if ($ver -ge $MinPython -and $ver -lt $MaxPython) { $pythonStatus = 'OK' } else { $pythonStatus = 'WRONG VERSION' }
    }
    $pythonDetail = $v
}
if ($pythonStatus -ne 'OK' -and $storeAliasOnly) {
    if ($pythonDetail) { $pythonDetail += '; ' }
    $pythonDetail += "'python' is only the Microsoft Store placeholder"
}
Add-Result 'Python 3.13' 'Compulsory' $pythonStatus $pythonDetail 'section 5'

# ---------------- Project virtual environment ----------------
$venvCfg = Join-Path $RepoRoot '.venv\pyvenv.cfg'
if (Test-Path -LiteralPath $venvCfg) {
    $venvVersion = ''
    foreach ($cfgLine in (Get-Content -LiteralPath $venvCfg)) {
        if ($cfgLine -match '^\s*version(_info)?\s*=\s*(\d+\.\d+(\.\d+)?)') { $venvVersion = $Matches[2]; break }
    }
    if ($venvVersion -match '^3\.13(\.|$)') { Add-Result 'Virtual env (.venv)' 'Compulsory' 'OK' "Python $venvVersion" 'section 5' }
    elseif ($venvVersion) { Add-Result 'Virtual env (.venv)' 'Compulsory' 'WRONG VERSION' "built with Python $venvVersion; recreate it with py -3.13" 'section 5' }
    else { Add-Result 'Virtual env (.venv)' 'Compulsory' 'ERROR' 'could not read the Python version from .venv\pyvenv.cfg' 'section 5' }

    # Were the requirement files installed? Only folder names are looked at;
    # nothing is imported or run. "Installed" does not prove the versions match
    # the pins: "python -m pip check" in the guide does that.
    $site = Join-Path $RepoRoot '.venv\Lib\site-packages'
    $missingBase = @('fastapi', 'sqlalchemy', 'psycopg', 'pytest') | Where-Object { -not (Test-Path -LiteralPath (Join-Path $site $_)) }
    if (@($missingBase).Count -eq 0) { Add-Result 'Backend packages (.venv)' 'Compulsory' 'OK' 'fastapi, sqlalchemy, psycopg and pytest are installed' 'section 5' }
    else { Add-Result 'Backend packages (.venv)' 'Compulsory' 'MISSING' ('not installed: ' + (@($missingBase) -join ', ')) 'section 5' }
    $missingMl = @('torch', 'ultralytics') | Where-Object { -not (Test-Path -LiteralPath (Join-Path $site $_)) }
    if (@($missingMl).Count -eq 0) { Add-Result 'ML packages (.venv)' 'Recommended' 'OK' 'torch and ultralytics are installed' 'section 5' }
    else { Add-Result 'ML packages (.venv)' 'Recommended' 'MISSING' ('not installed: ' + (@($missingMl) -join ', ') + ' (needed by Phase 5 at the latest)') 'section 5' }
} else {
    Add-Result 'Virtual env (.venv)' 'Compulsory' 'MISSING' 'create it in the project root: py -3.13 -m venv .venv' 'section 5'
}

# ---------------- Git ----------------
if (Test-OnPath 'git') { Add-Result 'Git' 'Compulsory' 'OK' (Get-FirstLine 'git --version') 'section 3' }
else { Add-Result 'Git' 'Compulsory' 'MISSING' 'needed by Flutter and for version control' 'section 3' }

# ---------------- VS Code ----------------
if (Test-OnPath 'code') { Add-Result 'VS Code' 'Compulsory' 'OK' ('version ' + (Get-FirstLine 'code --version')) 'section 4' }
else { Add-Result 'VS Code' 'Compulsory' 'MISSING' "'code' is not on PATH" 'section 4' }

# ---------------- WSL 2 (needed by Docker Desktop on Windows Home) ----------------
if (Test-OnPath 'wsl') {
    # wsl.exe prints UTF-16 unless WSL_UTF8 is set. This only affects this process.
    $env:WSL_UTF8 = '1'
    $wslLines = @(cmd /c "wsl --version 2>&1") | ForEach-Object { ($_.ToString() -replace "`0", '').Trim() } | Where-Object { $_ }
    $wslLine = $wslLines | Where-Object { $_ -match '\d+\.\d+\.\d+' } | Select-Object -First 1
    if ($LASTEXITCODE -eq 0 -and $wslLine -match '(\d+\.\d+\.\d+)') {
        $wslVersion = [version]$Matches[1]
        if ($wslVersion -ge $MinWsl) { Add-Result 'WSL 2' 'Compulsory' 'OK' "WSL $wslVersion (Docker Desktop needs $MinWsl or later)" 'section 6' }
        else { Add-Result 'WSL 2' 'Compulsory' 'OUTDATED' "WSL $wslVersion; Docker Desktop needs $MinWsl or later (wsl --update)" 'section 6' }
    } else {
        Add-Result 'WSL 2' 'Compulsory' 'NOT INSTALLED' "wsl.exe exists but 'wsl --version' failed (wsl --install, or wsl --update)" 'section 6'
    }
} else {
    Add-Result 'WSL 2' 'Compulsory' 'MISSING' 'wsl.exe not found (wsl --install)' 'section 6'
}

# ---------------- Docker ----------------
if (Test-OnPath 'docker') {
    $dv = Get-FirstLine 'docker --version'
    $null = cmd /c "docker info --format {{.ServerVersion}} 2>&1"
    if ($LASTEXITCODE -eq 0) { Add-Result 'Docker Desktop' 'Compulsory' 'OK' "$dv (engine running)" 'section 6' }
    else { Add-Result 'Docker Desktop' 'Compulsory' 'NOT RUNNING' "$dv (start Docker Desktop and wait for it to finish starting)" 'section 6' }
    $cv = Get-FirstLine 'docker compose version'
    if ($cv -match 'version') { Add-Result 'Docker Compose v2' 'Compulsory' 'OK' $cv 'section 6' }
    else { Add-Result 'Docker Compose v2' 'Compulsory' 'MISSING' "'docker compose version' failed" 'section 6' }
} else {
    Add-Result 'Docker Desktop' 'Compulsory' 'MISSING' 'runs PostgreSQL 18 for this project' 'section 6'
}

# ---------------- Local configuration (.env) ----------------
# Docker Compose refuses to start the database without this file. The four
# compulsory settings are tested for the unchanged placeholder text
# "change-me" (the password, both database URLs, which contain the password,
# and the token secret). Only the NAMES are reported; no value is printed.
# The pgAdmin placeholders are not tested: that container is optional.
$envFile = Join-Path $RepoRoot '.env'
if (Test-Path -LiteralPath $envFile) {
    $envLines = @(Get-Content -LiteralPath $envFile)
    $placeholderNames = @()
    foreach ($settingName in @('POSTGRES_PASSWORD', 'DATABASE_URL', 'TEST_DATABASE_URL', 'JWT_SECRET_KEY')) {
        $hit = @($envLines | Where-Object { $_ -match ('^\s*' + $settingName + '\s*=.*change-me') })
        if ($hit.Count -gt 0) { $placeholderNames += $settingName }
    }
    if ($placeholderNames.Count -gt 0) { Add-Result '.env file' 'Compulsory' 'PLACEHOLDER' ('still contains the placeholder change-me: ' + ($placeholderNames -join ', ') + '; replace them before the first database start') 'section 7' }
    else { Add-Result '.env file' 'Compulsory' 'OK' 'present (values are not shown)' 'section 7' }
} else {
    Add-Result '.env file' 'Compulsory' 'MISSING' 'create it from the template .env.example' 'section 7'
}

# ---------------- Flutter / Dart ----------------
if (Test-OnPath 'flutter') {
    $fv = Get-FirstLine 'flutter --version --no-version-check' '^Flutter\s+\d'
    $status = 'OK'
    $detail = $fv
    if ($fv -match 'Flutter\s+(\d+)\.(\d+)\.(\d+)') {
        $flutterFull = '{0}.{1}.{2}' -f $Matches[1], $Matches[2], $Matches[3]
        $flutterMinor = [version]('{0}.{1}' -f $Matches[1], $Matches[2])
        if ($flutterMinor -lt $MinFlutter) {
            $status = 'OUTDATED'
            $detail = "$fv (project is pinned to $PinnedFlutter)"
        } elseif ($flutterFull -ne $PinnedFlutter) {
            $detail = "$fv (note: project is pinned to $PinnedFlutter)"
        }
    } else {
        $status = 'ERROR'
        $detail = "could not read the version: $fv"
    }
    Add-Result 'Flutter SDK' 'Compulsory' $status $detail 'section 8'
} else {
    Add-Result 'Flutter SDK' 'Compulsory' 'MISSING' "pinned version is $PinnedFlutter" 'section 8'
}
if (Test-OnPath 'dart') {
    # Flutter's dart wrapper needs Git; without Git it prints an error instead of a version.
    $dartLine = Get-FirstLine 'dart --version' 'Dart SDK version'
    if ($dartLine -match 'Dart SDK version') { Add-Result 'Dart SDK' 'Compulsory' 'OK' $dartLine 'section 8' }
    elseif ($dartLine -match 'find git') { Add-Result 'Dart SDK' 'Compulsory' 'BLOCKED' "Flutter's dart command needs Git on PATH; install Git first, then re-run" 'section 3' }
    else { Add-Result 'Dart SDK' 'Compulsory' 'ERROR' "dart did not report a version: $dartLine" 'section 8' }
} else {
    Add-Result 'Dart SDK' 'Compulsory' 'MISSING' 'bundled with Flutter; do not install it separately' 'section 8'
}

# ---------------- Android ----------------
$studio = Join-Path $env:ProgramFiles 'Android\Android Studio\bin\studio64.exe'
if (Test-Path $studio) { Add-Result 'Android Studio' 'Compulsory' 'OK' $studio 'section 9' }
else { Add-Result 'Android Studio' 'Compulsory' 'MISSING' '' 'section 9' }

$sdk = $env:ANDROID_HOME
if (-not $sdk) { $sdk = Join-Path $env:LOCALAPPDATA 'Android\Sdk' }
if (Test-Path $sdk) {
    Add-Result 'Android SDK' 'Compulsory' 'OK' $sdk 'section 9'
    if (Test-Path (Join-Path $sdk 'platforms\android-36')) { Add-Result 'Android API 36 platform' 'Compulsory' 'OK' '' 'section 9' }
    else {
        $have = ''
        $platformDir = Join-Path $sdk 'platforms'
        if (Test-Path $platformDir) { $have = (@(Get-ChildItem -LiteralPath $platformDir -Directory -Name) -join ', ') }
        Add-Result 'Android API 36 platform' 'Compulsory' 'MISSING' "installed platforms: $have (add API 36 in SDK Manager)" 'section 9'
    }
    $adb = Join-Path $sdk 'platform-tools\adb.exe'
    if (Test-Path $adb) {
        $onPath = Test-OnPath 'adb'
        $note = if ($onPath) { 'on PATH' } else { "installed but not on PATH: $adb" }
        Add-Result 'adb (platform-tools)' 'Compulsory' 'OK' $note 'section 9'
    } else {
        Add-Result 'adb (platform-tools)' 'Compulsory' 'MISSING' 'install "Android SDK Platform-Tools" in SDK Manager' 'section 9'
    }
    $cmdline = Join-Path $sdk 'cmdline-tools\latest\bin\sdkmanager.bat'
    if (Test-Path $cmdline) { Add-Result 'Android cmdline-tools' 'Compulsory' 'OK' '' 'section 9' }
    else { Add-Result 'Android cmdline-tools' 'Compulsory' 'MISSING' 'install "Android SDK Command-line Tools (latest)" in SDK Manager' 'section 9' }
    $emulator = Join-Path $sdk 'emulator\emulator.exe'
    if (Test-Path $emulator) {
        $avds = @(cmd /c "`"$emulator`" -list-avds 2>&1" | Where-Object { $_ -and $_ -notmatch '^(INFO|WARNING|ERROR)' })
        if ($avds.Count -gt 0) { Add-Result 'Android emulator (AVD)' 'Optional*' 'OK' ($avds -join ', ') 'section 9' }
        else { Add-Result 'Android emulator (AVD)' 'Optional*' 'MISSING' 'no virtual device created yet' 'section 9' }
    } else {
        Add-Result 'Android emulator (AVD)' 'Optional*' 'MISSING' 'emulator package not installed' 'section 9'
    }
} else {
    Add-Result 'Android SDK' 'Compulsory' 'MISSING' '' 'section 9'
}

# ---------------- PostgreSQL client tools / pgAdmin ----------------
if (Test-OnPath 'psql') { Add-Result 'psql (PostgreSQL client)' 'Optional' 'OK' (Get-FirstLine 'psql --version') 'section 7' }
else { Add-Result 'psql (PostgreSQL client)' 'Not needed' 'ABSENT' 'fine: PostgreSQL runs in Docker and psql is available inside the container' 'section 7' }

$pgAdmin = @(
    (Join-Path $env:ProgramFiles 'pgAdmin 4'),
    (Join-Path $env:LOCALAPPDATA 'Programs\pgAdmin 4')
) | Where-Object { Test-Path $_ } | Select-Object -First 1
if ($pgAdmin) { Add-Result 'pgAdmin 4' 'Recommended' 'OK' $pgAdmin 'section 7' }
else { Add-Result 'pgAdmin 4' 'Recommended' 'MISSING' '' 'section 7' }

# ---------------- API client ----------------
$bruno = @(
    (Join-Path $env:LOCALAPPDATA 'Programs\bruno\Bruno.exe'),
    (Join-Path $env:ProgramFiles 'Bruno\Bruno.exe')
) | Where-Object { Test-Path $_ } | Select-Object -First 1
$postman = Join-Path $env:LOCALAPPDATA 'Postman\Postman.exe'
if ($bruno) { Add-Result 'Bruno / Postman' 'Optional' 'OK' $bruno 'section 11' }
elseif (Test-Path $postman) { Add-Result 'Bruno / Postman' 'Optional' 'OK' $postman 'section 11' }
else { Add-Result 'Bruno / Postman' 'Optional' 'MISSING' 'Swagger UI at /docs also works' 'section 11' }

# ---------------- Hardware summary ----------------
$ramGb = $null; $cpu = ''; $gpu = ''
try { $ramGb = [math]::Round((Get-CimInstance Win32_ComputerSystem -ErrorAction Stop).TotalPhysicalMemory / 1GB, 1) } catch {}
try { $cpu = (Get-CimInstance Win32_Processor -ErrorAction Stop | Select-Object -First 1).Name } catch {}
try { $gpu = ((Get-CimInstance Win32_VideoController -ErrorAction Stop).Name) -join '; ' } catch {}
$hasNvidia = Test-OnPath 'nvidia-smi'

Write-Host ''
Write-Host '=== Causeway Traffic Prediction: environment check ===' -ForegroundColor Cyan
$results | Select-Object Tool, Need, Status, Detail | Format-Table -AutoSize -Wrap | Out-String -Width 200 | Write-Host
Write-Host '* An emulator is optional only if you test on a physical Android phone instead.'
Write-Host "Not checked by this script: Android licences and the Flutter toolchain as a whole (run 'flutter doctor'),"
Write-Host "package versions inside .venv ('python -m pip check') and VS Code extensions. See $Guide."
Write-Host ''
Write-Host "Hardware: $cpu | RAM ${ramGb} GB | GPU: $gpu"
if ($hasNvidia) {
    Write-Host "NVIDIA GPU detected: CUDA builds of PyTorch are an option (see $Guide section 5)."
} else {
    Write-Host "No NVIDIA GPU detected: use the CPU-only PyTorch build (see $Guide section 5)."
}

$blocking = @($results | Where-Object { $_.Need -eq 'Compulsory' -and $_.Status -ne 'OK' })
$advisory = @($results | Where-Object { @('Recommended', 'Optional', 'Optional*') -contains $_.Need -and $_.Status -ne 'OK' })
Write-Host ''
if ($advisory.Count -gt 0) {
    Write-Host "$($advisory.Count) recommended or optional item(s) not installed (these do not fail the check):"
    $advisory | ForEach-Object { Write-Host "  - $($_.Tool): see $Guide $($_.Section)" }
    Write-Host ''
}
if ($blocking.Count -eq 0) {
    Write-Host 'All compulsory tools are ready. Phase 1 environment check PASSED.' -ForegroundColor Green
    Write-Host "Next: run 'flutter doctor', start the database and finish the checklist in $Guide (sections 12 and 15)."
    exit 0
} else {
    Write-Host "$($blocking.Count) compulsory item(s) still need attention:" -ForegroundColor Yellow
    $blocking | ForEach-Object { Write-Host "  - $($_.Tool): $($_.Status). $($_.Detail) -> $Guide $($_.Section)" -ForegroundColor Yellow }
    Write-Host "Follow $Guide, then run this script again."
    exit 1
}
