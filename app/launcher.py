"""Desktop launcher: the one entry point behind the desktop icon.

Run as ``pythonw -m app.launcher`` with the install folder as working directory (the shortcut sets
it). It checks the launch folder with ``launch_guard``, refuses with a plain Arabic message if it
is wrong, starts the app on 127.0.0.1 only, opens the browser once the server answers, and stops
cleanly when the server stops. It never creates, deletes or changes data, ``.env`` or the database.
"""
from __future__ import annotations

import json
import logging
import logging.handlers
import os
import socket
import sys
import threading
import time
import urllib.request
import webbrowser

from app.startup_message import report

from app import app_window, launch_guard, launcher_text

HOST = "127.0.0.1"
PORT = 8000
URL = f"http://{HOST}:{PORT}"
TITLE = "M.Y. Business Hotel HR"

MSG_PORT_BUSY = "المنفذ 8000 مشغول ببرنامج آخر. لم يبدأ التشغيل. اتصل بمسؤول التشغيل."
MSG_NO_APP_WINDOW = ("تعذّر فتح نافذة البرنامج، فسيُفتح في المتصفح العادي. "
                     "إغلاق الصفحة لا يوقف البرنامج، استخدم أيقونة إيقاف البرنامج.")
MSG_START_FAILED = "تعذّر تشغيل البرنامج. اتصل بمسؤول التشغيل."
MSG_NOT_READY = "البرنامج لم يجهز بعد. تأكد أن قاعدة البيانات تعمل ثم افتح البرنامج مرة أخرى، أو اتصل بمسؤول التشغيل."
LOG_NAME = os.path.join("var", "launcher.log")
# The running program writes its own process id here so scripts\windows\stop.ps1 can find exactly this program
# (a command-line search cannot: a program started with "-m app.launcher" from this folder has no folder in its command line).
PID_NAME = os.path.join("var", "launcher.pid")


def show_message(text: str, *, info: bool = False) -> None:
    """Show ``text`` to the person at the laptop (pythonw has no console). ``info`` uses the information icon."""
    if os.name == "nt":
        try:
            import ctypes

            # MB_OK | (MB_ICONINFORMATION or MB_ICONERROR) | MB_RIGHT | MB_RTLREADING
            ctypes.windll.user32.MessageBoxW(None, text, TITLE, (0x40 if info else 0x10) | 0x80000 | 0x100000)
            return
        except Exception:  # fall through to the log
            pass
    # pythonw has no console: sys.stderr is None, and printing to it raised RuntimeError here, which the caller turned
    # into a generic "could not start" (item 8, 14 Dec 2026).
    report(text)


def port_in_use(host: str = HOST, port: int = PORT) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0


HEALTH_BODY = {"status": "ok"}  # what app.main /health returns when the program answers


def our_app_answers(url: str = URL, timeout: float = 2.0) -> bool:
    """True if the program is already running there: /health answers 200 with exactly the app's OK body.

    Local check only: system proxy settings are ignored, so a proxy that does not bypass 127.0.0.1
    cannot make a running program look absent (and a second copy start).
    """
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(url + "/health", timeout=timeout) as r:
            return r.status == 200 and json.loads(r.read(2048).decode("utf-8")) == HEALTH_BODY
    except Exception:
        return False


def _open_when_ready(open_browser, is_up, deadline_s: float = 60.0, message=None, poll_s: float = 1.0,
                     text=None) -> None:
    end = time.monotonic() + deadline_s
    while time.monotonic() < end:
        if is_up():
            open_browser(URL)
            return
        time.sleep(poll_s)
    if message is not None:
        message(text("not_ready", MSG_NOT_READY) if text else MSG_NOT_READY)


def write_pid_file(install_root, pid: int | None = None) -> bool:
    """Record this process id under the install folder. Never fails the start."""
    try:
        path = os.path.join(os.fspath(install_root), PID_NAME)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="ascii") as f:
            f.write(str(os.getpid() if pid is None else pid))
        return True
    except OSError:
        return False


def remove_pid_file(install_root, pid: int | None = None) -> None:
    """Remove the id file, but only if it still names this process (a newer program may have written its own)."""
    path = os.path.join(os.fspath(install_root), PID_NAME)
    try:
        with open(path, encoding="ascii") as f:
            recorded = f.read().strip()
        if recorded == str(os.getpid() if pid is None else pid):
            os.remove(path)
    except (OSError, ValueError):
        pass


