param([switch]$Silent, [string]$AnswersFile)
$ErrorActionPreference = "Stop"
# The failure sentences below are Arabic. Windows PowerShell 5.1 reads a script with no
# byte-order mark as ANSI, so this file is saved as UTF-8 with a BOM, and the console is
# switched to UTF-8 so the person installing reads the Arabic rather than code-page noise.
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch { }
# Python's own output is a second pipe, and the console setting above does not reach it: a Python step whose output is
# piped (every step here is, through Out-String) writes with the ANSI code page, so an Arabic refusal raised
# UnicodeEncodeError instead of printing and the installer reported the exit code and blamed the database (9 Dec 2026
# incident, item 8). PYTHONUTF8 makes Python write UTF-8 whatever the console or the pipe says.
$env:PYTHONUTF8 = '1'
# A setup failure has to be readable afterwards. The installer runs this script inside its own process, so the
# console text is gone once it exits; the transcript keeps every stage and every sentence in one file that the
# installer proof uploads. Best effort: a locked or unwritable temp folder must never stop the setup.
# On a CI runner $env:TEMP and $env:RUNNER_TEMP are different folders (C:\Users\runneradmin\AppData\Local\Temp
# against D:\a\_temp), so a log written to TEMP was never the one the workflow uploaded: the setup failed and its
# log existed somewhere nobody read. Prefer RUNNER_TEMP when the runner sets it.
$TranscriptDir = if ($env:RUNNER_TEMP) { $env:RUNNER_TEMP } else { $env:TEMP }
$TranscriptPath = Join-Path $TranscriptDir 'hotel-setup-ps.log'
try { Start-Transcript -Path $TranscriptPath -Force | Out-Null } catch { }
function Write-Stage($Name) { Write-Host ("stage: " + $Name) }
# A silent install (CI, unattended) must never wait at a prompt: credentials come from
# the environment. An interactive install - what Mo runs on the hotel device - prompts
# exactly as before.
$Silent = $Silent -or ($env:MYHOTEL_SILENT_SETUP -eq "1")

# Test-only answers source: when -AnswersFile points at a JSON file of the prompt answers,
# the prompts read from it instead of the keyboard, so the installer's interactive branch can
# be run end to end without a person. Nothing reads a file unless the parameter is passed, and
# the installer ships no answers file, so an ordinary hotel install cannot be driven from one.
$Answers = $null
if ($AnswersFile) {
    if (-not (Test-Path -LiteralPath $AnswersFile -PathType Leaf)) {
        throw "Answers file not found. It is a test-only input; leave the parameter out for an interactive install."
    }
    $Answers = Get-Content -LiteralPath $AnswersFile -Raw -Encoding UTF8 | ConvertFrom-Json
}
function Read-Answer($Key, $Prompt) {
    if ($null -ne $Answers) {
        $Value = $Answers.$Key
        if ($null -ne $Value) { return [string]$Value }
    }
    return (Read-Host $Prompt)
}
# Mo's laptop already has an old PostgreSQL, so the port he types may hold nothing at all
# (a new server installed but not started) or a different server. Ask the port before
# writing .env: "nothing is listening on 5433" is a different sentence from "wrong password".
function Test-PortListening($TargetHost, $PortNumber) {
    $Client = New-Object System.Net.Sockets.TcpClient
    try {
        $Attempt = $Client.BeginConnect($TargetHost, $PortNumber, $null, $null)
        if (-not $Attempt.AsyncWaitHandle.WaitOne(1500)) { return $false }
        $Client.EndConnect($Attempt)
        return $true
    }
    catch { return $false }
    finally { $Client.Close() }
}

