<#
.SYNOPSIS
    Backs up the development database to one file in the backups folder.

.DESCRIPTION
    Runs pg_dump inside the running "db" container and copies the result to
        backups\<database>_<yyyyMMdd_HHmmss>.dump
    (for the default database: backups\causeway_traffic_20261112_093000.dump).
    The dump is in PostgreSQL's custom format: compressed, and restored with
    pg_restore (scripts\db_restore.ps1).

    The dump is written to a file INSIDE the container and then copied out
    with "docker compose cp". It is never piped or redirected through
    PowerShell: Windows PowerShell 5.1 treats the output of a program as text
    and re-encodes it, which silently corrupts a binary dump.

    The script needs no password. pg_dump runs inside the container and
    connects over the local socket, which the postgres image trusts. The role
    name and the database name are read from .env (POSTGRES_USER and
    POSTGRES_DB). POSTGRES_PASSWORD is never used and never printed.

    What a backup contains: every table and row of the development database,
    including user accounts. Keep the file off public storage. The backups
    folder and *.dump files are ignored by Git. Camera images are files in
    backend\storage, not rows, so they are NOT in the backup.

    The test database and the demonstration database are never backed up:
    both are disposable and are rebuilt by their own tools.

    Run it from the project root, with Docker Desktop running and the db
    service started (docker compose up -d db).

    Exit code 0 = the backup file was written. Exit code 1 = it was not; the
    reason is printed.

    Status: written without being run (Docker was not installed when this
    script was written). Its first run in Phase 2 is its first test. A backup
    is proven only by restoring it: run scripts\db_restore.ps1 on the file.
    Guide: docs/phase2_database_guide.md

.PARAMETER OutputDirectory
    Folder the dump is written to. Default: backups (in the project root).
    A relative path is taken from the project root. The folder is created
    when it does not exist.

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\db_backup.ps1

    Writes backups\causeway_traffic_<date>_<time>.dump.
#>

[CmdletBinding()]
param(
    [string]$OutputDirectory = 'backups'
)

# StrictMode turns a mistyped variable name into an error instead of an empty
# value. 'Stop' turns every PowerShell error into one that ends the script, so
# a failed step can never be followed by the next one.
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$RepoRoot = Split-Path -Parent $PSScriptRoot
$EnvFile  = Join-Path $RepoRoot '.env'

# The two fixed names that must never be backed up (docs/architecture.md,
# section 5.1). They are written here, not read from .env, so that a wrong
# value in .env cannot get round the check.
$TestDatabaseName = 'causeway_traffic_test'
$DemoDatabaseName = 'causeway_traffic_demo'

# ---------------------------------------------------------------------
# Helper functions. The three database scripts (db_seed, db_backup and
# db_restore) each carry their own copy, so that every script is one file
# that can be read from top to bottom.
# ---------------------------------------------------------------------

function Get-ComposeSetting {
    # Returns one variable the way Docker Compose sees it: a variable set in
    # this PowerShell session wins over the line in .env. Only the line with
    # the requested name is used, so the password line is never returned.
    param([Parameter(Mandatory = $true)][string]$Name)

    $fromSession = [Environment]::GetEnvironmentVariable($Name)
    if ($fromSession) { return $fromSession.Trim() }

    $value = ''
    foreach ($line in [System.IO.File]::ReadAllLines($EnvFile)) {
        if ($line -match ('^\s*' + [regex]::Escape($Name) + '\s*=(.*)$')) {
            $value = $Matches[1].Trim().Trim('"').Trim("'")
        }
    }
    return $value
}

function Assert-SimpleName {
    # Role and database names are placed inside commands below. Allowing only
    # letters, digits and underscores means a name can never be read as part
    # of a command.
    param([string]$Value, [Parameter(Mandatory = $true)][string]$What)

    if ($Value -notmatch '^[A-Za-z_][A-Za-z0-9_]{0,62}$') {
        throw "$What is empty or is not a simple name. Use letters, digits and underscores only, starting with a letter or an underscore."
    }
}

