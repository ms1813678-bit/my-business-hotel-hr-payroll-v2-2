# Stops the running M.Y. Business Hotel HR program. Changes no data.
# Writer proposal (not confirmed by Mo): close the program window first, which ends the program by itself and
# lets a running request finish, wait up to $WaitSeconds for that, and only then force-stop what is left.
# The window is the Edge/Chrome process started with this install's own profile folder (var\window-profile),
# so the person's normal browser windows are never touched. With no program window (browser fallback) there is
# no graceful path, so the program is stopped at once.
param([int]$WaitSeconds = 20)
$ErrorActionPreference = "Stop"
$root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$profileDir = Join-Path $root "var\window-profile"
$ord = [System.StringComparison]::OrdinalIgnoreCase
# Plain string checks only (no -like): [ and ] in a folder name are not wildcards here.
# Only this install's program: pythonw.exe with app.launcher on its command line AND either
#  - its process id is the one the program wrote to var\launcher.pid (reliable: a program started with "-m app.launcher"
#    from this folder has no folder in its command line and may run a Python that lives elsewhere), or
#  - it was started from this install root (its own path, or the root on its command line; a Windows venv starts the
#    base Python as a child, which is why the venv parent is found this way).
$recorded = 0
$pidFile = Join-Path $root "var\launcher.pid"
if (Test-Path -LiteralPath $pidFile) {
    $text = [string](Get-Content -LiteralPath $pidFile -Raw -ErrorAction SilentlyContinue)
    [void][int]::TryParse($text.Trim(), [ref]$recorded)
}
$launchers = @(Get-CimInstance Win32_Process -Filter "Name = 'pythonw.exe'" |
    Where-Object { $_.ProcessId -ne $PID -and $_.CommandLine -and $_.CommandLine.IndexOf("app.launcher", $ord) -ge 0 -and
        (($recorded -gt 0 -and $_.ProcessId -eq $recorded) -or
         ($_.ExecutablePath -and $_.ExecutablePath.StartsWith($root + "\", $ord)) -or
         $_.CommandLine.IndexOf($root + "\", $ord) -ge 0) })
$wins = @(Get-CimInstance Win32_Process |
    Where-Object { ($_.Name -eq "msedge.exe" -or $_.Name -eq "chrome.exe") -and $_.CommandLine -and
        $_.CommandLine.IndexOf("--user-data-dir=" + $profileDir, $ord) -ge 0 })
$closed = $false
foreach ($w in $wins) {
    $p = Get-Process -Id $w.ProcessId -ErrorAction SilentlyContinue
    if ($p -and $p.MainWindowHandle -ne 0) { if ($p.CloseMainWindow()) { $closed = $true } }
}
if ($closed) {
    $deadline = (Get-Date).AddSeconds($WaitSeconds)
    while ((Get-Date) -lt $deadline -and @($launchers | Where-Object { Get-Process -Id $_.ProcessId -ErrorAction SilentlyContinue }).Count -gt 0) {
        Start-Sleep -Milliseconds 500
    }
}
foreach ($p in $launchers) { Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue }
foreach ($w in $wins) { Stop-Process -Id $w.ProcessId -Force -ErrorAction SilentlyContinue }
exit 0