# The port a database URL points at, and whether anything answers there. One helper for all three install paths:
# the silent path used to skip the probe entirely, so a cluster started by pg_ctl (not a Windows service) ended in
# "the PostgreSQL service is not running" while its own log said it was ready to accept connections.
# What the .env actually holds, printed before the program is asked to use it. The database password is masked to its
# length rather than printed: this line and the transcript get copied off the machine when something fails, and a
# password in a shared log is a leak nobody notices until it matters. Everything that can be wrong without being
# secret - scheme, user, host, port, database name, and whether a password is there at all - is printed exactly.
function Show-EnvSummary($DatabaseUrl, $SessionSecretLength) {
    $Shown = $DatabaseUrl
    $At = $DatabaseUrl.LastIndexOf('@')
    if ($At -gt 0) {
        $Colon = $DatabaseUrl.LastIndexOf(':', $At)
        if ($Colon -gt 0) {
            $Shown = $DatabaseUrl.Substring(0, $Colon + 1) + ('<password of ' + ($At - $Colon - 1) + ' characters>') + $DatabaseUrl.Substring($At)
        }
    }
    Write-Host ("DATABASE_URL in .env: " + $Shown)
    Write-Host ("SESSION_SECRET length: " + $SessionSecretLength)
}

# The sync setting is a step, not a default somebody can forget. sync_enabled is False in the application on purpose
# (Mo wants one laptop first, the other two a month or two later), and with it off the sync routes are never
# registered: the screens do not exist, so there is nothing to pair and nothing that says why. Every install path
# runs this check and prints its result, and a missing line is named with the value each kind of device needs
# (docs/WINDOWS_INSTALL.md, Arabic section, step 5).
function Show-SyncSettingCheck($Path) {
    $Wanted = @('SYNC_ENABLED', 'SYNC_DEVICE_ROLE', 'SYNC_DEVICE_ID')
    $Missing = @($Wanted | Where-Object { -not (Select-String -LiteralPath $Path -Pattern ('^' + $_ + '=') -Quiet) })
    if ($Missing.Count -eq 0) {
        $Role = (Select-String -LiteralPath $Path -Pattern '^SYNC_DEVICE_ROLE=([^\r\n]*)' | Select-Object -First 1).Matches[0].Groups[1].Value
        $DeviceId = (Select-String -LiteralPath $Path -Pattern '^SYNC_DEVICE_ID=([^\r\n]*)' | Select-Object -First 1).Matches[0].Groups[1].Value
        Write-Host ("sync setting check: all three lines are present. SYNC_DEVICE_ROLE=" + $Role + " SYNC_DEVICE_ID=" + $DeviceId)
        return
    }
    Write-Host ("sync setting check: .env has no " + ($Missing -join ', ') + " line, so the sync pages will not exist on this device.") -ForegroundColor Yellow
    Write-Host "  the main device (the one the other devices pair with):"
    Write-Host "    SYNC_ENABLED=true"
    Write-Host "    SYNC_DEVICE_ROLE=main"
    Write-Host "    SYNC_DEVICE_ID=main"
    Write-Host "  every other device:"
    Write-Host "    SYNC_ENABLED=true"
    Write-Host "    SYNC_DEVICE_ROLE=secondary"
    Write-Host "    SYNC_DEVICE_ID=<this device's own name, for example hotel-front-desk>"
    Write-Host "  Add them to .env and restart the program."
}

function Get-DatabasePortState($DatabaseUrl) {
    $Port = $null
    if ($DatabaseUrl -match '@\[?([^\]:/]+)\]?:(\d+)/') { $Port = [int]$Matches[2] }
    if ($null -eq $Port) { return @($null, $null) }
    foreach ($ProbeHost in @('127.0.0.1', '::1', 'localhost')) {
        if (Test-PortListening -TargetHost $ProbeHost -PortNumber $Port) { return @($Port, $true) }
    }
    return @($Port, $false)
}