def setup_logging(install_root) -> None:
    """Log to a file under the install folder. Under pythonw there is no console (streams are None)."""
    try:
        path = os.path.join(os.fspath(install_root), LOG_NAME)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        handler = logging.handlers.RotatingFileHandler(path, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
        root_logger = logging.getLogger()
        root_logger.addHandler(handler)
        root_logger.setLevel(logging.INFO)
    except OSError:
        logging.disable(logging.CRITICAL)  # never fail to start because a log file is unwritable


def build_config():
    """uvicorn config that works with no console: log_config=None (the default formatter needs a stream)."""
    import uvicorn

    return uvicorn.Config("app.main:app", host=HOST, port=PORT, log_config=None)


# Mo's decision: closing the app window stops the whole program (WhatsApp, 29 Nov 2026 12:33:20, his reply "2"
# to the explicit question "1 keep running in the background, 2 closing the window stops the whole program").
# To keep it running in the background instead (planned for when the other PCs arrive), set False.
CLOSE_WINDOW_STOPS_PROGRAM = True
# A window process that ends sooner than this is a browser hand-off, not the user closing the window.
MIN_WINDOW_SECONDS = 5.0


def watch_window(proc, stop, *, enabled=None, min_seconds=None, clock=time.monotonic) -> bool:
    """Wait for the window process to end, then call ``stop``. Returns True if ``stop`` was called."""
    log = logging.getLogger(__name__)
    enabled = CLOSE_WINDOW_STOPS_PROGRAM if enabled is None else enabled
    min_seconds = MIN_WINDOW_SECONDS if min_seconds is None else min_seconds
    began = clock()
    proc.wait()
    lived = clock() - began
    if not enabled or stop is None:
        return False
    if lived < min_seconds:
        log.warning("app window process ended after %.1f s (under %.1f s): treated as a browser hand-off, "
                    "the program keeps running; use the stop icon to end it", lived, min_seconds)
        return False
    log.info("app window closed, stopping the program")
    try:
        stop()
    except Exception:
        log.exception("could not stop the program after the window closed")
        return False
    return True


def show_notice(text: str) -> None:
    """A plain notice (information icon), not an error."""
    show_message(text, info=True)


def open_in_window(url: str, install_root=None, stop=None, message=None, lang=None) -> None:
    """Own app window when Edge or Chrome is installed, otherwise the default browser.

    In the fallback the program cannot tell when the page is closed, so it keeps running; the person
    is told so (``message``) and the log records it.
    """
    log = logging.getLogger(__name__)
    proc = app_window.start_window(url, install_root=install_root)
    if proc is None:
        log.warning("no app window: opened the default browser, closing it will not stop the program")
        webbrowser.open(url)
        if message is not None:
            message(launcher_text.text("no_app_window", lang or launcher_text.language(), MSG_NO_APP_WINDOW))
        return
    if stop is not None:
        threading.Thread(target=watch_window, args=(proc, stop), daemon=True).start()
    else:
        # Writer default (not Mo's decision): a window opened while the program was already running
        # never stops it; only the window that started the program does.
        log.info("app window opened for an already running program: closing it will not stop the program")


def run(*, install_root=None, cwd=None, environ=None, serve=None, open_browser=None,
        message=show_message, notice=show_notice, port_busy=port_in_use,
        app_answers=our_app_answers) -> int:
    """Return an exit code: 0 started and stopped normally, 2 refused, 3 failed to start."""
    lang = launcher_text.language(environ)
    t = lambda key, arabic="": launcher_text.text(key, lang, arabic)  # noqa: E731
    holder = {"stop": None}
    if open_browser is None:
        def open_browser(url, _root=install_root):
            open_in_window(url, _root if _root is not None else launch_guard.default_install_root(),
                           stop=holder["stop"], message=notice, lang=lang)
    result = launch_guard.check_launch_context(install_root, cwd, environ)
    if not result.ok:
        message(t(result.code, result.message_ar))
        return 2
    if port_busy():
        if app_answers():  # already running: just bring the browser up, start nothing
            open_browser(URL)
            return 0
        message(t("port_busy", MSG_PORT_BUSY))
        return 2
    if serve is None:
        def serve():
            import uvicorn

            server = uvicorn.Server(build_config())
            holder["stop"] = lambda: setattr(server, "should_exit", True)
            root_for_pid = launch_guard.default_install_root() if install_root is None else install_root
            write_pid_file(root_for_pid)
            try:
                server.run()
            finally:
                remove_pid_file(root_for_pid)
        setup_logging(launch_guard.default_install_root() if install_root is None else install_root)
    threading.Thread(target=_open_when_ready, args=(open_browser, app_answers),
                     kwargs={"message": message, "text": t}, daemon=True).start()
    try:
        serve()
    except SystemExit as e:
        if e.code in (0, None):
            return 0
        message(t("start_failed", MSG_START_FAILED))
        return 3
    except Exception:
        message(t("start_failed", MSG_START_FAILED))
        return 3
    return 0


def main() -> int:
    return run()


if __name__ == "__main__":
    sys.exit(main())
