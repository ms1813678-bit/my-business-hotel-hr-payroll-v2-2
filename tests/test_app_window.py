import os

from app import app_window, launcher


def test_finds_edge_before_chrome():
    env = {"ProgramFiles(x86)": "C:/pf86", "ProgramFiles": "C:/pf"}
    paths = app_window.candidate_paths(env)
    assert "msedge.exe" in paths[0] and "chrome.exe" in paths[-1]
    edge = os.path.join("C:/pf86", "Microsoft", "Edge", "Application", "msedge.exe")
    assert app_window.find_browser(env, exists=lambda p: p == edge) == edge


def test_none_when_no_browser():
    assert app_window.find_browser({"ProgramFiles": "C:/pf"}, exists=lambda p: False) is None


def test_command_is_app_mode_with_own_profile():
    cmd = app_window.build_command("b.exe", "http://127.0.0.1:8000", "P")
    assert cmd[0] == "b.exe" and "--app=http://127.0.0.1:8000" in cmd and "--user-data-dir=P" in cmd


def test_opens_window_with_profile_under_install_root(tmp_path):
    calls = []
    ok = app_window.open_window("http://127.0.0.1:8000", install_root=tmp_path, environ={"ProgramFiles": "X"},
                                exists=lambda p: True, popen=lambda c, **k: calls.append(c) or object())
    assert ok and calls[0][2] == f"--user-data-dir={tmp_path / 'var' / 'window-profile'}"


def test_refuses_non_local_url():
    calls = []
    assert not app_window.open_window("http://example.com", environ={"ProgramFiles": "X"}, exists=lambda p: True,
                                      popen=lambda c, **k: calls.append(c))
    assert not calls


def test_falls_back_when_no_browser_or_start_fails():
    assert not app_window.open_window("http://127.0.0.1:8000", environ={}, exists=lambda p: True)

    def boom(*a, **k):
        raise OSError("x")
    assert not app_window.open_window("http://127.0.0.1:8000", environ={"ProgramFiles": "X"},
                                      exists=lambda p: True, popen=boom)


def test_launcher_uses_default_browser_when_no_window(monkeypatch):
    opened = []
    monkeypatch.setattr(app_window, "start_window", lambda *a, **k: None)
    monkeypatch.setattr(launcher.webbrowser, "open", lambda u: opened.append(u))
    launcher.open_in_window("http://127.0.0.1:8000")
    assert opened == ["http://127.0.0.1:8000"]


class _Proc:
    def wait(self):
        pass


def _clock(*ts):
    it = iter(ts)
    return lambda: next(it)


def test_window_close_stops_program():
    stopped = []
    assert launcher.watch_window(_Proc(), lambda: stopped.append(1), enabled=True, min_seconds=5, clock=_clock(0, 30))
    assert stopped == [1]


def test_quick_exit_is_handoff_not_close():
    stopped = []
    assert not launcher.watch_window(_Proc(), lambda: stopped.append(1), enabled=True, min_seconds=5, clock=_clock(0, 1))
    assert not stopped


def test_switch_off_keeps_running():
    stopped = []
    assert not launcher.watch_window(_Proc(), lambda: stopped.append(1), enabled=False, min_seconds=5, clock=_clock(0, 99))
    assert not stopped


def test_default_is_close_stops():
    assert launcher.CLOSE_WINDOW_STOPS_PROGRAM is True


def test_open_in_window_starts_watcher(monkeypatch):
    seen = []
    monkeypatch.setattr(app_window, "start_window", lambda *a, **k: _Proc())
    monkeypatch.setattr(launcher, "watch_window", lambda proc, stop: seen.append(stop))
    launcher.open_in_window("http://127.0.0.1:8000", stop=lambda: None)
    import time as _t
    for _ in range(50):
        if seen:
            break
        _t.sleep(0.02)
    assert len(seen) == 1


def test_no_stop_callable_no_watcher(monkeypatch):
    monkeypatch.setattr(app_window, "start_window", lambda *a, **k: _Proc())
    monkeypatch.setattr(launcher, "watch_window", lambda *a: (_ for _ in ()).throw(AssertionError))
    launcher.open_in_window("http://127.0.0.1:8000", stop=None)


