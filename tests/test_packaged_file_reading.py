"""Item 1 (file reading from the installed copy): the installer ships what reading .xlsx/.xls/.csv needs.
Linux checks only; reading from a real Windows install is not run here."""
import io
import re
import sys
from pathlib import Path

import pytest
from openpyxl import Workbook

from app import attendance_import as ai

ROOT = Path(__file__).resolve().parents[1]
ISS = (ROOT / "installer" / "MYBusinessHotelHR.iss").read_text(encoding="utf-8")
LOCK = (ROOT / "requirements.lock").read_text(encoding="utf-8")
PYPROJECT = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
SETUP = (ROOT / "scripts" / "windows" / "setup.ps1").read_text(encoding="utf-8")


def _xlsx(rows):
    wb = Workbook()
    ws = wb.active
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _lock_block(name):
    m = re.search(rf"^{re.escape(name)}==[\d.]+ \\\n((?:\s+--hash=sha256:[0-9a-f]{{64}}.*\n?)+)", LOCK, re.M)
    return m


@pytest.mark.parametrize("name", ["openpyxl", "xlrd", "et-xmlfile"])
def test_lock_pins_reader_libraries_with_hashes(name):
    assert _lock_block(name), f"{name} must be pinned with sha256 hashes in requirements.lock"


@pytest.mark.parametrize("name", ["openpyxl", "xlrd"])
def test_pyproject_declares_reader_libraries(name):
    assert re.search(rf'"{name}[>=<]', PYPROJECT)


def test_setup_installs_from_the_hashed_lock_only():
    assert "--require-hashes" in SETUP and "requirements.lock" in SETUP


@pytest.mark.parametrize("src", [r"app\*", r"requirements.lock", r"pyproject.toml"])
def test_installer_ships_code_and_lock(src):
    assert f'Source: "{{#SourceRoot}}\\{src}"' in ISS


def test_installer_never_deletes_user_data_on_uninstall():
    assert "UninstallDelete" not in re.sub(r"^;.*$", "", ISS, flags=re.M)


def test_uninstall_stops_the_running_program_first_and_deletes_nothing():
    body = re.sub(r"^;.*$", "", ISS, flags=re.M)
    m = re.search(r"\[UninstallRun\]\s*\n(Filename:.*)", body)
    assert m, "uninstall must run stop.ps1 before files are removed"
    line = m.group(1)
    assert r"scripts\windows\stop.ps1" in line and "runhidden" in line and "waituntilterminated" in line
    assert 'RunOnceId: "' in line
    assert "UninstallDelete" not in body


def test_installer_source_root_is_relative_to_the_script_and_every_source_exists():
    import glob
    body = re.sub(r"^;.*$", "", ISS, flags=re.M)
    assert "__FILE__" not in body, "__FILE__ resolved to a bare backslash on the Windows runner"
    assert re.search(r'^#define SourceRoot "\.\."\s*$', body, re.M)
    script_dir = ROOT / "installer"
    sources = re.findall(r'^Source: "\{#SourceRoot\}\\([^"]+)"', body, re.M)
    assert len(sources) >= 10
    for src in sources:
        pattern = str(script_dir / ".." / src.replace("\\", "/"))
        assert glob.glob(pattern), f"ISCC would find no files for {src}"
    assert "OutputDir=..\\dist" in body


def test_reader_modules_import_in_the_environment():
    import openpyxl, xlrd  # noqa: F401


def test_xlsx_and_csv_rows_load():
    rows = [("A", "B"), ("1", "2")]
    sheets = ai._load_rows(_xlsx(rows), "x.xlsx")
    assert sheets and [tuple(c for c in r) for r in sheets[0][1]][:2] == rows
    csv_sheets = ai._load_rows("A,B\n1,2\n".encode(), "x.csv")
    assert csv_sheets[0][0] == "CSV" and csv_sheets[0][1][1] == ("1", "2")


def test_unsupported_extension_and_garbage_xls_fail_cleanly():
    with pytest.raises(ValueError, match="unsupported_attendance_file_extension"):
        ai._load_rows(b"x", "x.doc")
    with pytest.raises(Exception) as exc:
        ai._load_rows(b"not an xls file", "x.xls")
    assert "Traceback" not in str(exc.value)


def test_missing_xlrd_gives_a_named_error_not_a_crash(monkeypatch):
    monkeypatch.setitem(sys.modules, "xlrd", None)
    with pytest.raises(ValueError, match="legacy_xls_support_not_installed"):
        ai._load_rows(b"x", "x.xls")


# Real legacy .xls (BIFF8), test data only: made once with xlwt, one invented row (SEC-01 / Fayez, no real person).
XLS = ROOT / "tests" / "fixtures_xls" / "attendance_legacy_test.xls"
XLS_ALIASES = {"sec-01": 1}


def test_real_legacy_xls_file_is_read_through_xlrd():
    raw = XLS.read_bytes()
    assert raw[:8] == bytes.fromhex("D0CF11E0A1B11AE1")  # OLE2 container, i.e. a real .xls
    sheets = ai._load_rows(raw, "attendance_legacy_test.xls")
    name, rows, datemode = sheets[0]
    assert name == "Sheet1" and rows[0][:5] == ["AC-No.", "Name", "Date", "Clock In", "Clock Out"]
    assert rows[1][0] == "SEC-01" and rows[1][1] == "Fayez"


def test_real_legacy_xls_parses_to_attendance_events():
    from datetime import date, datetime
    parsed = ai.parse_attendance_workbook(XLS.read_bytes(), "attendance_legacy_test.xls", "program_report", XLS_ALIASES)
    assert parsed["period_start"] == date(2026, 11, 1)
    assert [e["event_type"] for e in parsed["events"]] == ["IN", "OUT"]
    assert parsed["events"][0]["punch_at"] == datetime(2026, 11, 1, 8, 2)
    assert parsed["events"][1]["punch_at"] == datetime(2026, 11, 1, 16, 5)
