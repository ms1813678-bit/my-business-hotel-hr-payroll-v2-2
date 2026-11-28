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