import pytest


@pytest.mark.parametrize("url", [
    "http://evil.com\\@127.0.0.1:8000", "http://user:pw@127.0.0.1:8000", "http://127.0.0.1:8000/a b",
    "http://127.0.0.1:8000/\nx", "http://127.0.0.1:8000\n", "http://127.0.0.1", "https://127.0.0.1:8000",
    "http://127.0.0.1:99999999999999", "http://\u0661\u0662\u0667.0.0.1:8000", "http://127.0.0.1:8000/?q=1",
    "http://127.0.0.1.evil.com:8000", "http://[::1]:8000", "", None,
])
def test_is_local_url_refuses_odd_urls(url):
    assert app_window.is_local_url(url) is False


@pytest.mark.parametrize("url", ["http://127.0.0.1:8000", "http://localhost:8000/", "http://127.0.0.1:8000/health"])
def test_is_local_url_accepts_plain_local(url):
    assert app_window.is_local_url(url) is True


def test_start_window_falls_back_instead_of_raising():
    assert app_window.start_window("http://127.0.0.1:99999999999999\n", environ={"ProgramFiles": "X"},
                                   exists=lambda p: True, popen=lambda *a, **k: object()) is None


# ---- v4 additions: registry lookup, logging, favicon, run() wiring --------------------------------
import logging
import threading
import time
from pathlib import Path

from tests.test_launch_guard import make_root


def test_registry_paths_edge_first_and_cleaned():
    table = {
        ("HKEY_LOCAL_MACHINE", app_window._APP_PATHS + "\\msedge.exe"): '"D:\\Edge\\msedge.exe"',
        ("HKEY_CURRENT_USER", app_window._APP_PATHS + "\\chrome.exe"): "E:\\C\\chrome.exe",
        ("HKEY_LOCAL_MACHINE", app_window._APP_PATHS + "\\chrome.exe"): 5,
    }
    got = app_window.registry_paths(lambda h, k: table.get((h, k)))
    assert got == ["D:\\Edge\\msedge.exe", "E:\\C\\chrome.exe"]


def test_registry_errors_never_raise():
    def boom(h, k):
        raise RuntimeError("x")
    assert app_window.registry_paths(boom) == []


def test_find_browser_uses_registry_when_folders_miss(caplog):
    caplog.set_level(logging.INFO)
    edge = "D:\\Apps\\Edge\\msedge.exe"
    got = app_window.find_browser({"ProgramFiles": "D:\\Apps"}, exists=lambda p: p == edge,
                                  registry=lambda: [edge])
    assert got == edge and "registry" in caplog.text


def test_registry_path_must_be_a_browser_exe():
    assert app_window.find_browser({"ProgramFiles": "C:\\x"}, exists=lambda p: p == "C:\\x\\evil.exe",
                                   registry=lambda: ["C:\\x\\evil.exe"]) is None


def test_no_browser_is_logged(caplog):
    caplog.set_level(logging.WARNING)
    assert app_window.find_browser({}, exists=lambda p: False, registry=lambda: []) is None
    assert "no Edge or Chrome" in caplog.text


def test_command_disables_background_mode():
    assert "--disable-background-mode" in app_window.build_command("b.exe", "http://127.0.0.1:8000", "P")


def test_login_base_and_recover_link_the_hotel_icon():
    """The tab icon is the hotel's own icon since Mo, 10 Dec 2026, through Main: the vendor logo left the product."""
    root = Path(__file__).resolve().parents[1]
    assert (root / "app" / "static" / "hotel.ico").is_file()
    for name in ("base", "login", "recover"):
        html = (root / "app" / "templates" / f"{name}.html").read_text(encoding="utf-8")
        assert '<link rel="icon" type="image/x-icon" href="/static/hotel.ico">' in html, name


def test_stop_raising_is_contained_and_reported(caplog):
    def bad():
        raise RuntimeError("no")
    caplog.set_level(logging.INFO)
    assert launcher.watch_window(_Proc(), bad, enabled=True, min_seconds=5, clock=_clock(0, 30)) is False
    assert "could not stop" in caplog.text


