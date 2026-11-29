"""Launcher port checks over real local sockets (runs on Linux and the Windows CI machine).

No data, no real app: a tiny stdlib HTTP server on a free 127.0.0.1 port stands in for the program
or for a foreign program. This covers what fakes cannot: real connect behaviour on Windows, and
the "already running / foreign listener / nothing listening" answers the launcher relies on.
"""
import http.server
import json
import socket
import threading

import pytest

from app import launcher as lc

HOST = "127.0.0.1"
OK_BODY = json.dumps(lc.HEALTH_BODY).encode()


def _server(status=200, body=OK_BODY, path="/health"):
    """Answers only GET <path>; any other path is a 404 (pins the path the launcher asks for)."""
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            code, payload = (status, body) if self.path == path else (404, b"not found")
            self.send_response(code)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            if code != 204:
                self.wfile.write(payload)

        def log_message(self, *args):
            pass

    httpd = http.server.ThreadingHTTPServer((HOST, 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, httpd.server_address[1]


def _stop(httpd):
    httpd.shutdown()
    httpd.server_close()


def _free_port():
    with socket.socket() as s:
        s.bind((HOST, 0))
        return s.getsockname()[1]


def _url(port):
    return f"http://{HOST}:{port}"


@pytest.fixture()
def app_like():
    httpd, port = _server()
    yield port
    _stop(httpd)


def test_listener_makes_port_in_use_and_our_app_answers(app_like):
    assert lc.port_in_use(HOST, app_like) is True
    assert lc.our_app_answers(_url(app_like)) is True


def test_nothing_listening_is_free_and_not_our_app():
    port = _free_port()
    assert lc.port_in_use(HOST, port) is False
    assert lc.our_app_answers(_url(port), timeout=1.0) is False


def test_port_is_free_again_after_the_server_stops():
    httpd, port = _server()
    assert lc.port_in_use(HOST, port) is True
    _stop(httpd)
    assert lc.port_in_use(HOST, port) is False
    assert lc.our_app_answers(_url(port), timeout=1.0) is False


def test_the_launcher_asks_exactly_the_health_path():
    httpd, port = _server(path="/somewhere-else")
    try:
        assert lc.our_app_answers(_url(port)) is False
    finally:
        _stop(httpd)


@pytest.mark.parametrize("body", [
    b"hello from another program",
    b"token expired",
    b"broken",
    b'{"status":"ok"}',
    b'{"status":"OK","database":"connected"}',
    b'{"status":"degraded","database":"unavailable"}',
    b"ok",
])
def test_foreign_or_different_body_is_not_our_app(body):
    httpd, port = _server(200, body)
    try:
        assert lc.port_in_use(HOST, port) is True
        assert lc.our_app_answers(_url(port)) is False
    finally:
        _stop(httpd)


@pytest.mark.parametrize("status", [201, 204, 500, 503])
def test_only_status_200_counts(status):
    httpd, port = _server(status, OK_BODY)
    try:
        assert lc.our_app_answers(_url(port)) is False
    finally:
        _stop(httpd)


def test_listener_that_accepts_but_never_answers_is_not_our_app_and_times_out():
    with socket.socket() as silent:
        silent.bind((HOST, 0))
        silent.listen(5)
        port = silent.getsockname()[1]
        assert lc.port_in_use(HOST, port) is True
        assert lc.our_app_answers(_url(port), timeout=0.5) is False


def test_system_proxy_settings_do_not_hide_a_running_program(app_like, monkeypatch):
    dead = _free_port()
    for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.setenv(name, f"http://{HOST}:{dead}")
    for name in ("NO_PROXY", "no_proxy"):
        monkeypatch.delenv(name, raising=False)
    assert lc.our_app_answers(_url(app_like)) is True


def test_second_launch_sees_the_first_one_running(app_like):
    """Two launches in a row: both see the port busy and our app answering, so neither starts a server."""
    for _ in range(2):
        assert lc.port_in_use(HOST, app_like) and lc.our_app_answers(_url(app_like))


def test_health_body_matches_what_the_app_returns():
    """Pin the launcher's expected body to the real /health of the app (database up case)."""
    from app import main

    class _Conn:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def execute(self, *a, **k):
            return None

    class _Engine:
        def connect(self):
            return _Conn()

    original = main.engine
    main.engine = _Engine()
    try:
        assert main.health() == lc.HEALTH_BODY
    finally:
        main.engine = original
