<#
.SYNOPSIS
    Restores a backup made by db_backup.ps1: by default into a scratch
    database (a safe test), or over the development database on request.

.DESCRIPTION
    DEFAULT: A SAFE TEST OF THE BACKUP
    Without -IntoDevelopment the dump is restored into a scratch database
    named causeway_traffic_restore_check. That database is dropped and created
    again on every run, and nothing else is touched. The script then prints
    the restored tables with their row counts, next to the counts in the
    development database as it is now, so you can see that the backup is
    usable. The scratch database is left in place so that you can look at it
    in pgAdmin; the last lines of the output show how to remove it.

    WITH -IntoDevelopment: REPLACES REAL DATA
    The dump is restored over the development database named by POSTGRES_DB
    in .env. Every table in the dump is dropped and created again from the
    dump, so rows added since the backup was taken are lost. You must type
    the database name at a prompt to confirm (-Force skips the prompt, for
    scripted use). The restore runs as ONE transaction: if any step fails,
    PostgreSQL undoes all of it and the database is left as it was.
    The test database and the demonstration database are refused as targets.

    The dump is copied into the container with "docker compose cp" and
    pg_restore reads it there. It is never piped through PowerShell: Windows
    PowerShell 5.1 would re-encode the binary file and corrupt it.

    The script needs no password. pg_restore runs inside the container and
    connects over the local socket, which the postgres image trusts. The role
    name and the development database name are read from .env (POSTGRES_USER
    and POSTGRES_DB). POSTGRES_PASSWORD is never used and never printed.

    Run it from the project root, with Docker Desktop running and the db
    service started (docker compose up -d db).

    Exit code 0 = the restore finished. Exit code 1 = it did not (or it was
    cancelled at the prompt); the reason is printed.

    Status: written without being run (Docker was not installed when this
    script was written). Its first run in Phase 2 is its first test.
    Guide: docs/phase2_database_guide.md

.PARAMETER DumpFile
    The backup file to restore, for example
    .\backups\causeway_traffic_20261112_093000.dump. It must be a
    custom-format dump (made with pg_dump -Fc, which db_backup.ps1 does).

.PARAMETER IntoDevelopment
    Restore over the development database instead of the scratch database.
    This replaces the current contents. Take a fresh backup first.

.PARAMETER Force
    With -IntoDevelopment: do not ask for confirmation. Without
    -IntoDevelopment it has no effect.

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\db_restore.ps1 -DumpFile .\backups\causeway_traffic_20261112_093000.dump

    Tests the backup: restores it into causeway_traffic_restore_check and
    prints the table and row counts.

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\db_restore.ps1 -DumpFile .\backups\causeway_traffic_20261112_093000.dump -IntoDevelopment

    Replaces the contents of the development database after you have typed
    its name at the prompt.
#>

[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$DumpFile,

    [switch]$IntoDevelopment,

    [switch]$Force
)

# StrictMode turns a mistyped variable name into an error instead of an empty
# value. 'Stop' turns every PowerShell error into one that ends the script, so
# a failed step can never be followed by the next one.
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$RepoRoot = Split-Path -Parent $PSScriptRoot
$EnvFile  = Join-Path $RepoRoot '.env'

# Fixed names (docs/architecture.md, section 5.1). They are written here, not
# read from .env, so that a wrong value in .env cannot get round the checks.
$ScratchDatabase  = 'causeway_traffic_restore_check'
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

function Get-TableRowCounts {
    # Returns an ordered list "table name -> number of rows" for every table
    # in the public schema of one database.
    param([Parameter(Mandatory = $true)][string]$TargetDatabase)

    $counts = New-Object System.Collections.Specialized.OrderedDictionary

    $listSql = "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public' AND table_type = 'BASE TABLE' ORDER BY table_name"
    $tables = @(Get-PsqlLines -TargetDatabase $TargetDatabase -Sql $listSql -What "list the tables of '$TargetDatabase'")

    # Every table gets an entry first, in alphabetical order, so the printed
    # list has a fixed order whatever order the counting query answers in.
    foreach ($table in $tables) { $counts[$table] = 'not counted' }

    # A table name is put into the counting query as it is, so only plain
    # lower-case names are counted. Every table of this project has one.
    $countable = @($tables | Where-Object { $_ -cmatch '^[a-z_][a-z0-9_]*$' })

    if ($countable.Count -gt 0) {
        # One query for all tables: SELECT 'users', count(*) FROM public.users
        # UNION ALL SELECT 'locations', count(*) FROM public.locations ...
        $parts = @($countable | ForEach-Object { "SELECT '$_', count(*) FROM public.$_" })
        $countSql = $parts -join ' UNION ALL '
        $rows = @(Get-PsqlLines -TargetDatabase $TargetDatabase -Sql $countSql -What "count the rows of '$TargetDatabase'")
        foreach ($row in $rows) {
            # Unaligned psql output separates the two columns with "|".
            $pair = @($row.Split('|'))
            if ($pair.Count -eq 2) { $counts[$pair[0]] = $pair[1] }
        }
    }

    return $counts
}