def test_early_exit_hand_off_is_logged(caplog):
    caplog.set_level(logging.WARNING)
    launcher.watch_window(_Proc(), lambda: None, enabled=True, min_seconds=5, clock=_clock(0, 1))
    assert "hand-off" in caplog.text


def test_fallback_browser_tells_the_person(monkeypatch):
    opened, said = [], []
    monkeypatch.setattr(app_window, "start_window", lambda *a, **k: None)
    monkeypatch.setattr(launcher.webbrowser, "open", opened.append)
    launcher.open_in_window("http://127.0.0.1:8000", message=said.append)
    assert opened == ["http://127.0.0.1:8000"] and said == [launcher.MSG_NO_APP_WINDOW]


class _FakeServer:
    """Stands in for uvicorn.Server: run() returns once should_exit is set (or after a timeout)."""
    last = None

    def __init__(self, config):
        self.should_exit = False
        self.exited_by_flag = None
        _FakeServer.last = self

    def run(self):
        end = time.monotonic() + 5
        while time.monotonic() < end and not self.should_exit:
            time.sleep(0.01)
        self.exited_by_flag = self.should_exit


def _answers_after_start():
    """Like the real program: /health only answers once the server object exists and runs."""
    began = time.monotonic()
    return lambda: time.monotonic() - began > 0.2


def _wire(monkeypatch, tmp_path, *, port_busy=False, close_stops=True):
    """Drive launcher.run() through its real default path with a fake server and a fake window."""
    import uvicorn
    monkeypatch.setattr(uvicorn, "Server", _FakeServer)
    monkeypatch.setattr(launcher, "build_config", lambda: object())
    monkeypatch.setattr(launcher, "setup_logging", lambda root: None)
    monkeypatch.setattr(launcher, "CLOSE_WINDOW_STOPS_PROGRAM", close_stops)
    monkeypatch.setattr(launcher, "MIN_WINDOW_SECONDS", 0.0)
    release = threading.Event()
    _FakeServer.last = None

    class Win:
        def wait(self):
            release.wait(5)

    monkeypatch.setattr(app_window, "start_window", lambda *a, **k: Win())
    root = make_root(tmp_path)
    return root, release


def test_run_default_path_window_close_stops_server(monkeypatch, tmp_path):
    root, release = _wire(monkeypatch, tmp_path)
    threading.Timer(0.3, release.set).start()
    code = launcher.run(install_root=root, cwd=root, environ={}, message=lambda m: None,
                        port_busy=lambda: False, app_answers=_answers_after_start())
    assert code == 0 and _FakeServer.last.exited_by_flag is True


def test_run_default_path_with_switch_off_keeps_server(monkeypatch, tmp_path):
    root, release = _wire(monkeypatch, tmp_path, close_stops=False)
    threading.Timer(0.3, release.set).start()
    launcher.run(install_root=root, cwd=root, environ={}, message=lambda m: None,
                 port_busy=lambda: False, app_answers=_answers_after_start())
    assert _FakeServer.last.exited_by_flag is False  # only the fake's own 5 s timeout ended it


def test_run_second_launch_opens_window_but_never_stops(monkeypatch, tmp_path):
    root, release = _wire(monkeypatch, tmp_path)
    release.set()
    started = []
    monkeypatch.setattr(app_window, "start_window", lambda *a, **k: started.append(1) or object())
    watchers = []
    monkeypatch.setattr(launcher, "watch_window", lambda *a, **k: watchers.append(1))
    code = launcher.run(install_root=root, cwd=root, environ={}, message=lambda m: None,
                        port_busy=lambda: True, app_answers=lambda: True)
    time.sleep(0.1)
    assert code == 0 and started == [1] and watchers == []


import pytest


@pytest.mark.parametrize("path", [
    "C:\\Users\\Public\\msedge.exe",            # outside the allowed folders
    "C:\\Program Files\\..\\Temp\\msedge.exe",  # .. escape
    "C:\\Program Files Evil\\msedge.exe",         # prefix lookalike
    "C:\\Program Files",                           # the folder itself
])
def test_registry_path_outside_install_roots_is_ignored(path, caplog):
    caplog.set_level(logging.WARNING)
    env = {"ProgramFiles": "C:\\Program Files", "ProgramFiles(x86)": "C:\\Program Files (x86)",
           "LocalAppData": "C:\\Users\\hotel\\AppData\\Local"}
    assert app_window.find_browser(env, exists=lambda p: p == path, registry=lambda: [path]) is None


