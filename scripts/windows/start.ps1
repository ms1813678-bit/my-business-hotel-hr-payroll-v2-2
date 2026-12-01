param([int]$Port = 8000)
$ErrorActionPreference = "Stop"
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
Set-Location $ProjectRoot
$VenvPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $VenvPython)) { throw "Run scripts\windows\setup.ps1 first." }
if (-not (Test-Path ".env")) { throw ".env is missing. Run setup first." }
$Url = "http://127.0.0.1:$Port"
# Another program already on this port would answer the browser instead of this one: stop before starting anything.
$probe = New-Object System.Net.Sockets.TcpClient
try { $probe.Connect("127.0.0.1", $Port); $busy = $true } catch { $busy = $false } finally { $probe.Close() }
if ($busy) { throw "Port $Port is already in use by another program. Nothing was started." }
Write-Host "Starting locally at $Url"
Write-Host "Keep this window open. Press Ctrl+C to stop."
# Open the browser only once the server answers (any HTTP answer counts), not before it is up.
$null = Start-Job -ArgumentList $Url -ScriptBlock {
    param($Target)
    for ($i = 0; $i -lt 90; $i++) {
        try { $null = Invoke-WebRequest -Uri $Target -UseBasicParsing -TimeoutSec 2; break }
        catch { if ($_.Exception.Response) { break } }
        Start-Sleep -Seconds 1
    }
    Start-Process $Target
}
& $VenvPython -m uvicorn app.main:app --host 127.0.0.1 --port $Port
exit $LASTEXITCODE
