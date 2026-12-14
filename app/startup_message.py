"""Say a startup refusal to the person at the laptop, even when the program has no console.

Two ways the sentence that explains a failed start never arrived on Windows (item 8, 14 Dec 2026):

- the installer pipes a Python step's output, and Python writing to a pipe uses the ANSI code page, so an Arabic
  refusal raised UnicodeEncodeError instead of printing and the installer blamed the database;
- the desktop icon runs pythonw, which has no console at all: sys.stderr is None, so `print(..., file=sys.stderr)`
  raised RuntimeError and the launcher showed a generic "could not start".

One helper for both: write to stderr in UTF-8 with errors replaced when there is a stream, and otherwise write the
same text to var/launcher.log and show it in a message box, so the reason survives where nobody can read a console.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

LOG_PATH = Path("var") / "launcher.log"
TITLE = "M.Y. Business Hotel"


def _log(text: str) -> None:
    """Append the message to the launcher log. A log that cannot be written must never hide the message."""
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(LOG_PATH, "a", encoding="utf-8") as handle:
            handle.write(text.rstrip() + "\n")
    except OSError:
        pass


def _dialogs_allowed() -> bool:
    """Whether a message box may be shown here.

    A message box is modal: it waits for a person to click it. On a machine with nobody at the keyboard that is not a
    message, it is a hang - the CI session that runs this suite on Windows was killed at its 1500 s cap inside the test
    for this path (14 Dec 2026). So the box is shown only where a person can be: never under the test suite, and never
    when MYHOTEL_NO_DIALOG asks for silence.
    """
    if os.environ.get("MYHOTEL_NO_DIALOG") == "1":
        return False
    return os.environ.get("PYTEST_CURRENT_TEST") is None


def _message_box(text: str) -> None:
    if sys.platform != "win32" or not _dialogs_allowed():
        return
    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, text, TITLE, 0x10 | 0x80000 | 0x100000)
    except Exception:
        pass


def report(text: str) -> None:
    """Show `text` to the person: stderr when there is one, the log and a message box when there is not."""
    stream = sys.stderr
    if stream is None:
        _log(text)
        _message_box(text)
        return
    reconfigure = getattr(stream, "reconfigure", None)
    if reconfigure is not None:
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            pass
    try:
        print(text, file=stream)
    except (UnicodeEncodeError, OSError, ValueError):
        # A console that cannot take the sentence still gets it in the log rather than a second traceback.
        _log(text)