# Every step of this installer shows what it printed, on the console and in the log. A step that fails and says
# nothing leaves the person with a guess, and a guess sends them to fix something that was never broken
# (initialize_database exited non-zero with no output and the script blamed the Windows service).
# PowerShell 5.1 turns anything a native program writes to stderr into a fatal NativeCommandError while
# $ErrorActionPreference is 'Stop', and pip writes ordinary notices to stderr ("[notice] A new release of pip ...").
# With the redirection added on 9 Dec 2026 the installer died at pip before it ever reached initialize_database, so
# the step everyone was waiting for never ran. Every native call goes through one of these two wrappers, so the
# preference is switched for the call and restored after it, and nobody has to remember the pattern.
function Invoke-NativeOutput($Step) {
    $previous = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $Output = & $Step 2>&1 | Out-String
        $Code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $previous
    }
    $script:LastStepOutput = $Output
    if ($Output -and $Output.Trim()) { Write-Host $Output.TrimEnd() }
    return $Code
}

function Invoke-PythonStep($StepArguments) {
    $VenvPythonPath = $VenvPython
    return Invoke-NativeOutput { & $VenvPythonPath @StepArguments }
}

$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
Set-Location $ProjectRoot
# A second copy beside the project, at a path that exists on the hotel device too: if setup fails there, the person
# installing can send this file without hunting through the Windows temp folder.
$ProjectTranscriptPath = Join-Path $ProjectRoot 'hotel-setup-ps.log'
function Copy-TranscriptBesideProject {
    try { Copy-Item -LiteralPath $TranscriptPath -Destination $ProjectTranscriptPath -Force -ErrorAction Stop } catch { }
}
Write-Host "M.Y. Business Hotel HR - Windows setup" -ForegroundColor Cyan
Write-Host "Local-only setup; no Windows auto-start is configured."

# The person installing this reads Arabic first, and English is kept underneath so
# the same screen works on an English Windows. No paths, no log excerpts, no stack
# text: a failure says what went wrong, what to do, and points back to the installer.
function Write-SetupFailure($Case, $Detail = $null) {
    $Sentences = @{
        python = @(
            "لا يوجد Python على هذا الجهاز. نزّل Python 3.11 أو أحدث من python.org، ثم شغّل المثبّت مرة أخرى.",
            "Python is not installed on this computer. Install Python 3.11 or later from python.org, then run the installer again."
        )
        postgresql = @(
            "خدمة PostgreSQL لا تعمل. افتح «الخدمات» (Services) وشغّل خدمة PostgreSQL، ثم شغّل المثبّت مرة أخرى.",
            "The PostgreSQL service is not running. Start the PostgreSQL service from Services, then run the installer again."
        )
        credentials = @(
            "اسم المستخدم أو كلمة المرور لقاعدة البيانات غير صحيحة. راجع بيانات الاتصال بقاعدة البيانات، ثم شغّل المثبّت مرة أخرى.",
            "The database user name or password is not correct. Check the database connection details, then run the installer again."
        )
        session_secret = @(
            "التثبيت الصامت ناقص: لم يُحدَّد SESSION_SECRET أو أنه أقصر من 32 حرفًا. حدّده ثم شغّل المثبّت مرة أخرى.",
            "The silent install is incomplete: SESSION_SECRET is not set or is shorter than 32 characters. Set it, then run the installer again."
        )
        elevation = @(
            "الإعداد يحتاج صلاحيات المسؤول لأن مجلد C:\HotelHR محمي. أغلق هذه النافذة، وشغّل المثبّت مرة أخرى، واختر «نعم» في نافذة صلاحيات ويندوز.",
            "Setup needs administrator rights because C:\HotelHR is a protected folder. Close this window, run the installer again, and choose Yes in the Windows permissions window."
        )
        port = @(
            "لا توجد خدمة PostgreSQL تعمل على المنفذ {0}. إن كانت خدمتك على منفذ آخر فأدخل رقمه، أو شغّل الخدمة على هذا المنفذ، ثم شغّل المثبّت مرة أخرى.",
            "No PostgreSQL service is listening on port {0}. Enter the port your service uses, or start it on this port, then run the installer again."
        )
    }
    $Pair = $Sentences[$Case]
    if (-not $Pair) { $Pair = $Sentences["credentials"] }
    if ($null -ne $Detail) { $Pair = @($Pair | ForEach-Object { $_ -f $Detail }) }
    Write-Host ""
    Write-Host $Pair[0] -ForegroundColor Yellow
    Write-Host $Pair[1] -ForegroundColor Yellow
    # Flush the transcript before leaving: an abrupt exit otherwise loses the last lines, which are the ones
    # that say what failed.
    try { Stop-Transcript | Out-Null } catch { }
    Copy-TranscriptBesideProject
    exit 1
}