function Invoke-Compose {
    # Runs "docker compose <arguments>" from the project root and stops the
    # script when the command reports a failure. Text the command prints is
    # passed on to the caller.
    param(
        [Parameter(Mandatory = $true)][string[]]$Arguments,
        [Parameter(Mandatory = $true)][string]$What,
        [switch]$IgnoreFailure
    )

    # docker writes progress messages to its error stream even when all is
    # well. Under 'Stop' some PowerShell 5.1 hosts (the ISE, for example) would
    # treat such a message as a failure. Inside this function only, messages
    # are let through; success is judged by the exit code, which is reliable.
    $ErrorActionPreference = 'Continue'
    & docker compose @Arguments
    $code = $LASTEXITCODE

    if ($code -ne 0 -and -not $IgnoreFailure) {
        throw "Could not $What. 'docker compose $($Arguments[0])' ended with exit code $code; its own message is printed above."
    }
}

function Assert-DockerReady {
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        throw "The 'docker' command was not found. Install Docker Desktop (docs/setup_windows.md, section 6) and open a new terminal."
    }

    # cmd runs this one command so that its long output and its error text can
    # both be thrown away. Only the exit code is of interest here.
    cmd /c "docker info >nul 2>&1"
    if ($LASTEXITCODE -ne 0) {
        throw 'Docker is installed but its engine is not running. Start Docker Desktop, wait until it reports that the engine is running, then run this script again.'
    }
}

function Assert-DatabaseServiceUp {
    # pg_isready asks the PostgreSQL server inside the container whether it
    # accepts connections. It fails when the container is not running and
    # also while the server is still starting.
    Invoke-Compose -Arguments @('exec', '-T', 'db', 'pg_isready', '-q', '-U', $DbUser, '-d', $DevDatabase) -What 'reach PostgreSQL' -IgnoreFailure
    if ($LASTEXITCODE -ne 0) {
        throw "The db service is not running, or PostgreSQL inside it is not accepting connections yet. Start it with 'docker compose up -d db', repeat 'docker compose ps' until the db row shows 'healthy', then run this script again."
    }
}

