# Installs the built setup.exe silently, checks Publisher Pro works, upgrades over itself,
# then uninstalls and checks everything is gone. Run on a throw-away Windows machine
# (GitHub's Windows runner does this on every push).
#
#   pwsh scripts/smoke_test_windows.ps1 dist\PublisherPro-Setup-0.24.0.exe
param([Parameter(Mandatory)][string]$Setup)
$ErrorActionPreference = "Stop"
$App = "$env:ProgramFiles\Publisher Pro"
$Data = "$env:ProgramData\Publisher Pro"

function Wait-Health {
    for ($i = 0; $i -lt 60; $i++) {
        try { return Invoke-RestMethod -Uri http://127.0.0.1:8765/api/health -TimeoutSec 5 } catch { Start-Sleep 2 }
    }
    Get-Content "$Data\logs\*" -ErrorAction SilentlyContinue | Select-Object -Last 80
    throw "The Publisher Pro service didn't answer"
}

function Show-SetupLogs {
    # This is a throw-away machine: open up the logs, and keep a copy for the run's artifacts.
    takeown /F "$Data\logs" /R /D Y | Out-Null
    icacls "$Data\logs" /reset /T /C /Q | Out-Host
    New-Item -ItemType Directory -Force dist\logs | Out-Null
    Copy-Item "$Data\logs\*", "$env:TEMP\pp-install.log" dist\logs -ErrorAction Continue
    Get-Content "$Data\logs\setup.log" -ErrorAction SilentlyContinue | Select-Object -Last 80
    Get-Content "$env:TEMP\pp-install.log" -ErrorAction SilentlyContinue | Select-Object -Last 60
}

# Runs setup.exe, giving up after 10 minutes. Returns its exit code.
function Invoke-Setup([string[]]$SetupArgs) {
    $p = Start-Process -PassThru -FilePath $Setup -ArgumentList $SetupArgs
    $null = $p.Handle   # without this, ExitCode can be empty
    if (-not $p.WaitForExit(600000)) {
        Show-SetupLogs
        taskkill /T /F /PID $p.Id | Out-Null
        throw "setup.exe didn't finish within 10 minutes"
    }
    return $p.ExitCode
}

Write-Host "1. Install"
$code = Invoke-Setup "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/LOG=$env:TEMP\pp-install.log"
if ($code -ne 0) { Show-SetupLogs; throw "setup.exe failed ($code)" }
Get-Content "$Data\logs\setup.log" -ErrorAction SilentlyContinue | Select-Object -Last 20
$h = Wait-Health
Write-Host "Health: $($h | ConvertTo-Json -Compress)"
if ($h.database -ne "ok") { throw "The database isn't connected" }
foreach ($svc in "PublisherProDB", "PublisherProAPI") {
    if ((Get-Service $svc).Status -ne "Running") { throw "$svc isn't running" }
}

Write-Host "2. First-run setup, a sale, a backup"
$firstRun = @{ company = @{ name = "Smoke Test Ltd"; country = "JM" }; admin = @{ username = "admin"; full_name = "Admin"; password = "Smoke-Test-8488" } } | ConvertTo-Json -Depth 4
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8765/api/setup -ContentType application/json -Body $firstRun | Out-Null
$tok = (Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8765/api/auth/login -ContentType application/json -Body '{"username":"admin","password":"Smoke-Test-8488"}').token
$H = @{ Authorization = "Bearer $tok" }
$cust = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8765/api/customers -Headers $H -ContentType application/json -Body '{"name":"Half Moon Resort"}'
# The inner brackets make PowerShell filter the list item by item.
$std = ((Invoke-RestMethod -Uri http://127.0.0.1:8765/api/tax-codes -Headers $H) | Where-Object { $_.code -eq "S" }).id
$inv = @{ customer_id = $cust.id; invoice_date = (Get-Date -Format yyyy-MM-dd); lines = @(@{ description = "Tiles"; quantity = "2"; unit_price = "1000"; tax_code_id = $std }) } | ConvertTo-Json -Depth 4
$invoice = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8765/api/invoices -Headers $H -ContentType application/json -Body $inv
Invoke-WebRequest -Uri "http://127.0.0.1:8765/api/invoices/$($invoice.id)/pdf" -Headers $H -OutFile "$env:TEMP\inv.pdf"
if ((Get-Content "$env:TEMP\inv.pdf" -TotalCount 1) -notmatch "^%PDF") { throw "The invoice PDF is wrong" }
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8765/api/backups -Headers $H | Out-Null
if (-not (Get-ChildItem "$Data\backups\manual-*.dump")) { throw "No backup file" }

Write-Host "3. The desktop app starts"
Start-Process -Wait -FilePath "$App\client\PublisherPro.exe" -ArgumentList "--self-test", "$env:TEMP\pp-self-test.txt"
Get-Content "$env:TEMP\pp-self-test.txt"
if ((Get-Content "$env:TEMP\pp-self-test.txt" -Raw) -notmatch "(?m)^ok\s*$") { throw "The desktop app's self-test failed" }

Write-Host "4. Install again over itself (an upgrade): the data stays"
$code = Invoke-Setup "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"
if ($code -ne 0) { Show-SetupLogs; throw "Reinstalling failed ($code)" }
Wait-Health | Out-Null
$tok = (Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8765/api/auth/login -ContentType application/json -Body '{"username":"admin","password":"Smoke-Test-8488"}').token
$n = (Invoke-RestMethod -Uri http://127.0.0.1:8765/api/invoices -Headers @{ Authorization = "Bearer $tok" }).Count
if ($n -ne 1) { throw "After reinstalling there are $n invoices, not 1" }

Write-Host "5. The password reset command"
Set-Content -Path "$env:TEMP\pp-pw.txt" -Value "Another-Pass-8488" -NoNewline
& "$App\server\publisher-pro-server.exe" reset-password admin main --password-file "$env:TEMP\pp-pw.txt"
if ($LASTEXITCODE -ne 0) { throw "reset-password failed" }
if (Test-Path "$env:TEMP\pp-pw.txt") { throw "The password file wasn't deleted" }
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8765/api/auth/login -ContentType application/json -Body '{"username":"admin","password":"Another-Pass-8488"}' | Out-Null

Write-Host "6. Uninstall: everything goes except the backups"
$p = Start-Process -Wait -PassThru -FilePath "$App\unins000.exe" -ArgumentList "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"
# Windows can take a while to finish removing a stopped service.
for ($i = 0; $i -lt 30 -and (Get-Service "PublisherProDB", "PublisherProAPI" -ErrorAction SilentlyContinue); $i++) { Start-Sleep 2 }
foreach ($svc in "PublisherProDB", "PublisherProAPI") {
    if (Get-Service $svc -ErrorAction SilentlyContinue) {
        Get-Content "$env:TEMP\publisher-pro-uninstall.log" -ErrorAction SilentlyContinue | Select-Object -Last 60
        sc.exe queryex $svc
        throw "The $svc service is still there"
    }
}
$left = @(Get-ChildItem $Data -ErrorAction SilentlyContinue | Where-Object { $_.Name -ne "backups" })
if ($left.Count) { $left; throw "Only the backups should be left in $Data" }
if (-not (Get-ChildItem -Recurse -File "$Data\backups" -ErrorAction SilentlyContinue)) { throw "The backups are gone" }
if (Test-Path "$App\server") { throw "$App is still there" }
Write-Host "Windows smoke test passed"