# Mo, 22 Nov 2026 19:27: C:\HotelHR is the administrator's folder and the installer asks Windows for elevation before
# it copies anything. A run that starts inside that folder without elevation would fail on the first write with an
# access-denied error from Windows, so it stops here with a sentence that says what to do.
if ($ProjectRoot -like "C:\HotelHR\*") {
    $IsAdmin = (New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
    if (-not $IsAdmin) { Write-SetupFailure "elevation" }
}

Write-Stage "python-detect"
if (-not (Get-Command py -ErrorAction SilentlyContinue)) {
    Write-SetupFailure "python"
}

# Python selection: 3.11 is the preferred, application-tested runtime (ruff
# target py311). The 3.12/3.13 fallbacks are verified only at dependency
# wheel-resolution level (pyproject requires-python >=3.11; pinned ranges ship
# cp312/cp313 wheels); the application and this Windows setup have NOT been
# run on them. Use a fallback only when 3.11 is unavailable, and validate the
# app before production use.
$PyLauncher = $null
foreach ($candidate in @("3.11", "3.12", "3.13")) {
    # Same reason as the wrappers above: this probe writes to stderr when the version is missing, which is an ordinary
    # answer here, not a fatal error.
    $previous = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & py "-$candidate" --version *> $null
        $probeExit = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $previous
    }
    if ($probeExit -eq 0) { $PyLauncher = $candidate; break }
}
if (-not $PyLauncher) { Write-SetupFailure "python" }
# requirements.lock pins exact versions with sha256 hashes (pinning approved by Mo, 2026-11-27 17:29).
# The lock is for CPython 3.11 on Windows x64 only, so other Python versions are refused instead of installing unpinned.
if ($PyLauncher -ne "3.11") { throw "Python 3.11 is required (the pinned dependency lock is for 3.11). Install Python 3.11 and run setup again." }
Write-Host "Using Python $PyLauncher"

Write-Stage "venv"
if (-not (Test-Path ".venv\Scripts\python.exe")) {
    $Launcher = $PyLauncher
    $VenvExit = Invoke-NativeOutput { & py "-$Launcher" -m venv .venv }
    if ($VenvExit -ne 0) { throw "Could not create virtual environment (its output is above)." }
}

Write-Stage "pip-install"
$VenvPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
# Exact pinned wheels only, every file checked against its sha256 hash. The application runs from this folder
# and is not installed as a package.
$previous = $ErrorActionPreference
$ErrorActionPreference = 'Continue'
try {
    $PipOutput = & $VenvPython -m pip install --require-hashes --no-deps --only-binary=:all: -r (Join-Path $ProjectRoot "requirements.lock") 2>&1 | Out-String
    $PipExit = $LASTEXITCODE
} finally {
    $ErrorActionPreference = $previous
}
if ($PipOutput -and $PipOutput.Trim()) { Write-Host $PipOutput.TrimEnd() }
if ($PipExit -ne 0) { throw "Could not install the pinned dependencies (pip's own output is above, exit code $PipExit)." }