function Write-RowCountTable {
    # Prints the tables of the restored database with their row counts. When
    # a second list is given, its counts are printed next to them.
    param(
        [Parameter(Mandatory = $true)][System.Collections.Specialized.OrderedDictionary]$Restored,
        [Parameter(Mandatory = $true)][string]$RestoredTitle,
        [System.Collections.Specialized.OrderedDictionary]$Other = $null,
        [string]$OtherTitle = ''
    )

    $format = '    {0,-30} {1,18} {2,32}'
    # TrimEnd removes the padding of the last column when it is empty.
    Write-Host ($format -f 'Table', $RestoredTitle, $OtherTitle).TrimEnd()
    Write-Host ($format -f '-----', ('-' * $RestoredTitle.Length), ('-' * $OtherTitle.Length)).TrimEnd()
    foreach ($table in $Restored.Keys) {
        $otherValue = ''
        if ($null -ne $Other) {
            if ($Other.Contains($table)) { $otherValue = $Other[$table] } else { $otherValue = 'no such table' }
        }
        Write-Host ($format -f $table, $Restored[$table], $otherValue).TrimEnd()
    }
}

# ---------------------------------------------------------------------
# Main part
# ---------------------------------------------------------------------
$exitCode = 0

# The dump path is resolved first, while the current folder is still the one
# the script was started from.
$resolvedDump = Resolve-Path -LiteralPath $DumpFile -ErrorAction SilentlyContinue

