"""Launcher lifecycle with fakes: window close, quick hand-off, failing stop, repeated launches.

No real server, no real window, no data. Covers what runs on the hotel laptop between start and stop.
"""
import threading

from app import launcher as lc
from tests.test_launcher import _run


class FakeProc:
    def __init__(self):
        self.waited = 0

    def wait(self):
        self.waited += 1


def _clock(*values):
    it = iter(values)
    return lambda: next(it)


def test_window_closed_after_real_use_stops_the_program():
    stopped = []
    assert lc.watch_window(FakeProc(), lambda: stopped.append(1), enabled=True, min_seconds=5.0,
                           clock=_clock(100.0, 160.0)) is True
    assert stopped == [1]


def test_window_gone_within_seconds_is_a_browser_handoff_and_keeps_running():
    stopped = []
    assert lc.watch_window(FakeProc(), lambda: stopped.append(1), enabled=True, min_seconds=5.0,
                           clock=_clock(100.0, 101.0)) is False
    assert stopped == []


def test_exactly_at_the_minimum_counts_as_closed_by_the_person():
    stopped = []
    assert lc.watch_window(FakeProc(), lambda: stopped.append(1), enabled=True, min_seconds=5.0,
                           clock=_clock(100.0, 105.0)) is True
    assert stopped == [1]


def test_stop_disabled_never_stops():
    stopped = []
    assert lc.watch_window(FakeProc(), lambda: stopped.append(1), enabled=False, min_seconds=5.0,
                           clock=_clock(0.0, 999.0)) is False
    assert stopped == []


def test_failing_stop_is_logged_not_raised():
    def broken():
        raise RuntimeError("cannot stop")

    assert lc.watch_window(FakeProc(), broken, enabled=True, min_seconds=5.0, clock=_clock(0.0, 60.0)) is False


def test_missing_stop_callback_does_nothing():
    assert lc.watch_window(FakeProc(), None, enabled=True, min_seconds=5.0, clock=_clock(0.0, 60.0)) is False


def test_window_for_an_already_running_program_never_stops_it(monkeypatch):
    proc = FakeProc()
    monkeypatch.setattr(lc.app_window, "start_window", lambda url, install_root=None: proc)
    started = []
    monkeypatch.setattr(threading, "Thread", lambda **kw: started.append(kw) or type("T", (), {"start": lambda self: None})())
    lc.open_in_window(lc.URL, install_root=None, stop=None, message=lambda text: None)
    assert started == [] and proc.waited == 0


def test_no_app_window_falls_back_to_the_browser_and_tells_the_person(monkeypatch):
    opened, notes = [], []
    monkeypatch.setattr(lc.app_window, "start_window", lambda url, install_root=None: None)
    monkeypatch.setattr(lc.webbrowser, "open", opened.append)
    lc.open_in_window(lc.URL, install_root=None, stop=lambda: None, message=notes.append)
    assert opened == [lc.URL] and notes == [lc.MSG_NO_APP_WINDOW]


def test_two_launches_while_running_start_one_server_only(tmp_path):
    served = []
    for n in range(2):
        sub = tmp_path / f"launch{n}"
        sub.mkdir()
        code, msgs, opened, _unused = _run(sub, port_busy=lambda: True, app_answers=lambda: True,
                                           serve=lambda: served.append(1))
        assert code == 0 and msgs == [] and opened == [lc.URL]
    assert served == []


def test_after_a_restart_a_stale_listener_that_is_not_our_app_is_refused(tmp_path):
    code, msgs, opened, served = _run(tmp_path, port_busy=lambda: True, app_answers=lambda: False)
    assert code == 2 and served == [] and opened == [] and msgs == [lc.MSG_PORT_BUSY]


def test_close_window_rule_is_on_by_default():
    assert lc.CLOSE_WINDOW_STOPS_PROGRAM is True and lc.MIN_WINDOW_SECONDS == 5.0


def test_window_with_a_stop_callback_starts_one_watcher_thread_on_watch_window(monkeypatch):
    proc = FakeProc()
    monkeypatch.setattr(lc.app_window, "start_window", lambda url, install_root=None: proc)
    created = []

    class FakeThread:
        def __init__(self, **kw):
            created.append(kw)
            self.started = 0

        def start(self):
            self.started += 1
            created[-1]["started"] = self.started

    monkeypatch.setattr(lc.threading, "Thread", FakeThread)
    stop = lambda: None  # noqa: E731
    lc.open_in_window(lc.URL, install_root=None, stop=stop, message=lambda text: None)
    assert len(created) == 1
    assert created[0]["target"] is lc.watch_window
    assert created[0]["args"] == (proc, stop)
    assert created[0]["daemon"] is True and created[0]["started"] == 1


def test_run_gives_the_window_a_stop_callback_that_stops_the_server(tmp_path, monkeypatch):
    import uvicorn
    from tests.test_launch_guard import make_root

    serving = threading.Event()
    servers = []

    class FakeServer:
        def __init__(self, config):
            self.should_exit = False
            servers.append(self)

        def run(self):
            serving.set()
            threading.Event().wait(0.5)

    got = {}
    opened = threading.Event()

    def fake_open_in_window(url, install_root=None, stop=None, message=None, **extra):
        got["stop"] = stop
        opened.set()

    root = make_root(tmp_path)
    monkeypatch.setattr(uvicorn, "Server", FakeServer)
    monkeypatch.setattr(lc, "build_config", lambda: object())
    monkeypatch.setattr(lc, "setup_logging", lambda install_root: None)
    monkeypatch.setattr(lc, "open_in_window", fake_open_in_window)
    code = lc.run(install_root=root, cwd=root, environ={}, message=lambda text: None,
                  port_busy=lambda: False, app_answers=serving.is_set)
    assert code == 0 and opened.wait(5)
    assert callable(got["stop"])
    got["stop"]()
    assert servers[0].should_exit is True
