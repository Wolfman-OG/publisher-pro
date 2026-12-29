# Builds the Windows installer: dist\PublisherPro-Setup-<version>.exe
#
#   pwsh scripts/build.ps1 [-SkipTests] [-Release]
#
# Needs Python 3.12 (64-bit), Inno Setup 6 (installed with: choco install innosetup) and
# internet access (PyPI, the PostgreSQL and WinSW downloads). GitHub Actions runs this on
# every push (.github/workflows/release.yml, "windows" job).
param([switch]$SkipTests, [switch]$Release)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
$Version = (Select-String -Path pyproject.toml -Pattern '^version = "(.+)"').Matches[0].Groups[1].Value
Write-Host "Building Publisher Pro $Version for Windows"

# 1. A clean Python environment with the pinned libraries and PyInstaller
$Venv = Join-Path $Root ".venv-win"
if (-not (Test-Path "$Venv\Scripts\python.exe")) { python -m venv $Venv }
$Py = "$Venv\Scripts\python.exe"
& $Py -m pip install --quiet --upgrade pip
& $Py -m pip install --quiet -r requirements.txt "pyinstaller==6.22.3"
& $Py -m pip install --quiet --no-deps .
if ($LASTEXITCODE -ne 0) { throw "pip failed" }

# 2. Tests (the Windows job on GitHub runs them separately against its PostgreSQL)
if (-not $SkipTests) {
    & $Py -m pip install --quiet -r requirements-dev.txt
    & $Py -m pytest -q
    if ($LASTEXITCODE -ne 0) { throw "Tests failed" }
}

# 3. The two programs
foreach ($spec in "server", "client") {
    & $Py -m PyInstaller --noconfirm --log-level WARN --distpath dist\windows --workpath build\windows "installer\windows\$spec.spec"
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed for $spec" }
}
& dist\windows\server\publisher-pro-server.exe version
if ($LASTEXITCODE -ne 0) { throw "The server program doesn't start" }
Start-Process -Wait -FilePath dist\windows\client\PublisherPro.exe -ArgumentList "--self-test", "$Root\dist\client-self-test.txt"
$st = Get-Content dist\client-self-test.txt -Raw
Write-Host $st
if ($st -notmatch "(?m)^ok\s*$") { throw "The desktop app's self-test failed" }

# 4. PostgreSQL and WinSW, checked against installer/windows/redist.json
& pwsh -NoProfile -File scripts\fetch_redist.ps1 @(if ($Release) { "-Release" })
if ($LASTEXITCODE -ne 0) { throw "Downloading the redistributables failed" }

# 5. setup.exe
$Iscc = @("${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe") |
    Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $Iscc) { throw "Inno Setup 6 isn't installed (choco install innosetup)" }
& $Iscc /Q "/DAppVersion=$Version" installer\windows\setup.iss
if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed" }
Write-Host "Built dist\PublisherPro-Setup-$Version.exe"