Write-Stage "env-write"
$ParsedPort = $null
$PortListening = $null
if (-not (Test-Path ".env") -and $Silent) {
    if (-not $env:MYHOTEL_SETUP_DATABASE_URL) {
        Write-SetupFailure "credentials"
    }
    if (-not $env:MYHOTEL_SETUP_SESSION_SECRET -or $env:MYHOTEL_SETUP_SESSION_SECRET.Length -lt 32) {
        # Refused, not defaulted: the application signs its sessions with this secret, and a silent install that
        # shipped without one would leave the hotel device on the development default (reviewer3 M13 on 438ce82).
        Write-SetupFailure "session_secret"
    }
    # The same seven lines the interactive branch writes. Before this, the silent install wrote only DATABASE_URL and
    # SESSION_SECRET, so APP_ENV fell back to development: session cookies were not Secure on the hotel device, and
    # the CI install job, which writes its own .env, never exercised the branch the hotel actually runs.
    # The hotel laptop is the main device: it is installed first and alone, and the other two devices pair with
    # it months later. So sync is switched on here, with a named device id, instead of leaving a line the owner
    # has to remember. A secondary device is installed with MYHOTEL_SETUP_SYNC_ROLE=secondary and its own
    # MYHOTEL_SETUP_SYNC_DEVICE_ID (docs/WINDOWS_INSTALL.md lists the steps).
    # The if-expression keeps its literal fallback, and the guard below makes the value non-empty by construction: the
    # .env the installer wrote on CI run #126 (b3278622) had SYNC_DEVICE_ROLE= and SYNC_DEVICE_ID= empty, and the
    # program refused to start on a device that had just been installed. The printed line says what was written, so a
    # repeat is visible before the file is read by the program.
    $SyncRole = if ($env:MYHOTEL_SETUP_SYNC_ROLE) { $env:MYHOTEL_SETUP_SYNC_ROLE } else { 'main' }
    $SyncDeviceId = if ($env:MYHOTEL_SETUP_SYNC_DEVICE_ID) { $env:MYHOTEL_SETUP_SYNC_DEVICE_ID } else { 'main' }
    if (-not $SyncRole) { $SyncRole = 'main' }
    if (-not $SyncDeviceId) { $SyncDeviceId = 'main' }
    Write-Host ("sync vars before write: role=[{0}] id=[{1}]" -f $SyncRole, $SyncDeviceId)
    # Every element built with + is parenthesised. In PowerShell the comma binds tighter than +, so inside an array
    # literal 'KEY=' + $value became two elements - 'KEY=' and the value on the next line - and the .env the installer
    # wrote had SYNC_DEVICE_ROLE= empty while the diagnostic printed role=[main] (CI run #127 on f7e61efb). The quoted
    # DATABASE_URL and SESSION_SECRET lines were split the same way and only survived because python-dotenv reads a
    # quoted multi-line value as one.
    $EnvLines = @(
        'APP_NAME="M.Y. Business Hotel HR"',
        'APP_ENV=production',
        'ALLOW_INSECURE_LOCAL_COOKIES=false',
        'APP_HOST=127.0.0.1',
        'APP_PORT=8000',
        ('DATABASE_URL="' + $env:MYHOTEL_SETUP_DATABASE_URL + '"'),
        ('SESSION_SECRET="' + $env:MYHOTEL_SETUP_SESSION_SECRET + '"'),
        'SYNC_ENABLED=true',
        ('SYNC_DEVICE_ROLE=' + $SyncRole),
        ('SYNC_DEVICE_ID=' + $SyncDeviceId)
    )
    if ($EnvLines.Count -ne 10) {
        throw ("The .env lines did not build as ten separate lines (got " + $EnvLines.Count + "). Nothing was written.")
    }
    [IO.File]::WriteAllText((Join-Path $ProjectRoot ".env"), (($EnvLines -join "`n") + "`n"), [Text.UTF8Encoding]::new($false))
    # What the program will read for sync, straight from the file just written. When a wrong value here stopped
    # startup, nothing printed it and the failure was chased in the wrong place.
    Get-Content (Join-Path $ProjectRoot ".env") | Write-Host
    Show-SyncSettingCheck (Join-Path $ProjectRoot ".env")
    $ParsedPort, $PortListening = Get-DatabasePortState $env:MYHOTEL_SETUP_DATABASE_URL
    $SilentSecretLength = $env:MYHOTEL_SETUP_SESSION_SECRET.Length
    Show-EnvSummary $env:MYHOTEL_SETUP_DATABASE_URL $SilentSecretLength
    Write-Host "Created .env from the silent-install environment."
}
elseif (-not (Test-Path ".env")) {
    Write-Host "Enter PostgreSQL connection details." -ForegroundColor Yellow
    $DbHost = Read-Answer "host" "Database host (default 127.0.0.1)"
    if ([string]::IsNullOrWhiteSpace($DbHost)) { $DbHost = "127.0.0.1" }
    $DbHost = $DbHost.Trim().Trim('[', ']').ToLowerInvariant()
    if ($DbHost -notin @("127.0.0.1", "localhost", "::1")) {
        throw "PostgreSQL must run on this computer. Use localhost, 127.0.0.1, or ::1."
    }
    if ($DbHost -eq "::1") { $DbHost = "[::1]" }
    $DbPortInput = Read-Answer "port" "Database port (default 5432)"
    if ([string]::IsNullOrWhiteSpace($DbPortInput)) { $DbPortInput = "5432" }
    $ParsedPort = 0
    if (-not [int]::TryParse($DbPortInput, [ref]$ParsedPort) -or $ParsedPort -lt 1 -or $ParsedPort -gt 65535) {
        throw "Database port must be a number between 1 and 65535."
    }
    $ProbeHosts = @($DbHost.Trim('[', ']'))
    if ($ProbeHosts[0] -eq '127.0.0.1') { $ProbeHosts += @('::1', 'localhost') }
    $PortListening = $false
    foreach ($ProbeHost in $ProbeHosts) {
        if (Test-PortListening -TargetHost $ProbeHost -PortNumber $ParsedPort) { $PortListening = $true; break }
    }
    if (-not $PortListening) { Write-SetupFailure "port" $ParsedPort }   # nothing answers: the port sentence is true here
    $DbName = Read-Answer "name" "Database name"
    $DbUser = Read-Answer "user" "Database username"
    if ($null -ne $Answers) {
        $DbPassword = [string]$Answers.password
    }
    else {
        $SecurePassword = Read-Host "Database password" -AsSecureString
        $Pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($SecurePassword)
        try {
            $DbPassword = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($Pointer)
        }
        finally {
            [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($Pointer)
        }
    }

    if ([string]::IsNullOrWhiteSpace($DbName) -or [string]::IsNullOrWhiteSpace($DbUser) -or [string]::IsNullOrEmpty($DbPassword)) {
        throw "Database name, username, and password are required."
    }

    $EncodedUser = [Uri]::EscapeDataString($DbUser)
    $EncodedPassword = [Uri]::EscapeDataString($DbPassword)
    $EncodedDbName = [Uri]::EscapeDataString($DbName)
    $DatabaseUrl = "postgresql+psycopg://{0}:{1}@{2}:{3}/{4}" -f $EncodedUser, $EncodedPassword, $DbHost, $ParsedPort, $EncodedDbName
    $SessionSecret = (& $VenvPython -c "import secrets; print(secrets.token_urlsafe(48))").Trim()
    if ($LASTEXITCODE -ne 0 -or $SessionSecret.Length -lt 32) {
        throw "Could not generate session secret."
    }

    # The same lines the silent branch writes, sync included. Before this, the interactive install wrote seven lines
    # and no sync at all: the program opened fine with sync_enabled=False, so /sync routes were never registered and
    # the owner would only find out months later, when pairing the second device, that sync was never there.
    $SyncRole = if ($env:MYHOTEL_SETUP_SYNC_ROLE) { $env:MYHOTEL_SETUP_SYNC_ROLE } else { 'main' }
    $SyncDeviceId = if ($env:MYHOTEL_SETUP_SYNC_DEVICE_ID) { $env:MYHOTEL_SETUP_SYNC_DEVICE_ID } else { 'main' }
    if (-not $SyncRole) { $SyncRole = 'main' }
    if (-not $SyncDeviceId) { $SyncDeviceId = 'main' }
    Write-Host ("sync vars before write: role=[{0}] id=[{1}]" -f $SyncRole, $SyncDeviceId)
    $EnvContent = @"
APP_NAME="M.Y. Business Hotel HR"
APP_ENV=production
ALLOW_INSECURE_LOCAL_COOKIES=false
APP_HOST=127.0.0.1
APP_PORT=8000
DATABASE_URL="$DatabaseUrl"
SESSION_SECRET="$SessionSecret"
SYNC_ENABLED=true
SYNC_DEVICE_ROLE=$SyncRole
SYNC_DEVICE_ID=$SyncDeviceId
"@
    [System.IO.File]::WriteAllText(
        (Join-Path $ProjectRoot ".env"),
        $EnvContent,
        [System.Text.UTF8Encoding]::new($false)
    )
    Show-SyncSettingCheck (Join-Path $ProjectRoot ".env")
    Show-EnvSummary $DatabaseUrl $SessionSecret.Length
    $DbPassword = $null
    $SecurePassword = $null
    Write-Host "Created .env. Keep it private." -ForegroundColor Green
}
else {
    Write-Host "Existing .env found; preserving it." -ForegroundColor Yellow
    # An .env written before the sync lines existed keeps this device silent about sync: it opens fine, and the
    # pages are simply absent. The check says so here, where the file is kept, instead of months later at pairing.
    Show-SyncSettingCheck (Join-Path $ProjectRoot ".env")
    $ExistingUrl = (Select-String -LiteralPath ".env" -Pattern '^DATABASE_URL="?([^"\r\n]+)"?' | Select-Object -First 1)
    if ($null -ne $ExistingUrl) { $ParsedPort, $PortListening = Get-DatabasePortState $ExistingUrl.Matches[0].Groups[1].Value }
}

Write-Stage "initialize-database"
$DbExit = Invoke-PythonStep @('-m', 'scripts.initialize_database')
if ($DbExit -ne 0) {
    Write-Host ("initialize_database exit code: " + $DbExit)
    # Nothing answered on the port: that is the sentence, whatever the step printed, and it has to come before the
    # password is blamed. A server that did answer is the only case where the password is the explanation
    # (03:47; the batch of 9 Dec 14:18 put the credentials branch in front of this one).
    if ($null -ne $PortListening -and -not $PortListening) { Write-SetupFailure "port" $ParsedPort }
    if ($script:LastStepOutput -and $script:LastStepOutput.Trim()) {
        # The step printed its own reason above, and that reason stays visible. But a wrong database password is the
        # case the person installing can actually fix, so it still gets the Arabic and English line that says what to
        # check; the raw psycopg text alone would leave the hotel laptop with an English stack line.
        if ($script:LastStepOutput -match 'password authentication failed|authentication failed|كلمة المرور') {
            Write-SetupFailure "credentials"
        }
        throw "initialize_database failed (its own output is above)."
    }
    if ($null -ne $PortListening) {
        # The port was probed and something answered on it. A server started any other way than
        # a Windows service - pg_ctl, a container, a portable install - still answers, so the
        # service list cannot be trusted to explain this failure: it is credentials or the
        # database itself. Reporting "the service is not running" here would send the person to
        # Services for a server that is running.
        if (-not $PortListening) { Write-SetupFailure "port" $ParsedPort }
        Write-SetupFailure "credentials"
    }
    $Service = Get-Service -Name "postgresql*" -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $Service -or $Service.Status -ne "Running") {
        Write-SetupFailure "postgresql"
    }
    Write-SetupFailure "credentials"
}
Write-Stage "seed"
if ((Invoke-PythonStep @('-m', 'scripts.seed_departments')) -ne 0) { throw "Department initialization failed (its output is above)." }
if ((Invoke-PythonStep @('-m', 'scripts.seed_shifts')) -ne 0) { throw "Shift initialization failed (its output is above)." }

