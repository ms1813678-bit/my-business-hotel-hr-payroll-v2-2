"""Backup tasks must run as the installing user with limited rights, never SYSTEM/HIGHEST (Mo, 27 Nov 2026)."""
from pathlib import Path

SCRIPT = (Path(__file__).resolve().parents[1] / "scripts" / "windows" / "install_backup_tasks.ps1").read_text(encoding="utf-8")


def test_tasks_are_not_system_or_highest():
    code = "\n".join(line for line in SCRIPT.splitlines() if not line.lstrip().startswith("#"))
    assert '"SYSTEM"' not in code and "HIGHEST" not in code.upper().replace("LIMITED", "")
    assert '"/RU", $RunAsUser' in code and '"/RL", "LIMITED"' in code and '"/IT"' in code
    assert "IsSystem" in code


def test_missed_runs_catch_up_and_battery_does_not_block():
    code = "\n".join(line for line in SCRIPT.splitlines() if not line.lstrip().startswith("#"))
    assert '@("StartWhenAvailable", "true")' in code
    assert '@("DisallowStartIfOnBatteries", "false")' in code and '@("StopIfGoingOnBatteries", "false")' in code
    assert "/XML" in code and "Set-ScheduledTask" not in code


def test_least_privilege_is_written_into_the_task_xml():
    code = "\n".join(line for line in SCRIPT.splitlines() if not line.lstrip().startswith("#"))
    assert '$RunLevelNode.InnerText = "LeastPrivilege"' in code


def test_default_backup_times_are_afternoon_per_owner():
    """Mo, 29 Nov 2026 9:08:38 AM, message "النسخ خليها 2 ظهرا" and 9:15:44 AM "1" (reply to Q20: all backups after noon) -> daily 14:00, weekly 14:30, quarterly 15:00."""
    head = SCRIPT.split(")", 1)[0]
    assert '$DailyTime = "14:00"' in head and '$WeeklyTime = "14:30"' in head and '$QuarterlyTime = "15:00"' in head
    assert "02:00" not in head and "02:30" not in head and "03:00" not in head


def test_backup_page_text_matches_script_defaults_in_all_languages():
    from app.i18n import EN, ZH
    root = Path(__file__).resolve().parents[1]
    page = (root / "app" / "templates" / "backup.html").read_text(encoding="utf-8")
    assert "14:00" in page and "14:30" in page and "15:00" in page and "02:00" not in page
    for table in (EN, ZH):
        texts = [v for k, v in table.items() if "14:00" in k]
        assert texts and all("14:00" in v and "14:30" in v and "15:00" in v for v in texts)


def test_install_doc_says_backup_drive_must_be_connected_at_backup_time():
    root = Path(__file__).resolve().parents[1]
    text = (root / "docs" / "WINDOWS_INSTALL.md").read_text(encoding="utf-8")
    # Mo, 7 Dec 2026 through Main: the machine's own disk is the target, so nothing waits on a drive being connected.
    assert "no external drive has to be connected" in text and "14:00" in text
    assert "no external drive has to be connected" in SCRIPT


def test_install_message_says_afternoon_not_night():
    assert "at night" not in SCRIPT and "afternoon by default" in SCRIPT
    assert '[string]$DailyTime = "14:00"' in SCRIPT
