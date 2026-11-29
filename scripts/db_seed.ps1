<#
.SYNOPSIS
    Loads the reference data (database\seed.sql) into a project database.

.DESCRIPTION
    Copies database\seed.sql into the running "db" container and runs it there
    with psql. The file inserts the 4 checkpoints (table locations) and the
    6 LTA cameras (table cameras), and nothing else. It is idempotent: it can
    be run any number of times and the second run changes nothing.

    The tables must exist first. They are created by the Alembic migration:
        alembic -c backend\alembic.ini upgrade head

    The script needs no password. psql runs INSIDE the container and connects
    over the local socket, which the postgres image trusts. The role name and
    the development database name are read from .env (POSTGRES_USER and
    POSTGRES_DB). POSTGRES_PASSWORD is never used and never printed.

    Run it from the project root, with Docker Desktop running and the db
    service started (docker compose up -d db).

    Exit code 0 = the seed ran. Exit code 1 = it did not; the reason is printed.

    Status: written without being run (Docker was not installed when this
    script was written). Its first run in Phase 2 is its first test.
    Guide: docs/phase2_database_guide.md

.PARAMETER Database
    The database to seed. Default: the development database named by
    POSTGRES_DB in .env (causeway_traffic). Give another name to seed, for
    example, the test database. The tables must already exist there.

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\db_seed.ps1

    Seeds the development database.

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\db_seed.ps1 -Database causeway_traffic_test

    Seeds the test database (only useful when its tables exist).
#>

[CmdletBinding()]
param(
    [string]$Database = ''
)

# StrictMode turns a mistyped variable name into an error instead of an empty
# value. 'Stop' turns every PowerShell error into one that ends the script, so
# a failed step can never be followed by the next one.
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$RepoRoot      = Split-Path -Parent $PSScriptRoot
$EnvFile       = Join-Path $RepoRoot '.env'
$SeedFile      = Join-Path $RepoRoot 'database\seed.sql'
$ContainerSeed = '/tmp/causeway_seed.sql'    # temporary copy inside the container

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
    # Role and database names are placed inside commands and SQL text below.
    # Allowing only letters, digits and underscores means a name can never be
    # read as part of a command.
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

function Get-PsqlLines {
    # Runs one SQL statement with psql inside the container and returns the
    # result as plain lines (no header, no borders).
    #   -X  do not read a psqlrc start-up file      -A  unaligned output
    #   -t  rows only                               -T  (docker) no terminal
    # The SQL text must not contain a double quote: PowerShell 5.1 does not
    # pass double quotes inside an argument to a program correctly.
    param(
        [Parameter(Mandatory = $true)][string]$TargetDatabase,
        [Parameter(Mandatory = $true)][string]$Sql,
        [Parameter(Mandatory = $true)][string]$What
    )

    $arguments = @('exec', '-T', 'db', 'psql', '-X', '-A', '-t', '-v', 'ON_ERROR_STOP=1',
        '-U', $DbUser, '-d', $TargetDatabase, '-c', $Sql)
    $lines = @(Invoke-Compose -Arguments $arguments -What $What)
    return @($lines | ForEach-Object { "$_".Trim() } | Where-Object { $_ })
}

