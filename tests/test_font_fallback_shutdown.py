"""The count of documents printed without the bundled Arabic font is written when the server stops, not by atexit.

atexit does not run for the server: uvicorn stops on SIGTERM, closes cleanly and re-raises the signal, so the process
ends with 143 and no handler fires (measured 15 Dec 2026). A test on the shutdown function alone would have passed
while the server wrote nothing, so this starts the application under uvicorn, stops it with SIGTERM and reads what it
wrote.
"""
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def _wait_for_port(port: int, timeout: float = 45.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with socket.socket() as probe:
            probe.settimeout(0.5)
            if probe.connect_ex(("127.0.0.1", port)) == 0:
                return True
        time.sleep(0.25)
    return False


@pytest.mark.skipif(sys.platform == "win32", reason="SIGTERM to a child process is a POSIX check")
def test_a_stopped_server_writes_the_fallback_count(tmp_path):
    bootstrap = tmp_path / "serve_without_the_font.py"
    bootstrap.write_text(
        "from pathlib import Path\n"
        "from app import reports\n"
        "reports.BUNDLED_ARABIC_FONT = Path('/nonexistent/IBMPlexSansArabic-Regular.ttf')\n"
        "reports.note_document_start()\n"
        "reports._pdf_font_name()          # one document printed without the bundled font\n"
        "from app.main import app          # noqa: E402  the application the launcher starts\n",
        encoding="utf-8",
    )
    port = _free_port()
    environment = dict(os.environ)
    environment.update({
        "PYTHONPATH": str(ROOT) + os.pathsep + str(tmp_path),
        "APP_ENV": "test",
        "DATABASE_URL": "postgresql+psycopg://postgres@127.0.0.1:55432/lig_iso",
        "SESSION_SECRET": "x0123456789abcdef0123456789abcdef",
        "PYTHONIOENCODING": "utf-8",
    })
    log = tmp_path / "server.log"
    with log.open("w", encoding="utf-8") as handle:
        server = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "serve_without_the_font:app", "--host", "127.0.0.1",
             "--port", str(port), "--log-level", "warning"],
            cwd=str(ROOT), env=environment,   # the application mounts app/static relative to the working directory
            stdout=handle, stderr=subprocess.STDOUT, text=True,
        )
        try:
            assert _wait_for_port(port), "the application never started listening"
            server.terminate()                      # SIGTERM, the way the launcher and the task manager stop it
            server.wait(timeout=60)
        finally:
            if server.poll() is None:
                server.kill()
                server.wait(timeout=30)
    output = log.read_text(encoding="utf-8", errors="replace")
    # A signal-terminated process reports -15 to Python and 143 to a shell; uvicorn re-raises the signal it caught.
    assert server.returncode in (-15, 143), (server.returncode, output[-800:])
    assert "the bundled Arabic font is missing" in output, output[-800:]
    assert "1 document(s) printed with a device font instead" in output, output[-800:]
