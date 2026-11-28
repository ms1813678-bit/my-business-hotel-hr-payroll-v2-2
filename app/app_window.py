"""Open the program in its own window (no tabs, no address bar), not in a normal browser tab.

Uses the Microsoft Edge (built into Windows 10/11) or Google Chrome "app mode" (``--app=URL``).
That gives its own taskbar entry and window, with a separate profile folder under ``var`` so it
never touches the user's normal browser profile or tabs. No new dependency and no download.
If neither browser is found, the caller falls back to the default browser.

Only 127.0.0.1 URLs are opened. Nothing here reads or writes application data.
"""
from __future__ import annotations

import logging
import ntpath
import os
import re
import subprocess
from urllib.parse import urlparse

log = logging.getLogger(__name__)

PROFILE_DIR = os.path.join("var", "window-profile")
_APP_PATHS = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths"
_EXE_NAMES = ("msedge.exe", "chrome.exe")
_RELATIVE = (
    os.path.join("Microsoft", "Edge", "Application", "msedge.exe"),
    os.path.join("Google", "Chrome", "Application", "chrome.exe"),
)


def candidate_paths(environ=None) -> list[str]:
    env = os.environ if environ is None else environ
    roots = [env.get(k) for k in ("ProgramFiles(x86)", "ProgramFiles", "LocalAppData")]
    return [os.path.join(r, rel) for rel in _RELATIVE for r in roots if r]


def registry_paths(read_default=None) -> list[str]:
    """Browser paths from the Windows "App Paths" registry keys (Edge first, then Chrome).

    ``read_default(hive, subkey)`` returns the key's default value or None; it is injectable so the
    lookup is testable without Windows. Without winreg (not Windows) the list is empty.
    """
    if read_default is None:
        try:
            import winreg
        except ImportError:
            return []

        def read_default(hive, subkey):
            try:
                with winreg.OpenKey(getattr(winreg, hive), subkey) as k:
                    return winreg.QueryValueEx(k, None)[0]
            except OSError:
                return None
    found = []
    for exe in _EXE_NAMES:
        for hive in ("HKEY_LOCAL_MACHINE", "HKEY_CURRENT_USER"):
            try:
                value = read_default(hive, _APP_PATHS + "\\" + exe)
            except Exception:  # a registry problem must never stop the launcher
                value = None
            if isinstance(value, str) and value.strip():
                found.append(value.strip().strip('"'))
    return found


def _install_roots(environ=None) -> list[str]:
    env = os.environ if environ is None else environ
    return [r for r in (env.get(k) for k in ("ProgramFiles(x86)", "ProgramFiles", "LocalAppData")) if r]


def _under_roots(path: str, roots: list[str]) -> bool:
    """True if ``path`` is inside one of ``roots`` (Windows rules: case-insensitive, ``..`` resolved)."""
    norm = ntpath.normcase(ntpath.normpath(path))
    for root in roots:
        base = ntpath.normcase(ntpath.normpath(root)).rstrip("\\")
        if base and norm.startswith(base + "\\"):
            return True
    return False


def find_browser(environ=None, exists=os.path.isfile, registry=registry_paths) -> str | None:
    """Known install folders first, then the registry. Logs which one was used or why none was."""
    for path in candidate_paths(environ):
        if exists(path):
            return path
    roots = _install_roots(environ)
    for path in registry():
        if ntpath.basename(path).lower() not in _EXE_NAMES:
            continue
        if not _under_roots(path, roots):
            log.warning("registry browser path ignored (outside Program Files / LocalAppData): %s", path)
            continue
        if exists(path):
            log.info("browser found through the registry: %s", path)
            return path
    log.warning("no Edge or Chrome found in known folders or the registry")
    return None


_LOCAL_URL = re.compile(r"^http://(127\.0\.0\.1|localhost):\d{1,5}(/[A-Za-z0-9._~/-]*)?$", re.ASCII)


def is_local_url(url: str) -> bool:
    """Strict: plain http, loopback host, a port, and a plain path. Anything odd is refused."""
    try:
        if not isinstance(url, str) or _LOCAL_URL.fullmatch(url) is None:
            return False
        p = urlparse(url)
        return p.hostname in ("127.0.0.1", "localhost") and p.port is not None and p.username is None
    except ValueError:
        return False


def build_command(browser: str, url: str, profile_dir: str) -> list[str]:
    return [browser, f"--app={url}", f"--user-data-dir={profile_dir}", "--no-first-run",
            "--no-default-browser-check", "--window-size=1366,850",
            # Without this the browser can keep running after the last window closes, and then
            # "close the window = stop the program" would never fire.
            "--disable-background-mode"]


def start_window(url: str, *, install_root=None, environ=None, exists=os.path.isfile,
                 popen=subprocess.Popen):
    """Start the app window and return its process, or None (caller uses the default browser)."""
    if not is_local_url(url):
        return None
    browser = find_browser(environ, exists)
    if browser is None:
        return None
    root = os.fspath(install_root) if install_root is not None else os.getcwd()
    try:
        return popen(build_command(browser, url, os.path.join(root, PROFILE_DIR)), close_fds=True)
    except OSError:
        log.warning("could not start the app window", exc_info=True)
        return None


def open_window(url: str, **kwargs) -> bool:
    """Return True if an app window was started; False means the caller should use the default browser."""
    return start_window(url, **kwargs) is not None