# docker compose finds docker-compose.yml and .env in the current folder, so
# the script works from the project root whatever folder it was started in.
Push-Location -LiteralPath $RepoRoot
try {
    # --- The dump file ------------------------------------------------------
    if ($null -eq $resolvedDump) {
        throw "The dump file '$DumpFile' was not found."
    }
    $dumpPath = $resolvedDump.ProviderPath
    if (-not (Test-Path -LiteralPath $dumpPath -PathType Leaf)) {
        throw "'$dumpPath' is a folder, not a dump file."
    }

    # A custom-format dump always starts with the five letters PGDMP. A file
    # that does not is not such a dump: often it was made by redirecting
    # pg_dump through PowerShell, which corrupts it, or it is a plain SQL file.
    $stream = [System.IO.File]::OpenRead($dumpPath)
    try {
        $header = New-Object byte[] 5
        $read = $stream.Read($header, 0, 5)
    } finally {
        $stream.Dispose()
    }
    $magic = [System.Text.Encoding]::ASCII.GetString($header, 0, $read)
    if ($magic -cne 'PGDMP') {
        throw "'$dumpPath' is not a PostgreSQL custom-format dump (it does not start with PGDMP). Use a file written by scripts\db_backup.ps1."
    }

    # --- Settings -----------------------------------------------------------
    if (-not (Test-Path -LiteralPath $EnvFile)) {
        throw "There is no .env file in the project root. Create it first: if (-not (Test-Path .env)) { Copy-Item .env.example .env }   (README.md, Quick start, step 1)."
    }

    $DbUser      = Get-ComposeSetting -Name 'POSTGRES_USER'
    $DevDatabase = Get-ComposeSetting -Name 'POSTGRES_DB'
    Assert-SimpleName -Value $DbUser -What 'POSTGRES_USER in .env'
    Assert-SimpleName -Value $DevDatabase -What 'POSTGRES_DB in .env'

    # The scratch database is dropped on every run. If POSTGRES_DB ever named
    # it, this script would drop the development database.
    if ($DevDatabase -eq $ScratchDatabase) {
        throw "POSTGRES_DB in .env names '$ScratchDatabase', which this script drops and re-creates. POSTGRES_DB must name the development database (causeway_traffic)."
    }

    if ($IntoDevelopment) {
        if ($DevDatabase -eq $TestDatabaseName -or $DevDatabase -eq $DemoDatabaseName) {
            throw "POSTGRES_DB in .env names '$DevDatabase'. That is the test or the demonstration database, and a backup is never restored into either. POSTGRES_DB must name the development database (causeway_traffic)."
        }
        $target = $DevDatabase
    } else {
        $target = $ScratchDatabase
    }

    Assert-DockerReady
    Assert-DatabaseServiceUp

    # --- Confirmation before real data is replaced ---------------------------
    if ($IntoDevelopment -and -not $Force) {
        Write-Host ''
        Write-Host "WARNING: this REPLACES the contents of the development database '$DevDatabase'." -ForegroundColor Yellow
        Write-Host '  - Every table in the dump is dropped and created again from the dump.'
        Write-Host '  - Rows added since that backup was taken are lost.'
        Write-Host '  - Stop the API and the worker first, once they exist.'
        Write-Host '  - Take a fresh backup first (scripts\db_backup.ps1) if you have not just done so.'
        Write-Host "  Dump file: $dumpPath"
        Write-Host ''
        $answer = Read-Host "Type the database name ($DevDatabase) to go on, or anything else to cancel"
        if ($answer -cne $DevDatabase) {
            throw 'Cancelled at the prompt. Nothing was changed.'
        }
    }

    # --- Copy the dump in, restore, remove the copy ---------------------------
    $stamp         = Get-Date -Format 'yyyyMMdd_HHmmss'
    $containerFile = "/tmp/causeway_restore_$stamp.dump"

    try {
        Write-Host 'Copying the dump into the db container ...'
        Invoke-Compose -Arguments @('cp', (ConvertTo-ComposeLocalPath -FullPath $dumpPath), "db:$containerFile") -What 'copy the dump into the db container'

        if ($IntoDevelopment) {
            Write-Host "Restoring over the development database '$DevDatabase' ..."
            # --clean --if-exists     drop each object of the dump before it is
            #                         created again, without an error when it
            #                         is not there
            # --no-owner              the restoring role becomes the owner
            # --single-transaction    all or nothing: one failure undoes every
            #                         change, so the database is never left
            #                         half restored
            Invoke-Compose -Arguments @('exec', '-T', 'db', 'pg_restore', '-U', $DbUser, '-d', $DevDatabase,
                '--clean', '--if-exists', '--no-owner', '--single-transaction', $containerFile) -What "restore the dump into '$DevDatabase'"
        } else {
            Write-Host "Re-creating the scratch database '$ScratchDatabase' ..."
            # --force ends any connection still open to the old scratch
            # database (pgAdmin, for example), which would otherwise block the
            # drop. --maintenance-db names the database the tool connects to
            # while it drops or creates another one.
            Invoke-Compose -Arguments @('exec', '-T', 'db', 'dropdb', '-U', $DbUser, "--maintenance-db=$DevDatabase",
                '--if-exists', '--force', $ScratchDatabase) -What "drop the old scratch database '$ScratchDatabase'"
            # template0 is PostgreSQL's guaranteed-empty template, which is
            # what a restore should start from.
            Invoke-Compose -Arguments @('exec', '-T', 'db', 'createdb', '-U', $DbUser, "--maintenance-db=$DevDatabase",
                '-T', 'template0', $ScratchDatabase) -What "create the scratch database '$ScratchDatabase'"

            Write-Host "Restoring into '$ScratchDatabase' ..."
            # --exit-on-error stops at the first error instead of counting
            # errors and carrying on, so a damaged backup cannot look usable.
            Invoke-Compose -Arguments @('exec', '-T', 'db', 'pg_restore', '-U', $DbUser, '-d', $ScratchDatabase,
                '--no-owner', '--exit-on-error', $containerFile) -What "restore the dump into '$ScratchDatabase'"
        }
    } finally {
        Invoke-Compose -Arguments @('exec', '-T', 'db', 'rm', '-f', $containerFile) -What 'remove the temporary dump in the container' -IgnoreFailure
    }

    # --- Report -----------------------------------------------------------------
    $restoredCounts = Get-TableRowCounts -TargetDatabase $target
    if ($restoredCounts.Count -eq 0) {
        throw "The restore ended without an error, but '$target' contains no tables. The dump was probably taken before the migration created them."
    }

    Write-Host ''
    if ($IntoDevelopment) {
        Write-Host "Restore finished. Tables now in '$DevDatabase': $($restoredCounts.Count)"
        Write-RowCountTable -Restored $restoredCounts -RestoredTitle 'rows'
        Write-Host ''
        Write-Host 'Check which migration the restored database is at:  alembic -c backend\alembic.ini current'
    } else {
        $currentCounts = Get-TableRowCounts -TargetDatabase $DevDatabase
        Write-Host "Restore finished. Tables in the dump: $($restoredCounts.Count)"
        Write-Host '(After the Phase 2 migration the expected number is 20: the 19 project tables plus alembic_version.)'
        Write-RowCountTable -Restored $restoredCounts -RestoredTitle 'rows in the dump' -Other $currentCounts -OtherTitle "rows now in $DevDatabase"
        Write-Host ''
        Write-Host 'The two columns are equal when nothing was written since the backup was taken.'
        Write-Host 'A lower number on the left only means the backup is older than those rows.'
        Write-Host ''
        Write-Host "The development database was not touched. The scratch database '$ScratchDatabase' is kept"
        Write-Host 'so that you can look at it (in pgAdmin, right-click Databases and choose Refresh). Remove it with:'
        Write-Host "    docker compose exec db dropdb -U $DbUser $ScratchDatabase"
    }
} catch {
    Write-Host ''
    Write-Host "db_restore.ps1 stopped: $($_.Exception.Message)" -ForegroundColor Red
    $exitCode = 1
} finally {
    Pop-Location
}

exit $exitCode
