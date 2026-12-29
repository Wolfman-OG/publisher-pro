# Downloads what setup.exe bundles besides Publisher Pro itself, and checks each file's
# SHA-256 against installer/windows/redist.json:
#   - PostgreSQL for Windows (the binaries zip from EDB), unpacked to redist\pgsql
#   - WinSW, which runs the API server as a Windows service, saved as redist\PublisherProAPI.exe
#
#   pwsh scripts/fetch_redist.ps1 [-Release]
#
# With -Release, a file whose hash isn't pinned in redist.json stops the build.
param([switch]$Release)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Redist = Join-Path $Root "redist"
$Pins = Get-Content (Join-Path $Root "installer\windows\redist.json") -Raw | ConvertFrom-Json
New-Item -ItemType Directory -Force -Path $Redist | Out-Null

function Get-Checked($Item, $Target) {
    if (-not (Test-Path $Target)) {
        Write-Host "Downloading $($Item.url)"
        Invoke-WebRequest -Uri $Item.url -OutFile "$Target.part" -UseBasicParsing
        Move-Item "$Target.part" $Target -Force
    }
    $hash = (Get-FileHash -Algorithm SHA256 $Target).Hash.ToLower()
    if ($Item.sha256) {
        if ($hash -ne $Item.sha256.ToLower()) {
            Remove-Item $Target -Force
            throw "$Target doesn't match its pinned SHA-256 (got $hash). Deleted it; nothing was built."
        }
        Write-Host "Checked $Target"
    } else {
        Write-Warning "$Target is not pinned yet. Its SHA-256 is: $hash"
        Write-Warning "Check it came from $($Item.source), then put it in installer/windows/redist.json."
        if ($Release) { throw "Release builds need every download pinned in installer/windows/redist.json." }
    }
}

# PostgreSQL
$zip = Join-Path $Redist "postgresql-$($Pins.postgresql.version)-windows-x64-binaries.zip"
Get-Checked $Pins.postgresql $zip
$pg = Join-Path $Redist "pgsql"
if (-not (Test-Path (Join-Path $pg "bin\postgres.exe"))) {
    if (Test-Path $pg) { Remove-Item $pg -Recurse -Force }
    Expand-Archive -Path $zip -DestinationPath $Redist -Force      # the zip holds a pgsql folder
    # Not needed to run the database: the admin GUI, docs, headers and symbols.
    foreach ($extra in "pgAdmin 4", "doc", "include", "symbols", "StackBuilder") {
        $p = Join-Path $pg $extra
        if (Test-Path $p) { Remove-Item $p -Recurse -Force }
    }
}
foreach ($exe in "postgres.exe", "initdb.exe", "pg_ctl.exe", "psql.exe", "pg_dump.exe", "pg_restore.exe", "createdb.exe") {
    if (-not (Test-Path (Join-Path $pg "bin\$exe"))) { throw "The PostgreSQL download has no bin\$exe" }
}

# WinSW
Get-Checked $Pins.winsw (Join-Path $Redist "PublisherProAPI.exe")
Write-Host "Redistributables ready in $Redist"