if ($Silent) {
    # A silent install has nobody at the console, so the credentials have to arrive in the environment. Checking them
    # here stops the install with a sentence a person can act on, instead of letting create_admin refuse further down
    # while the installer still reports success.
    $AdminUser = $env:MYHOTEL_SETUP_ADMIN_USER
    $AdminPassword = $env:MYHOTEL_SETUP_ADMIN_PASSWORD
    if ([string]::IsNullOrWhiteSpace($AdminUser) -or [string]::IsNullOrWhiteSpace($AdminPassword)) {
        throw "A silent install needs MYHOTEL_SETUP_ADMIN_USER and MYHOTEL_SETUP_ADMIN_PASSWORD. Set both before running setup.ps1 -Silent; no administrator was created."
    }
    Write-Host "Creating the first administrator from the silent-install environment (skipped if one already exists)."
    if ((Invoke-PythonStep @('-m', 'scripts.create_admin', '--skip-if-exists', '--silent')) -ne 0) {
        throw "Creating the first administrator failed (its output is above)."
    }
} else {
    Write-Host "Create the first administrator (skipped automatically if one already exists); password input is hidden and requires 12 characters."
    & $VenvPython -m scripts.create_admin --skip-if-exists
}
if ($LASTEXITCODE -ne 0) {
    throw "Administrator setup failed. Existing credentials were not replaced."
}

