"""A startup refusal reaches the person on Windows, with a console, through a pipe, or with none at all (item 8).

Three ways it used to be lost: the installer pipes every Python step, so an Arabic refusal raised UnicodeEncodeError
and the installer blamed the database; the desktop icon runs pythonw, where sys.stderr is None and printing to it raised
RuntimeError, so the launcher showed a generic "could not start"; and an unknown .env key turned that warning into a
failed start. One helper now carries the sentence to stderr, the launcher log, or a message box.
"""
import io
import re
import sys
from pathlib import Path

from app import startup_message


def test_a_piped_stream_that_cannot_take_arabic_still_says_it(tmp_path, monkeypatch):
    """A cp1252 pipe is what the installer gives Python; the sentence must not raise."""
    log = tmp_path / "launcher.log"
    monkeypatch.setattr(startup_message, "LOG_PATH", log)
    raw = io.BytesIO()
    piped = io.TextIOWrapper(raw, encoding="cp1252", errors="strict", write_through=True)
    monkeypatch.setattr(sys, "stderr", piped)
    startup_message.report("لا يمكن تشغيل البرنامج: إعدادات التشغيل غير صحيحة.")
    written = raw.getvalue().decode("utf-8", errors="replace")
    assert "لا يمكن تشغيل البرنامج" in written


def test_no_console_writes_the_log_instead_of_raising(tmp_path, monkeypatch):
    """pythonw has no console: sys.stderr is None, and the reason has to land somewhere readable."""
    log = tmp_path / "var" / "launcher.log"
    monkeypatch.setattr(startup_message, "LOG_PATH", log)
    monkeypatch.setattr(sys, "stderr", None)
    startup_message.report("تحذير: المفتاح SYNC-DEVICE-ROLE في ملف .env غير معروف للنظام")
    assert log.exists()
    assert "SYNC-DEVICE-ROLE" in log.read_text(encoding="utf-8")


def test_a_message_box_is_never_opened_under_the_test_suite(monkeypatch):
    """The box is modal, so on a runner with nobody at the keyboard it hangs instead of reporting.

    This is the failure that killed a Windows CI session at its 1500 s cap on 14 Dec 2026: the test for the no-console
    path set sys.stderr to None, the helper opened a message box, and nothing ever clicked it.
    """
    monkeypatch.setenv("PYTEST_CURRENT_TEST", "tests/test_startup_message.py::test")
    monkeypatch.delenv("MYHOTEL_NO_DIALOG", raising=False)
    assert startup_message._dialogs_allowed() is False
    monkeypatch.setenv("MYHOTEL_NO_DIALOG", "1")
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    assert startup_message._dialogs_allowed() is False
    monkeypatch.delenv("MYHOTEL_NO_DIALOG", raising=False)
    assert startup_message._dialogs_allowed() is True


def test_the_no_console_path_opens_the_box_only_when_a_person_can_click_it(tmp_path, monkeypatch):
    """The chain that hung the Windows session, measured without opening a box.

    With no console the helper's only way to show the sentence is the message box. That call is what waited 25 minutes
    on a runner; here a spy stands in for it, so the test can say exactly when it would be called.
    """
    import ctypes

    log = tmp_path / "var" / "launcher.log"
    monkeypatch.setattr(startup_message, "LOG_PATH", log)
    monkeypatch.setattr(sys, "stderr", None)
    monkeypatch.setattr(sys, "platform", "win32")
    opened = []
    monkeypatch.setattr(ctypes, "windll", type("W", (), {"user32": type("U", (), {
        "MessageBoxW": staticmethod(lambda *a: opened.append(a))})}), raising=False)

    # Under the test suite the box is skipped and the sentence goes to the log.
    monkeypatch.setenv("PYTEST_CURRENT_TEST", "tests/test_startup_message.py::test")
    monkeypatch.delenv("MYHOTEL_NO_DIALOG", raising=False)
    startup_message.report("لا يمكن تشغيل البرنامج")
    assert opened == [] and "لا يمكن تشغيل البرنامج" in log.read_text(encoding="utf-8")

    # With nobody running a test and no silence asked for, the box is what shows it.
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    startup_message.report("تحذير")
    assert len(opened) == 1


def test_the_config_refusal_uses_the_helper_not_a_bare_print():
    """The refusal and the unknown-key warning both go through the helper, so neither can raise on a piped stream."""
    source = Path("app/config.py").read_text(encoding="utf-8")
    assert "from app.startup_message import report" in source
    assert "file=sys.stderr" not in source
    launcher = Path("app/launcher.py").read_text(encoding="utf-8")
    assert "from app.startup_message import report" in launcher


def test_the_installer_makes_python_write_utf8_before_it_runs_python():
    """The installer pipes every step, so the code page has to be out of the picture before the first Python call."""
    script = Path("scripts/windows/setup.ps1").read_text(encoding="utf-8-sig")
    lines = script.splitlines()
    utf8_line = next(i for i, line in enumerate(lines) if "PYTHONUTF8" in line)
    python_lines = [i for i, line in enumerate(lines)
                    if re.search(r"\bpython(w)?(\.exe)?\b", line, re.I) and not line.lstrip().startswith("#")
                    and "PYTHONUTF8" not in line]
    assert python_lines, "the installer is expected to run Python"
    assert utf8_line < min(python_lines), (utf8_line, min(python_lines))
