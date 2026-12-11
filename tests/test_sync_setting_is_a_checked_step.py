"""Sync is switched on by a step the installer takes and checks, not by a default nobody sees.

`sync_enabled` is False in the application on purpose: Mo wants one laptop first and the other two a month or two
later, so the default stays as it is. The consequence is that a device whose `.env` has no sync lines runs with no
sync pages at all. The screens are not registered, nothing to pair exists, and nothing on the screen says why, so the
owner would find out months later at pairing time.

The installer writes the three lines on both install paths. This file pins the second half: every path runs the same
check and prints its result, a device that keeps an `.env` from before sync existed is told which lines are missing
and what each kind of device needs, and the Arabic install guide carries the step. The check reads the file it is
given with `Select-String -LiteralPath`, so it reports what is in the file rather than what the script meant to write.

Mutation: delete the `Show-SyncSettingCheck` call from the existing-`.env` branch and the third test fails naming it;
delete the Arabic step and the fourth fails.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SETUP = ROOT / "scripts" / "windows" / "setup.ps1"
GUIDE = ROOT / "docs" / "WINDOWS_INSTALL.md"
CONFIG = ROOT / "app" / "config.py"
CALL = "Show-SyncSettingCheck (Join-Path $ProjectRoot \".env\")"


def _setup() -> str:
    return SETUP.read_text(encoding="utf-8-sig")


def test_both_install_paths_write_the_three_lines_explicitly():
    text = _setup()
    assert "        'SYNC_ENABLED=true'," in text, "the silent install stopped writing SYNC_ENABLED"
    assert "SYNC_ENABLED=true\nSYNC_DEVICE_ROLE=$SyncRole\nSYNC_DEVICE_ID=$SyncDeviceId" in text, (
        "the interactive install stopped writing the three sync lines")


def test_the_application_default_is_still_off():
    """Mo's decision, not a defect to fix here: the default stays False, and this test fails if it changes by accident."""
    text = CONFIG.read_text(encoding="utf-8")
    match = re.search(r"sync_enabled:\s*bool\s*=\s*(\w+)", text)
    assert match, "app/config.py no longer declares sync_enabled"
    assert match.group(1) == "False", ("sync_enabled's default changed: that is Mo's decision, not a test's")


def test_every_install_path_runs_the_check_on_the_file():
    text = _setup()
    assert text.count("function Show-SyncSettingCheck") == 1
    # Three paths: the silent install, the interactive install, and the device that keeps an .env it already had.
    assert text.count(CALL) == 3, (f"the sync check does not run on all three install paths: found {text.count(CALL)} "
                                   f"calls")
    existing = text.split('Write-Host "Existing .env found; preserving it."', 1)[1]
    assert CALL in existing.split("Write-Stage \"initialize-database\"", 1)[0], (
        "a device that keeps an existing .env is not told what its file is missing")


def test_the_check_names_the_missing_lines_and_what_each_device_needs():
    body = _setup().split("function Show-SyncSettingCheck", 1)[1].split("function Get-DatabasePortState", 1)[0]
    for key in ("SYNC_ENABLED", "SYNC_DEVICE_ROLE", "SYNC_DEVICE_ID"):
        assert "'" + key + "'" in body, f"the check does not look for {key}"
    assert "Select-String -LiteralPath $Path" in body, "the check reads something other than the file it is given"
    assert "SYNC_DEVICE_ROLE=main" in body and "SYNC_DEVICE_ROLE=secondary" in body, (
        "the check does not print both the main device's value and the other devices' value")
    assert "sync pages will not exist on this device" in body, (
        "the check does not say what is lost when the lines are missing")


def test_the_arabic_install_guide_carries_the_step():
    guide = GUIDE.read_text(encoding="utf-8")
    arabic = guide.split("## Adding the second and third device (sync)", 1)[0]
    assert "sync setting check: all three lines are present" in arabic, (
        "the Arabic install steps do not mention the check the installer prints")
    assert "SYNC_DEVICE_ROLE=secondary" in arabic, (
        "the Arabic install steps do not say what a device other than the main one gets")
    assert "صفحات المزامنة مش هتكون موجودة" in arabic, (
        "the Arabic install steps do not say what happens when the lines are missing")
