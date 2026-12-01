"""stop.ps1 (writer proposal): close the window first, wait, force only afterwards. Static checks: there is no
PowerShell on the test machine, so the order and guards are asserted on the script text."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PS = (ROOT / "scripts" / "windows" / "stop.ps1").read_text(encoding="utf-8")
CODE = "\n".join(line for line in PS.splitlines() if not line.lstrip().startswith("#"))


def pos(needle, text=CODE):
    assert needle in text, needle
    return text.index(needle)


def test_graceful_close_comes_before_wait_and_force():
    assert pos("CloseMainWindow()") < pos("Start-Sleep") < pos("Stop-Process -Id $p.ProcessId -Force")
    assert pos("Start-Sleep") < pos("Stop-Process -Id $w.ProcessId -Force")


def test_wait_is_bounded_and_defaults_to_20_seconds():
    assert re.search(r"param\(\[int\]\$WaitSeconds = 20\)", CODE)
    assert "AddSeconds($WaitSeconds)" in CODE and "(Get-Date) -lt $deadline" in CODE


def test_wait_only_happens_if_a_window_was_closed():
    block = CODE[pos("if ($closed)"):pos("foreach ($p in $launchers)")]
    assert "Start-Sleep" in block and "$deadline" in block


def test_wait_ends_when_the_launcher_has_exited():
    assert "Get-Process -Id $_.ProcessId" in CODE and ").Count -gt 0" in CODE


def test_only_own_profile_window_and_launcher_are_touched():
    assert '"msedge.exe"' in CODE and '"chrome.exe"' in CODE and "--user-data-dir=" + "" in CODE and "$profileDir" in CODE
    assert 'Join-Path $root "var\\window-profile"' in CODE
    assert 'IndexOf("app.launcher"' in CODE and "$_.ProcessId -ne $PID" in CODE
    assert "Name = 'pythonw.exe'" in CODE


def test_does_not_shadow_the_powershell_profile_variable():
    assert not re.search(r"\$profile\b", CODE, re.IGNORECASE)


def test_changes_no_data_and_exits_zero_only_when_nothing_is_left_running():
    for bad in ("Remove-Item", "Set-Content", "Out-File", "Invoke-Sqlcmd", "psql", "pg_ctl", "Stop-Service"):
        assert bad not in CODE, bad
    assert CODE.rstrip().endswith("exit 0")
    assert "exit 1" in CODE and pos("$left.Count -gt 0") < pos("exit 1") < CODE.rindex("exit 0")


def test_the_uvicorn_server_started_by_start_ps1_is_stopped_too():
    """H34: start.ps1 runs python.exe -m uvicorn app.main:app, which the pythonw/app.launcher match never found."""
    assert "Name = 'python.exe'" in CODE and 'IndexOf("uvicorn"' in CODE and 'IndexOf("app.main:app"' in CODE
    block = CODE[pos("$servers = @("):pos("$closed = $false")]
    assert 'StartsWith($root + "\\", $ord)' in block and "ParentProcessId" in block
    assert "foreach ($p in $servers) { Stop-Process" in CODE and "foreach ($p in $serverChildren) { Stop-Process" in CODE


def test_stop_failures_do_not_abort_the_script():
    assert CODE.count("-ErrorAction SilentlyContinue") >= 4
    for line in CODE.splitlines():
        if "Stop-Process" in line:
            assert "-ErrorAction SilentlyContinue" in line


def test_comment_labels_it_a_writer_proposal():
    assert "Writer proposal (not confirmed by Mo)" in PS


def test_close_is_only_sent_to_processes_that_have_a_window():
    block = CODE[pos("foreach ($w in $wins) {"):pos("if ($closed)")]
    assert "$p.MainWindowHandle -ne 0" in block and "CloseMainWindow()" in block
    assert block.index("$p.MainWindowHandle -ne 0") < block.index("CloseMainWindow()")
    assert "$closed = $true" in block


def test_no_wildcard_matching_so_brackets_in_paths_are_plain_text():
    assert "-like" not in CODE and "-match" not in CODE
    assert 'IndexOf("--user-data-dir=" + $profileDir' in CODE


def test_launcher_must_belong_to_this_install_root():
    block = CODE[pos("$launchers = @("):pos("$wins = @(")]
    assert "$root" in block and "StartsWith($root" in block and 'IndexOf($root + "\\"' in block
    assert pos("$root = ") < pos("$launchers = @(")
    assert "OrdinalIgnoreCase" in CODE


def test_stop_script_is_text_checked_only_and_needs_a_real_windows_pass():
    assert "Writer proposal" in PS  # the real-Windows pass is listed in docs/WINDOWS_INSTALL.md (see test_docs below)


def test_docs_describe_language_variable_as_in_the_code():
    doc = (ROOT / "docs" / "WINDOWS_INSTALL.md").read_text(encoding="utf-8")
    assert "Arabic only today" not in doc and "not yet in the code" not in doc.split("MYHOTEL_LANG")[1][:300]
    assert "MYHOTEL_LANG" in doc and "`ar`, `en` or `zh`" in doc and "not confirmed by Mo" in doc


def test_docs_say_stop_needs_a_real_windows_test():
    doc = (ROOT / "docs" / "WINDOWS_INSTALL.md").read_text(encoding="utf-8")
    assert "stop.ps1" in doc and "MUST be tested on a real Windows machine" in doc and "square brackets" in doc


def test_sibling_folder_is_not_mistaken_for_this_install():
    """C:\\app vs C:\\app2: both the path check and the command-line check end the root with a backslash,
    so a program from a sibling folder whose name starts the same is left alone."""
    assert 'StartsWith($root + "\\", $ord)' in CODE
    assert 'IndexOf($root + "\\", $ord)' in CODE
    assert 'StartsWith($root, ' not in CODE and 'IndexOf($root, ' not in CODE
    assert 'StartsWith($root)' not in CODE


def test_windows_probe_and_workflow_exist_and_are_manual_only():
    probe = (ROOT / "verification" / "launcher_windows" / "stop_script_probe.py").read_text(encoding="utf-8")
    wf = (ROOT / ".github" / "workflows" / "windows-stop-script-probe.yml").read_text(encoding="utf-8")
    assert "NOT YET RUN on Windows" in probe
    assert "app2" in probe and "[probe]" in probe and "stop.ps1" in probe
    assert "workflow_dispatch" in wf and "push:" not in wf and "contents: read" in wf
    on_block = wf.split("\non:\n", 1)[1].split("\npermissions:", 1)[0]
    assert [line.strip() for line in on_block.splitlines() if line.strip()] == ["workflow_dispatch:"]
    assert "persist-credentials: false" in wf
    compile(probe, "stop_script_probe.py", "exec")


def test_recorded_pid_file_is_read_and_matched_by_process_id():
    """Root cause of the failed Windows launcher probe: a launcher started as "pythonw -m app.launcher" from the
    install folder has neither the folder in its command line nor its Python under the folder (the CI Python is in a
    tool cache), so the root-only rule found nothing and stop.ps1 exited 0 without stopping it. The program now
    writes var\\launcher.pid and stop.ps1 matches that id too."""
    assert 'Join-Path $root "var\\launcher.pid"' in CODE
    assert "Get-Content -LiteralPath $pidFile" in CODE and "[int]::TryParse" in CODE
    assert "$recorded -gt 0 -and $_.ProcessId -eq $recorded" in CODE
    # the id alone is never enough: still pythonw.exe with app.launcher on the command line (pid reuse guard)
    block = CODE[pos("$launchers = @("):pos("$wins = @(")]
    assert "Name = 'pythonw.exe'" in block and 'IndexOf("app.launcher"' in block


def _model(proc, root, recorded):
    """Python model of the launcher filter in stop.ps1 (same boolean structure), for the cases that matter."""
    cmd, exe, pid = proc["cmd"], proc.get("exe") or "", proc["pid"]
    if proc["name"].lower() != "pythonw.exe" or "app.launcher" not in cmd.lower():
        return False
    return ((recorded > 0 and pid == recorded) or exe.lower().startswith((root + "\\").lower())
            or (root + "\\").lower() in cmd.lower())


ROOT_WIN = "D:\\a\\repo\\repo"
CI_PROC = {"name": "pythonw.exe", "pid": 4242, "exe": "C:\\hostedtoolcache\\windows\\Python\\3.11\\x64\\pythonw.exe",
           "cmd": '"C:\\hostedtoolcache\\windows\\Python\\3.11\\x64\\pythonw.exe" -m app.launcher'}


def test_model_the_ci_probe_launcher_is_found_only_with_the_pid_record():
    assert _model(CI_PROC, ROOT_WIN, 0) is False      # the failure on d696425 and b5d2335
    assert _model(CI_PROC, ROOT_WIN, 4242) is True    # fixed


def test_model_pid_record_does_not_reach_other_programs():
    other = dict(CI_PROC, name="notepad.exe")
    assert _model(other, ROOT_WIN, 4242) is False
    unrelated = dict(CI_PROC, cmd='"C:\\x\\pythonw.exe" -m something_else')
    assert _model(unrelated, ROOT_WIN, 4242) is False
    assert _model(CI_PROC, ROOT_WIN, 9999) is False   # stale id of another process
    sibling = dict(CI_PROC, pid=7, exe="D:\\a\\repo\\repo2\\.venv\\Scripts\\pythonw.exe",
                   cmd='"D:\\a\\repo\\repo2\\.venv\\Scripts\\pythonw.exe" -m app.launcher')
    assert _model(sibling, ROOT_WIN, 4242) is False


def test_real_probe_checks_the_pid_file():
    probe = (ROOT / "verification" / "launcher_windows" / "probe.py").read_text(encoding="utf-8")
    assert "launcher wrote var/launcher.pid" in probe