$Desktop = [Environment]::GetFolderPath("Desktop")
$ShortcutPath = Join-Path $Desktop "M.Y. Business Hotel HR.lnk"
$Shell = New-Object -ComObject WScript.Shell
$Icon = Join-Path $ProjectRoot "app\static\hotel.ico"
# One desktop icon: the launcher (folder check, Arabic refusal, no console window).
$Shortcut = $Shell.CreateShortcut($ShortcutPath)
$Shortcut.TargetPath = $VenvPython.Replace("python.exe", "pythonw.exe")
$Shortcut.Arguments = "-m app.launcher"
$Shortcut.WorkingDirectory = $ProjectRoot
$Shortcut.IconLocation = $Icon
$Shortcut.Description = "Start the local M.Y. Business Hotel HR application"
$Shortcut.Save()
# Stop control (name in Arabic built from code points so the file encoding cannot break it).
$StopName = -join ([char[]](0x0625, 0x064A, 0x0642, 0x0627, 0x0641, 0x0020, 0x0627, 0x0644, 0x0628, 0x0631, 0x0646, 0x0627, 0x0645, 0x062C))
# WScript.Shell cannot save a .lnk whose file name has characters outside the system ANSI code page (an English
# Windows fails with FileNotFoundException). Save under an ASCII temp name, then rename to the Arabic name.
$StopTemp = Join-Path $Desktop "hotel-hr-stop-temp.lnk"
$StopFinal = Join-Path $Desktop ($StopName + ".lnk")
$Stop = $Shell.CreateShortcut($StopTemp)
$Stop.TargetPath = (Get-Command powershell.exe).Source
$Stop.Arguments = ('-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "' + (Join-Path $ProjectRoot "scripts\windows\stop.ps1") + '"')
$Stop.WorkingDirectory = $ProjectRoot
$Stop.IconLocation = $Icon
$Stop.Save()
if (Test-Path -LiteralPath $StopFinal) { Remove-Item -LiteralPath $StopFinal -Force }
Rename-Item -LiteralPath $StopTemp -NewName ($StopName + ".lnk")

Write-Host "HR reports are generated manually by the administrator; no report schedule is registered."
Write-Host "Setup completed. Start the application from the desktop shortcut." -ForegroundColor Green
Write-Host "The application is local-only and does not auto-start with Windows."

# The successful path closes the transcript too, so a completed setup also leaves a readable log.
try { Stop-Transcript | Out-Null } catch { }
Copy-TranscriptBesideProject
