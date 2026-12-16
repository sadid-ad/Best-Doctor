param([switch]$LocalSQLite)
$ErrorActionPreference = 'Stop'
if ($LocalSQLite) { $env:LOCAL_SQLITE = '1' }
Push-Location $PSScriptRoot
try {
    $python = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
    $localPython = Join-Path $PSScriptRoot '.venv-local/Scripts/python.exe'
    if (Test-Path -LiteralPath $localPython) { $python = $localPython }
    if (-not (Test-Path -LiteralPath $python)) {
        throw 'Create the virtual environment and install requirements.txt as described in README.md.'
    }
    $cluster = Join-Path $PSScriptRoot '.pgdata'
    if ((Test-Path -LiteralPath $cluster) -and (Test-Path -LiteralPath '.env')) {
        $portSetting = Select-String -LiteralPath '.env' -Pattern '^PGPORT=55439$' -Quiet
        $hostSetting = Select-String -LiteralPath '.env' -Pattern '^PGHOST=127\.0\.0\.1$' -Quiet
        if ($portSetting -and $hostSetting -and $env:LOCAL_SQLITE -ne '1') {
            $version = (Get-Content -LiteralPath (Join-Path $cluster 'PG_VERSION')).Trim()
            $pgPath = Join-Path $env:ProgramFiles "PostgreSQL/$version/bin/pg_ctl.exe"
            if (-not (Test-Path -LiteralPath $pgPath)) {
                $pgPath = (Get-Command pg_ctl.exe -ErrorAction SilentlyContinue).Source
            }
            if (-not $pgPath -or ((& $pgPath --version) -notmatch ("\s" + [regex]::Escape($version) + "(\.|\s|$)"))) {
                throw "The existing cluster requires PostgreSQL $version. For an independent local database run .\start.ps1 -LocalSQLite."
            }
            & $pgPath -D $cluster status *> $null
            if ($LASTEXITCODE -ne 0) {
                & $pgPath -D $cluster -l (Join-Path $PSScriptRoot '.pglog') -o '-p 55439 -h 127.0.0.1' start
                if ($LASTEXITCODE -ne 0) { throw 'PostgreSQL startup failed. See .pglog.' }
            }
        }
    }
    & $python manage.py migrate
    if ($LASTEXITCODE -ne 0) { throw 'Database migration failed.' }
    & $python manage.py seed_sample_doctors
    if ($LASTEXITCODE -ne 0) { throw 'Sample doctor seeding failed.' }
    & $python manage.py ensure_admin
    if ($LASTEXITCODE -ne 0) { throw 'Admin initialization failed.' }
    & $python manage.py runserver 127.0.0.1:8000
} finally {
    Pop-Location
}
