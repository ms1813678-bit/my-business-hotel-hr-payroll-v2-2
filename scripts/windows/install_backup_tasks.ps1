param(
    [string]$DailyTime = "14:00",
    [string]$WeeklyTime = "14:30",
    [string]$QuarterlyTime = "15:00"
)

$ErrorActionPreference = "Stop"
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$Runner = Join-Path $ProjectRoot "scripts\backup\run_backup.py"

if (-not (Test-Path $Python)) {
    throw "Python virtual environment not found at $Python. Run the hotel setup script first."
}
if (-not (Test-Path $Runner)) {
    throw "Backup runner not found at $Runner."
}

# The tasks run as the Windows user who installs them, with limited rights: never SYSTEM, never elevated
# (Mo's WhatsApp reply "أ" at 2026-11-27 21:00, option A, wamid ...QTU2ODlFQTJBRjYzOEFCMkRBMjcxMjdFN0FGM0VCQkUA,
# relayed by the coordinator; earlier also his 17:29 reply agreeing with the recommendation). Editing these files in the user-owned program folder then gives no more
# power than that user already has. They run while that user is signed in (no stored password).
# Catch-up: the planned hour is 14:00 (Mo, 29 Nov 2026 9:08:38 AM, message "النسخ خليها 2 ظهرا"; then 9:15:44 AM "1" = all backups after noon: daily 14:00, weekly 14:30, quarterly 15:00, reply to the coordinator's question Q20). A run missed because the laptop was off or nobody was signed in
# starts as soon as the laptop is on and the user is signed in (StartWhenAvailable). The laptop must be on and
# signed in at that hour; backups write to the folder on the machine's own disk, so no external drive has to be connected.
# Copy a backup to a flash drive from the backup page when a copy off the machine is wanted. Battery rules are removed so a laptop on battery still runs.
$RunAsUser = [System.Security.Principal.WindowsIdentity]::GetCurrent()
if ($RunAsUser.IsSystem) { throw "Run this script as the hotel's normal Windows user, not as SYSTEM." }
$RunAsUser = $RunAsUser.Name

$Tasks = @(
    @{
        Name = "MY Business Hotel HR - Daily Backup"
        Schedule = @("/SC", "DAILY", "/ST", $DailyTime)
        Type = "daily"
    },
    @{
        Name = "MY Business Hotel HR - Weekly Backup"
        Schedule = @("/SC", "WEEKLY", "/D", "SUN", "/ST", $WeeklyTime)
        Type = "weekly"
    },
    @{
        Name = "MY Business Hotel HR - Quarterly Backup"
        Schedule = @("/SC", "MONTHLY", "/MO", "3", "/D", "1", "/ST", $QuarterlyTime)
        Type = "quarterly"
    }
)

foreach ($Task in $Tasks) {
    $TaskRun = '"' + $Python + '" "' + $Runner + '" --type ' + $Task.Type
    $Arguments = @(
        "/Create",
        "/TN", $Task.Name,
        "/TR", $TaskRun,
        "/RU", $RunAsUser,
        "/IT",
        "/RL", "LIMITED",
        "/F"
    ) + $Task.Schedule

    & schtasks.exe @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "Could not create scheduled task: $($Task.Name)"
    }
    # Set-ScheduledTask asks for a password for a user task, so edit the exported task XML and load it back.
    $TaskXmlText = (& schtasks.exe /Query /TN $Task.Name /XML | Out-String)
    if ($LASTEXITCODE -ne 0) { throw "Could not read scheduled task: $($Task.Name)" }
    $TaskXml = [xml]$TaskXmlText
    $Ns = New-Object System.Xml.XmlNamespaceManager($TaskXml.NameTable)
    $Ns.AddNamespace("t", "http://schemas.microsoft.com/windows/2004/02/mit/task")
    $Settings = $TaskXml.SelectSingleNode("//t:Settings", $Ns)
    foreach ($Pair in @(@("StartWhenAvailable", "true"), @("DisallowStartIfOnBatteries", "false"), @("StopIfGoingOnBatteries", "false"), @("ExecutionTimeLimit", "PT2H"))) {
        $Node = $Settings.SelectSingleNode("t:" + $Pair[0], $Ns)
        if ($null -eq $Node) {
            $Node = $TaskXml.CreateElement($Pair[0], $Ns.LookupNamespace("t"))
            [void]$Settings.AppendChild($Node)
        }
        $Node.InnerText = $Pair[1]
    }
    # Write the limited run level into the XML explicitly (the export leaves the default out).
    $Principal = $TaskXml.SelectSingleNode("//t:Principals/t:Principal", $Ns)
    $RunLevelNode = $Principal.SelectSingleNode("t:RunLevel", $Ns)
    if ($null -eq $RunLevelNode) {
        $RunLevelNode = $TaskXml.CreateElement("RunLevel", $Ns.LookupNamespace("t"))
        [void]$Principal.AppendChild($RunLevelNode)
    }
    $RunLevelNode.InnerText = "LeastPrivilege"
    $XmlFile = Join-Path ([System.IO.Path]::GetTempPath()) ("hotel-backup-task-" + [guid]::NewGuid().ToString("N") + ".xml")
    try {
        $TaskXml.Save($XmlFile)
        & schtasks.exe /Create /TN $Task.Name /XML $XmlFile /F
        if ($LASTEXITCODE -ne 0) { throw "Could not apply catch-up settings to: $($Task.Name)" }
    } finally {
        Remove-Item -LiteralPath $XmlFile -Force -ErrorAction SilentlyContinue
    }
    Write-Host "Installed scheduled task: $($Task.Name)"
}

Write-Host "Backup tasks installed for $RunAsUser with limited rights; they run while this user is signed in."
Write-Host "The laptop must be on and this user signed in at the scheduled time (afternoon by default, 14:00 to 15:00). A missed backup runs when the laptop next starts and the user signs in."
Write-Host "No backup is ever deleted automatically; delete old backups manually from the backup folder."
Write-Host "Default schedule: daily $DailyTime, Sunday $WeeklyTime, first day of each quarter $QuarterlyTime."
Write-Host "Times can be changed by rerunning this script with -DailyTime, -WeeklyTime and -QuarterlyTime."