@pytest.mark.parametrize("path", [
    "c:\\program files\\Microsoft\\Edge\\Application\\msedge.exe",
    "C:\\Program Files (x86)\\X\\chrome.exe",
    "C:\\Users\\hotel\\AppData\\Local\\Google\\Chrome\\Application\\chrome.exe",
])
def test_registry_path_inside_install_roots_is_accepted(path):
    env = {"ProgramFiles": "C:\\Program Files", "ProgramFiles(x86)": "C:\\Program Files (x86)",
           "LocalAppData": "C:\\Users\\hotel\\AppData\\Local"}
    assert app_window.find_browser(env, exists=lambda p: p == path, registry=lambda: [path]) == path


def test_registry_ignored_when_no_roots_known():
    assert app_window.find_browser({}, exists=lambda p: p == "C:\\Program Files\\E\\msedge.exe",
                                   registry=lambda: ["C:\\Program Files\\E\\msedge.exe"]) is None


def test_notice_uses_information_icon(monkeypatch):
    seen = []
    monkeypatch.setattr(launcher, "show_message", lambda text, info=False: seen.append((text, info)))
    launcher.show_notice("x")
    assert seen == [("x", True)]


def test_message_text_is_true_for_every_fallback_cause():
    t = launcher.MSG_NO_APP_WINDOW
    assert "تعذّر فتح نافذة البرنامج" in t and "المتصفح العادي" in t and "إيقاف البرنامج" in t
    assert "لم يُعثر" not in t  # does not claim only "no browser found"


def test_run_default_fallback_path_delivers_the_notice(monkeypatch, tmp_path):
    root = make_root(tmp_path)
    monkeypatch.setattr(app_window, "start_window", lambda *a, **k: None)
    opened, notices, errors = [], [], []
    monkeypatch.setattr(launcher.webbrowser, "open", opened.append)
    got = threading.Event()
    notices_append = lambda m: (notices.append(m), got.set())
    code = launcher.run(install_root=root, cwd=root, environ={}, message=errors.append, notice=notices_append,
                        serve=lambda: got.wait(5), port_busy=lambda: False, app_answers=lambda: True)
    assert code == 0 and got.is_set()
    assert notices == [launcher.MSG_NO_APP_WINDOW] and errors == [] and opened == ["http://127.0.0.1:8000"]


def test_run_default_path_stop_raising_is_contained(monkeypatch, tmp_path, caplog):
    caplog.set_level(logging.INFO)
    root, release = _wire(monkeypatch, tmp_path)

    class Boom(_FakeServer):
        attempted = threading.Event()

        def __init__(self, config):
            _FakeServer.last = self

        @property
        def should_exit(self):
            return False

        @should_exit.setter
        def should_exit(self, value):
            Boom.attempted.set()
            raise RuntimeError("cannot stop")

        def run(self):
            Boom.attempted.wait(8)
            time.sleep(0.3)  # let the watcher thread write its log line
    import uvicorn
    monkeypatch.setattr(uvicorn, "Server", Boom)
    threading.Timer(0.3, release.set).start()
    code = launcher.run(install_root=root, cwd=root, environ={}, message=lambda m: None,
                        notice=lambda m: None, port_busy=lambda: False, app_answers=_answers_after_start())
    assert code == 0
    assert "could not stop the program" in caplog.text


# ---- mutation survivors from the v5 audit ---------------------------------------------------------
@pytest.mark.parametrize("url", [
    "http://evil.com:8000", "http://127.0.0.1:123456", "http://127.0.0.1:8000000000",
    "http://127.0.0.1:\u0668\u0660\u0660\u0660", "http://127.0.0.1:99999", "http://localhost.evil.com:80",
])
def test_is_local_url_refuses_more_odd_urls(url):
    assert app_window.is_local_url(url) is False