function ConvertTo-ComposeLocalPath {
    # "docker compose cp" tells a container path from a Windows path by the
    # colon in "db:/tmp/file". A path written from the project root
    # (.\backups\file.dump) has no colon and cannot be misread, so a file
    # inside the project is always passed in that form. A file elsewhere is
    # passed with its full path.
    param([Parameter(Mandatory = $true)][string]$FullPath)

    $rootPrefix = $RepoRoot.TrimEnd('\') + '\'
    if ($FullPath.StartsWith($rootPrefix, [System.StringComparison]::OrdinalIgnoreCase)) {
        return '.\' + $FullPath.Substring($rootPrefix.Length)
    }
    return $FullPath
}

# ---------------------------------------------------------------------
# Main part
# ---------------------------------------------------------------------
$exitCode = 0

# docker compose finds docker-compose.yml and .env in the current folder, so
# the script works from the project root whatever folder it was started in.
Push-Location -LiteralPath $RepoRoot
try {
    if (-not (Test-Path -LiteralPath $EnvFile)) {
        throw "There is no .env file in the project root. Create it first: if (-not (Test-Path .env)) { Copy-Item .env.example .env }   (README.md, Quick start, step 1)."
    }

    $DbUser      = Get-ComposeSetting -Name 'POSTGRES_USER'
    $DevDatabase = Get-ComposeSetting -Name 'POSTGRES_DB'
    Assert-SimpleName -Value $DbUser -What 'POSTGRES_USER in .env'
    Assert-SimpleName -Value $DevDatabase -What 'POSTGRES_DB in .env'

    if ($DevDatabase -eq $TestDatabaseName -or $DevDatabase -eq $DemoDatabaseName) {
        throw "POSTGRES_DB in .env names '$DevDatabase'. That is the test or the demonstration database, which is never backed up. POSTGRES_DB must name the development database (causeway_traffic)."
    }

    Assert-DockerReady
    Assert-DatabaseServiceUp

    # --- Where the dump goes ----------------------------------------------
    if ([System.IO.Path]::IsPathRooted($OutputDirectory)) {
        $targetDirectory = $OutputDirectory
    } else {
        $targetDirectory = Join-Path $RepoRoot $OutputDirectory
    }
    # -Force here means "no error when the folder already exists". It does
    # not delete or overwrite anything.
    New-Item -ItemType Directory -Force -Path $targetDirectory | Out-Null
    $targetDirectory = (Resolve-Path -LiteralPath $targetDirectory).ProviderPath

    $stamp         = Get-Date -Format 'yyyyMMdd_HHmmss'
    $fileName      = "${DevDatabase}_$stamp.dump"
    $hostFile      = Join-Path $targetDirectory $fileName
    $containerFile = "/tmp/causeway_backup_$stamp.dump"

    if (Test-Path -LiteralPath $hostFile) {
        throw "The file $hostFile already exists. Wait one second and run the script again."
    }

    # --- Dump inside the container, copy out, remove the temporary file ----
    Write-Host "Backing up the database '$DevDatabase' as role '$DbUser' ..."
    $containerSize = ''
    try {
        # -Fc = custom format (compressed, restorable with pg_restore).
        # -f  = write to this file inside the container, not to the screen.
        Invoke-Compose -Arguments @('exec', '-T', 'db', 'pg_dump', '-U', $DbUser, '-d', $DevDatabase,
            '-Fc', '-f', $containerFile) -What "dump the database '$DevDatabase'"

        # The size inside the container is noted so that the copy on Windows
        # can be compared with it below.
        $sizeLines = @(Invoke-Compose -Arguments @('exec', '-T', 'db', 'stat', '-c', '%s', $containerFile) -What 'read the size of the dump')
        if ($sizeLines.Count -gt 0) { $containerSize = "$($sizeLines[0])".Trim() }

        Invoke-Compose -Arguments @('cp', "db:$containerFile", (ConvertTo-ComposeLocalPath -FullPath $hostFile)) -What 'copy the dump out of the db container'
    } finally {
        Invoke-Compose -Arguments @('exec', '-T', 'db', 'rm', '-f', $containerFile) -What 'remove the temporary dump in the container' -IgnoreFailure
    }

    # --- Check the copy ------------------------------------------------------
    if (-not (Test-Path -LiteralPath $hostFile)) {
        throw "docker compose cp reported success, but $hostFile does not exist."
    }
    $item = Get-Item -LiteralPath $hostFile
    if ($item.Length -eq 0) {
        throw "The backup file $hostFile is empty. Delete it and run the script again."
    }
    [int64]$expectedSize = 0
    if ([int64]::TryParse($containerSize, [ref]$expectedSize) -and $expectedSize -ne $item.Length) {
        throw "The backup file $hostFile has $($item.Length) bytes, but the dump inside the container had $expectedSize. The copy is incomplete. Delete the file and run the script again."
    }

    $sizeText = '{0:N0} bytes ({1:N1} KB)' -f $item.Length, ($item.Length / 1KB)
    Write-Host ''
    Write-Host 'Backup written.'
    Write-Host "    File: $($item.FullName)"
    Write-Host "    Size: $sizeText"
    Write-Host ''
    Write-Host 'A backup is proven only by a restore. Test this file without touching real data:'
    Write-Host "    powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\db_restore.ps1 -DumpFile `"$($item.FullName)`""
} catch {
    Write-Host ''
    Write-Host "db_backup.ps1 stopped: $($_.Exception.Message)" -ForegroundColor Red
    $exitCode = 1
} finally {
    Pop-Location
}

exit $exitCode
