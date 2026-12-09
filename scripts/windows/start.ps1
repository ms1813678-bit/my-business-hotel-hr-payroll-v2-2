$ErrorActionPreference = "Stop"
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
Set-Location $ProjectRoot
$VenvPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $VenvPython)) { throw "Run scripts\windows\setup.ps1 first." }
if (-not (Test-Path ".env")) { throw ".env is missing. Run setup first." }
$AppUrl = "http://127.0.0.1:8000"
$WaitSeconds = 60

function Test-AppHealthy {
    try {
        $reply = Invoke-WebRequest -Uri ($AppUrl + "/health") -UseBasicParsing -TimeoutSec 2
        return ($reply.StatusCode -eq 200)
    } catch {
        return $false
    }
}

# A second start while the program runs stops here, before anything is opened or started.
if (Test-AppHealthy) {
    Write-Host "The program is already running at $AppUrl. Run scripts\windows\stop.ps1 first if you want to restart it."
    exit 1
}
if (@(Get-NetTCPConnection -State Listen -LocalPort 8000 -ErrorAction SilentlyContinue).Count -gt 0) {
    Write-Host "Port 8000 is already in use by another program, so the program cannot start. Run scripts\windows\stop.ps1 first."
    exit 1
}

# A database older than this code answers some pages and fails others, so the program must not start on it. The
# check prints one sentence in Arabic and the launcher stops here, before any window is opened.
& $VenvPython -m app.schema_version
if ($LASTEXITCODE -ne 0) {
    Write-Host "The program was not started: the database needs an upgrade." -ForegroundColor Yellow
    exit 1
}

Write-Host "Starting locally at $AppUrl"
Write-Host "Keep this window open. Press Ctrl+C to stop."
$server = Start-Process -FilePath $VenvPython -ArgumentList "-m uvicorn app.main:app --host 127.0.0.1 --port 8000" -NoNewWindow -PassThru
$null = $server.Handle
$varDir = Join-Path $ProjectRoot "var"
if (-not (Test-Path -LiteralPath $varDir)) { New-Item -ItemType Directory -Path $varDir | Out-Null }
$pidFile = Join-Path $varDir "start.pid"
Set-Content -LiteralPath $pidFile -Value ([string]$server.Id) -Encoding ascii

# The browser opens only after the server answers its health check, never before.
$deadline = (Get-Date).AddSeconds($WaitSeconds)
$healthy = $false
while ((Get-Date) -lt $deadline -and -not $server.HasExited) {
    if (Test-AppHealthy) { $healthy = $true; break }
    Start-Sleep -Milliseconds 500
}
if ($healthy) {
    Start-Process $AppUrl
    $server.WaitForExit()
} elseif (-not $server.HasExited) {
    Write-Host "The program did not become ready within $WaitSeconds seconds. Stopping it. Check the messages above."
    Stop-Process -Id $server.Id -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $pidFile -Force -ErrorAction SilentlyContinue
    exit 1
} else {
    Write-Host "The program stopped before it was ready. Check the messages above."
}
$code = $server.ExitCode
Remove-Item -LiteralPath $pidFile -Force -ErrorAction SilentlyContinue
if ($null -eq $code) { $code = 1 }
exit $code