def test_out_of_range_port_does_not_raise():
    assert app_window.is_local_url("http://127.0.0.1:99999") is False
    assert app_window.start_window("http://127.0.0.1:99999", environ={"ProgramFiles": "X"},
                                   exists=lambda p: True, popen=lambda *a, **k: object()) is None


def test_registry_hklm_is_read_before_hkcu():
    seen = []

    def read(hive, key):
        seen.append(hive)
        return None
    app_window.registry_paths(read)
    assert seen[:2] == ["HKEY_LOCAL_MACHINE", "HKEY_CURRENT_USER"]


def test_registry_machine_value_wins_over_user_value():
    table = {("HKEY_LOCAL_MACHINE", app_window._APP_PATHS + "\\msedge.exe"): "C:\\A\\msedge.exe",
             ("HKEY_CURRENT_USER", app_window._APP_PATHS + "\\msedge.exe"): "C:\\B\\msedge.exe"}
    assert app_window.registry_paths(lambda h, k: table.get((h, k)))[:2] == ["C:\\A\\msedge.exe", "C:\\B\\msedge.exe"]


def test_window_close_is_logged_as_stop(caplog):
    caplog.set_level(logging.INFO)
    assert launcher.watch_window(_Proc(), lambda: None, enabled=True, min_seconds=5, clock=_clock(0, 30))
    assert "app window closed, stopping the program" in caplog.text


def test_default_min_window_seconds_is_a_real_threshold():
    assert launcher.MIN_WINDOW_SECONDS >= 3.0
    stopped = []
    assert not launcher.watch_window(_Proc(), lambda: stopped.append(1), enabled=True, clock=_clock(0, 1.0))
    assert not stopped


def test_notice_calls_messagebox_with_information_icon(monkeypatch):
    import types
    calls = []
    fake_user32 = types.SimpleNamespace(MessageBoxW=lambda h, t, c, f: calls.append(f))
    fake_ctypes = types.SimpleNamespace(windll=types.SimpleNamespace(user32=fake_user32))
    monkeypatch.setattr(launcher.os, "name", "nt")
    monkeypatch.setitem(__import__("sys").modules, "ctypes", fake_ctypes)
    launcher.show_notice("n")
    launcher.show_message("e")
    assert calls[0] & 0x40 and not calls[0] & 0x10
    assert calls[1] & 0x10 and not calls[1] & 0x40


def test_stop_script_closes_only_the_own_profile_window():
    root = Path(__file__).resolve().parents[1]
    ps = (root / "scripts" / "windows" / "stop.ps1").read_text(encoding="utf-8")
    assert "var\\window-profile" in ps and "--user-data-dir=" in ps
    assert "msedge.exe" in ps and "chrome.exe" in ps and "pythonw.exe" in ps
    assert "Stop-Process" in ps and "Remove-Item" not in ps


def test_installer_puts_the_program_and_the_backups_under_the_hotel_folder():
    # Mo, 22 Nov 2026 19:27: program, database and backups live in C:\HotelHR, admin-only from Windows. Writing
    # under C:\ needs elevation, so the per-user install is gone on purpose (Main, 8 Dec 2026).
    root = Path(__file__).resolve().parents[1]
    iss = (root / "installer" / "MYBusinessHotelHR.iss").read_text(encoding="utf-8")
    assert "DefaultDirName=C:\\HotelHR\\program" in iss
    assert "PrivilegesRequired=admin" in iss and "PrivilegesRequired=lowest" not in iss
    assert 'Name: "C:\\HotelHR\\backups"' in iss
    # The wizard follows the Windows display language: Arabic on the hotel laptop, English elsewhere. Inno Setup
    # 6.5.0+ ships the official Arabic translation; the runner image carries 6.7.1.
    assert 'MessagesFile: "compiler:Languages\\Arabic.isl"' in iss
    assert 'MessagesFile: "compiler:Default.isl"' in iss
    workflow = (root / ".github" / "workflows" / "windows-installer-compile.yml").read_text(encoding="utf-8")
    assert '$app = "C:\\HotelHR\\program"' in workflow
    guide = (root / "docs" / "WINDOWS_INSTALL.md").read_text(encoding="utf-8")
    assert "C:\\HotelHR\\program" in guide and "C:\\HotelHR\\pgdata" in guide