function Get-PsqlValue {
    # The first line of a query result, or an empty string when there is none.
    param(
        [Parameter(Mandatory = $true)][string]$TargetDatabase,
        [Parameter(Mandatory = $true)][string]$Sql,
        [Parameter(Mandatory = $true)][string]$What
    )

    $lines = @(Get-PsqlLines -TargetDatabase $TargetDatabase -Sql $Sql -What $What)
    if ($lines.Count -lt 1) { return '' }
    return $lines[0]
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

    if (-not $Database) { $Database = $DevDatabase }
    Assert-SimpleName -Value $Database -What 'The -Database value'

    # --- The seed file itself -------------------------------------------
    if (-not (Test-Path -LiteralPath $SeedFile)) {
        throw 'database\seed.sql was not found in the project.'
    }
    # seed.sql must be plain ASCII. A byte above 127 means the file was saved
    # as UTF-16 or with a byte order mark (PowerShell redirection does both),
    # and PostgreSQL would then report a confusing syntax error at line 1.
    $seedBytes = [System.IO.File]::ReadAllBytes($SeedFile)
    if ($seedBytes.Length -eq 0) {
        throw 'database\seed.sql is empty.'
    }
    foreach ($byte in $seedBytes) {
        if ($byte -gt 127) {
            throw 'database\seed.sql contains a character that is not plain ASCII (often a byte order mark, or the file was saved as UTF-16). Save it as UTF-8 without BOM; see the common errors table in docs/phase2_database_guide.md.'
        }
    }

    # --- Docker and the database ----------------------------------------
    Assert-DockerReady
    Assert-DatabaseServiceUp

    $existsSql = "SELECT 1 FROM pg_database WHERE datname = '$Database'"
    $found = Get-PsqlValue -TargetDatabase $DevDatabase -Sql $existsSql -What 'look up the database'
    if ($found -ne '1') {
        throw "The database '$Database' does not exist on this server. The test database is created by database\init.sql on the first start; if it is missing, run: docker compose exec db createdb -U $DbUser $Database"
    }

    $tablesSql = "SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public' AND table_name IN ('locations', 'cameras')"
    $hasTables = Get-PsqlValue -TargetDatabase $Database -Sql $tablesSql -What 'check that the tables exist'
    if ($hasTables -ne '2') {
        throw "The tables locations and cameras do not exist in '$Database' yet. Create the tables first with: alembic -c backend\alembic.ini upgrade head   (docs/phase2_database_guide.md)."
    }

    # --- Copy the file in, run it, remove the copy ------------------------
    # The file is copied into the container and psql reads it there. Piping
    # the file content through PowerShell 5.1 instead would re-encode it.
    Write-Host "Seeding the database '$Database' as role '$DbUser' ..."
    try {
        Invoke-Compose -Arguments @('cp', '.\database\seed.sql', "db:$ContainerSeed") -What 'copy seed.sql into the db container'

        # ON_ERROR_STOP=1 makes psql stop at the first failing statement and
        # report a non-zero exit code, instead of carrying on.
        Invoke-Compose -Arguments @('exec', '-T', 'db', 'psql', '-X', '-v', 'ON_ERROR_STOP=1',
            '-U', $DbUser, '-d', $Database, '-f', $ContainerSeed) -What "run seed.sql against '$Database'" |
            ForEach-Object { Write-Host "    $_" }
    } finally {
        Invoke-Compose -Arguments @('exec', '-T', 'db', 'rm', '-f', $ContainerSeed) -What 'remove the temporary copy of seed.sql' -IgnoreFailure
    }

    # --- Report -----------------------------------------------------------
    $locations = Get-PsqlValue -TargetDatabase $Database -What 'count the locations' -Sql 'SELECT count(*) FROM locations'
    $paired    = Get-PsqlValue -TargetDatabase $Database -What 'count the pairings' -Sql 'SELECT count(*) FROM locations WHERE paired_location_id IS NOT NULL'
    $cameras   = Get-PsqlValue -TargetDatabase $Database -What 'count the cameras' -Sql 'SELECT count(*) FROM cameras'

    Write-Host ''
    Write-Host "Rows now in '$Database':"
    Write-Host "    locations                  $locations   (expected 4)"
    Write-Host "    locations with a pairing   $paired   (expected 4)"
    Write-Host "    cameras                    $cameras   (expected 6)"
    if ($locations -ne '4' -or $paired -ne '4' -or $cameras -ne '6') {
        Write-Host 'WARNING: a count differs from the seed data. Look at the rows before going on.' -ForegroundColor Yellow
    }
    Write-Host ''
    Write-Host 'Seed finished. A first run prints INSERT 0 4, UPDATE 4 and INSERT 0 6 above; a repeated run prints INSERT 0 0, UPDATE 0 and INSERT 0 0.'
} catch {
    Write-Host ''
    Write-Host "db_seed.ps1 stopped: $($_.Exception.Message)" -ForegroundColor Red
    $exitCode = 1
} finally {
    Pop-Location
}

exit $exitCode
