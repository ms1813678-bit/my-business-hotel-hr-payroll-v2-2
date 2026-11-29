"""B4: key pinning, the sync-only gate, and the listener settings. A real TLS listener on 127.0.0.1 and a small stand-in app."""
import asyncio
import contextlib
import os
import re
import socket
import ssl
import stat
import threading
import time

import pytest

from app.sync_device_client import DeviceClientError, PinMismatch, urllib_transport
from app.sync_lan_gate import ALLOWED, SyncOnlyGate
from app.sync_lan_server import lan_settings_problem, run as lan_run
from app.sync_tls import (CERT_FILE, KEY_FILE, cert_der, cert_fingerprint, display_fingerprint, ensure_certificate,
                          normalize_pin, pin_matches)


# ---- the pin ----

def test_pin_accepts_32_or_64_hex_digits_with_separators_and_rejects_everything_else():
    fp = "ab" * 32
    assert normalize_pin(fp) == fp and normalize_pin(fp[:32]) == fp[:32]
    assert normalize_pin("-".join(fp.upper()[i:i + 4] for i in range(0, 32, 4))) == fp[:32]
    for bad in (None, 5, "", "ab" * 15, "ab" * 17, "ab" * 31, "ab" * 33, "zz" * 16, "ab" * 32 + "a", ["ab" * 16]):
        assert normalize_pin(bad) is None, bad


def test_pin_matches_by_prefix_of_the_certificate_hash_and_a_changed_digit_fails(tmp_path):
    cert, _ = ensure_certificate(str(tmp_path), "127.0.0.1")
    der = cert_der(cert)
    full = cert_fingerprint(der)
    assert pin_matches(full, der) and pin_matches(full[:32], der)
    flipped = full[:31] + ("0" if full[31] != "0" else "1")
    assert not pin_matches(flipped, der)
    assert not pin_matches(full[:16], der) and not pin_matches("", der) and not pin_matches(full, b"")
    assert pin_matches(full, None) is False and pin_matches(None, der) is False      # getpeercert gives None without a certificate
    other = cert_fingerprint(der + b"x")
    assert not pin_matches(other, der)


def test_display_fingerprint_is_eight_groups_of_four_and_is_a_valid_pin(tmp_path):
    cert, _ = ensure_certificate(str(tmp_path), "127.0.0.1")
    shown = display_fingerprint(cert_der(cert))
    assert re.fullmatch(r"([0-9A-F]{4}-){7}[0-9A-F]{4}", shown)
    assert pin_matches(normalize_pin(shown), cert_der(cert))


def test_the_key_is_made_once_private_and_never_replaced_silently(tmp_path):
    c1, k1 = ensure_certificate(str(tmp_path), "127.0.0.1")
    fp1 = cert_fingerprint(cert_der(c1))
    c2, k2 = ensure_certificate(str(tmp_path), "127.0.0.1")
    assert (c1, k1) == (c2, k2) and cert_fingerprint(cert_der(c2)) == fp1
    if os.name == "posix":
        assert stat.S_IMODE(os.stat(k1).st_mode) == 0o600
    os.unlink(c1)                                # one file lost: refuse, never make a new key behind the admin's back
    with pytest.raises(RuntimeError):
        ensure_certificate(str(tmp_path), "127.0.0.1")
    os.unlink(k1)
    ensure_certificate(str(tmp_path), "127.0.0.1")      # both gone: a new pair, new fingerprint
    assert cert_fingerprint(cert_der(c1)) != fp1


def test_the_certificate_is_an_ec_key_valid_for_about_ten_years_for_the_given_ip(tmp_path):
    from cryptography import x509
    from cryptography.hazmat.primitives.asymmetric import ec
    cert, _ = ensure_certificate(str(tmp_path), "192.168.1.20")
    c = x509.load_pem_x509_certificate(open(cert, "rb").read())
    assert isinstance(c.public_key(), ec.EllipticCurvePublicKey) and c.public_key().curve.name == "secp256r1"
    days = (c.not_valid_after_utc - c.not_valid_before_utc).days
    assert 3640 <= days <= 3660
    san = c.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert [str(i) for i in san.get_values_for_type(x509.IPAddress)] == ["192.168.1.20"]
    assert c.extensions.get_extension_for_class(x509.BasicConstraints).value.ca is False


# ---- the gate ----

def _call(app, method, path, kind="http"):
    sent, seen = [], []

    async def inner(scope, receive, send):
        seen.append((scope["method"], scope["path"]))
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"{}"})

    async def go():
        async def receive():
            return {"type": "http.request"}

        async def send(msg):
            sent.append(msg)
        scope = {"type": kind, "method": method, "path": path}
        await SyncOnlyGate(inner)(scope, receive, send)
    asyncio.run(go())
    return sent, seen


@pytest.mark.parametrize("method,path", sorted(ALLOWED))
def test_gate_lets_each_device_route_through(method, path):
    sent, seen = _call(None, method, path)
    assert seen == [(method, path)] and sent[0]["status"] == 200


@pytest.mark.parametrize("method,path", [
    ("GET", "/"), ("GET", "/login"), ("POST", "/login"), ("GET", "/sync/status"), ("POST", "/sync/pairing/issue"),
    ("POST", "/sync/pairing/revoke"), ("GET", "/sync/pull/"), ("GET", "/sync/pull/x"), ("POST", "/sync/pull"),
    ("GET", "/sync/push"), ("HEAD", "/sync/pull"), ("OPTIONS", "/sync/push"), ("POST", "/sync/push/"),
    ("GET", "/sync//pull"), ("GET", "/SYNC/pull"), ("GET", "/docs"), ("GET", "/openapi.json"), ("GET", "/static/app.css"),
    ("GET", "/sync/rebaseline"), ("POST", "/sync/pairing/redeem/x"), ("GET", "/employees"), ("DELETE", "/sync/push")])
def test_gate_answers_404_for_everything_else_and_never_reaches_the_app(method, path):
    sent, seen = _call(None, method, path)
    assert seen == [] and sent[0]["status"] == 404 and b"not found" in sent[1]["body"]
    assert (b"cache-control", b"no-store") in sent[0]["headers"]


def test_gate_closes_websockets_and_passes_lifespan_through():
    sent, seen = _call(None, "GET", "/sync/pull", kind="websocket")
    assert sent == [{"type": "websocket.close", "code": 1008}]
    calls = []

    async def inner(scope, receive, send):
        calls.append(scope["type"])

    async def go():
        await SyncOnlyGate(inner)({"type": "lifespan"}, None, None)
    asyncio.run(go())
    assert calls == ["lifespan"]


def test_the_allow_list_is_exactly_what_the_device_client_calls_and_the_route_guard_file_lists():
    import pathlib
    called = set()
    for name in ("sync_device_client.py", "sync_device_pull.py", "sync_device_rebaseline.py", "sync_device_cli.py"):
        text = pathlib.Path("app", name).read_text()
        called |= set(re.findall(r'"(/sync/[a-z/]+)"', text))
    assert called <= {p for _, p in ALLOWED}, called - {p for _, p in ALLOWED}
    assert {p for _, p in ALLOWED} - called == {"/sync/device/ping"}        # ping is for installers, no client module calls it
    from tests.test_role_matrix_static import DEVICE_API
    assert {f"{m} {p}" for m, p in ALLOWED} == DEVICE_API         # the gate and the route-guard test agree on the device API


# ---- a real TLS listener ----

class Standin:
    """A tiny ASGI app that records the requests that reach it, behind the real gate and the real TLS settings."""
    def __init__(self):
        self.requests = []

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return
        body = b""
        while True:
            msg = await receive()
            body += msg.get("body", b"")
            if not msg.get("more_body"):
                break
        self.requests.append((scope["method"], scope["path"], dict(scope["headers"]).get(b"authorization")))
        await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"application/json")]})
        await send({"type": "http.response.body", "body": b'{"ok":true}'})


@contextlib.contextmanager
def listener(tmp_path, host="127.0.0.1"):
    import uvicorn
    cert, key = ensure_certificate(str(tmp_path), host)
    standin = Standin()
    with socket.socket() as probe:
        probe.bind((host, 0))
        port = probe.getsockname()[1]
    config = uvicorn.Config(SyncOnlyGate(standin), host=host, port=port, ssl_certfile=cert, ssl_keyfile=key,
                            lifespan="off", log_config=None)
    server = uvicorn.Server(config)
    server.install_signal_handlers = lambda: None
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    assert server.started
    try:
        yield SimpleNamespace(port=port, fp=cert_fingerprint(cert_der(cert)), standin=standin, cert=cert)
    finally:
        server.should_exit = True
        thread.join(5)


from types import SimpleNamespace  # noqa: E402


def test_the_right_pin_connects_and_the_token_is_sent_only_after_the_check(tmp_path):
    with listener(tmp_path) as srv:
        call = urllib_transport(f"https://127.0.0.1:{srv.port}", pin=srv.fp[:32])
        status, body = call("GET", "/sync/device/ping", headers={"Authorization": "Bearer secret-token"})
        assert (status, body) == (200, {"ok": True})
        assert srv.standin.requests == [("GET", "/sync/device/ping", b"Bearer secret-token")]
        full = urllib_transport(f"https://127.0.0.1:{srv.port}", pin=srv.fp)
        assert full("POST", "/sync/push", json_body={"a": 1})[0] == 200


def test_a_wrong_pin_stops_before_anything_is_sent_and_says_so_on_stderr(tmp_path, capsys):
    with listener(tmp_path) as srv:
        wrong = ("0" if srv.fp[0] != "0" else "1") + srv.fp[1:32]
        call = urllib_transport(f"https://127.0.0.1:{srv.port}", pin=wrong)
        with pytest.raises(PinMismatch):
            call("GET", "/sync/device/ping", headers={"Authorization": "Bearer secret-token"})
        assert isinstance(PinMismatch("x"), OSError)
        time.sleep(0.2)
        assert srv.standin.requests == []
        err = capsys.readouterr().err
        assert "does not match" in err and "secret-token" not in err


def test_another_server_with_its_own_key_is_refused_even_on_the_same_address(tmp_path):
    other = tmp_path / "other"
    with listener(tmp_path / "real") as real_srv:
        with listener(other) as fake:
            call = urllib_transport(f"https://127.0.0.1:{fake.port}", pin=real_srv.fp[:32])    # pinned the real main's key
            with pytest.raises(PinMismatch):
                call("POST", "/sync/pairing/redeem", json_body={"code": "x"})
            assert fake.standin.requests == []


def test_plain_http_to_the_tls_port_fails_and_the_gate_hides_the_rest_of_the_program(tmp_path):
    with listener(tmp_path) as srv:
        plain = urllib_transport(f"http://127.0.0.1:{srv.port}")
        with pytest.raises(OSError):
            plain("GET", "/sync/device/ping")
        call = urllib_transport(f"https://127.0.0.1:{srv.port}", pin=srv.fp)
        for method, path in (("GET", "/"), ("GET", "/login"), ("GET", "/sync/status"), ("POST", "/sync/pairing/issue")):
            assert call(method, path)[0] == 404
        assert srv.standin.requests == []


def test_the_listener_config_is_tls_only_with_a_floor_of_tls_1_2_and_binds_the_configured_address(tmp_path):
    from app.sync_lan_server import build_config
    cfg = build_config(S(sync_tls_dir=str(tmp_path), sync_lan_host="127.0.0.1", sync_lan_port=18443), application=Standin())
    assert isinstance(cfg.app, SyncOnlyGate)           # the whole program is wrapped, not served as is
    cfg.load()
    assert (cfg.host, cfg.port, cfg.lifespan) == ("127.0.0.1", 18443, "off")
    assert cfg.ssl is not None and cfg.ssl_certfile.endswith(CERT_FILE) and cfg.ssl_keyfile.endswith(KEY_FILE)
    assert cfg.ssl.minimum_version >= ssl.TLSVersion.TLSv1_2


@pytest.mark.parametrize("url,pin", [
    ("http://192.168.1.20:8443", None), ("http://main.local", None), ("http://8.8.8.8", None), ("http://[::2]:80", None),
    ("https://192.168.1.20:8443", None), ("https://192.168.1.20:8443", "xyz"), ("https://192.168.1.20:8443", "ab" * 15),
    ("https://192.168.1.20:8443", "AB" * 16), ("http://127.0.0.1:8000", "ab" * 16), ("ftp://127.0.0.1", None),
    ("https://user:pw@192.168.1.20:8443", "ab" * 16), ("https://", "ab" * 16)])
def test_the_transport_refuses_to_be_built_for_an_insecure_or_unpinned_address(url, pin):
    with pytest.raises(DeviceClientError):
        urllib_transport(url, pin=pin)


@pytest.mark.parametrize("url", ["http://127.0.0.1:8000", "http://localhost:8000", "http://[::1]:8000", "http://127.5.5.5"])
def test_plain_http_is_allowed_to_this_computer_only(url):
    urllib_transport(url)


def test_no_redirect_is_followed(tmp_path):
    import http.server
    hits = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            self.send_response(302)
            self.send_header("Location", "http://127.0.0.1:9/elsewhere")
            self.end_headers()

        def log_message(self, *a):
            pass
    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        status, body = urllib_transport(f"http://127.0.0.1:{srv.server_address[1]}")("GET", "/sync/pull")
    finally:
        srv.shutdown()
    assert status == 302 and body == {} and hits == ["/sync/pull"]


# ---- the listener settings ----

def S(**kw):
    base = dict(sync_enabled=True, sync_device_role="main", sync_lan_enabled=True, sync_lan_host="192.168.1.20",
                sync_lan_port=8443, app_port=8000, sync_tls_dir="x")
    base.update(kw)
    return SimpleNamespace(**base)


def test_the_listener_starts_only_for_a_main_device_with_sync_and_lan_on_and_a_private_ip():
    assert lan_settings_problem(S()) is None
    assert lan_settings_problem(S(sync_enabled=False)) == "sync_main_device_required"
    assert lan_settings_problem(S(sync_device_role="secondary")) == "sync_main_device_required"
    assert lan_settings_problem(S(sync_lan_enabled=False)) == "lan_access_is_off"
    for host in ("", "main.local", "0.0.0.0", "::", "8.8.8.8", "1.1.1.1", "224.0.0.1", "2001:4860:4860::8888", "192.168.1", "169.254.1.1", "169.254.169.254", "fe80::1", "100.64.0.1", "172.32.0.1", "172.15.0.1"):
        assert lan_settings_problem(S(sync_lan_host=host)) in ("lan_host_must_be_an_ip_address", "lan_host_must_be_a_private_address"), host
    for host in ("10.1.2.3", "172.16.0.9", "172.31.255.254", "192.168.0.1", "fd00::1", "fc00::2", "127.0.0.1", "::1"):
        assert lan_settings_problem(S(sync_lan_host=host)) is None, host
    for port in (0, 80, 1023, 65536, 8000):
        assert lan_settings_problem(S(sync_lan_port=port)) == "lan_port_invalid", port
    assert lan_settings_problem(S(sync_lan_port=1024)) is None and lan_settings_problem(S(sync_lan_port=65535)) is None


def test_the_listener_is_off_in_the_shipped_defaults_and_settings_validation_rejects_a_bad_lan_host(monkeypatch):
    from app.config import Settings
    kw = dict(database_url="postgresql+psycopg://u:p@127.0.0.1:5432/x", session_secret="s" * 40, _env_file=None)
    default = Settings(**kw)
    assert (default.sync_lan_enabled, default.sync_lan_host, default.sync_lan_port) == (False, "", 8443)
    ok = Settings(sync_enabled=True, sync_lan_enabled=True, sync_lan_host="192.168.1.20", **kw)
    assert ok.sync_lan_enabled
    for bad in (dict(sync_lan_host="0.0.0.0"), dict(sync_lan_host="8.8.8.8"), dict(sync_lan_host="")):
        with pytest.raises(ValueError):
            Settings(sync_enabled=True, sync_lan_enabled=True, **{**kw, **bad})
    with pytest.raises(ValueError):
        Settings(sync_lan_enabled=True, sync_lan_host="192.168.1.20", **kw)       # sync itself is off


def test_the_fingerprint_command_prints_the_address_and_the_key_and_refuses_when_off(tmp_path):
    import io
    out = io.StringIO()
    assert lan_run(["fingerprint"], settings=S(sync_tls_dir=str(tmp_path)), out=out) == 0
    text = out.getvalue()
    cert = os.path.join(str(tmp_path), CERT_FILE)
    assert "address: https://192.168.1.20:8443" in text and display_fingerprint(cert_der(cert)) in text
    assert os.path.exists(os.path.join(str(tmp_path), KEY_FILE)) and "BEGIN" not in text
    out = io.StringIO()
    assert lan_run(["fingerprint"], settings=S(sync_lan_enabled=False, sync_tls_dir=str(tmp_path)), out=out) == 2
    assert out.getvalue().strip() == "lan_access_is_off"
    assert lan_run(["bogus"], settings=S(), out=io.StringIO()) == 2 and lan_run([], settings=S(), out=io.StringIO()) == 2


def test_serve_installs_the_journal_hook_before_listening(tmp_path, monkeypatch):
    import io
    import types
    import uvicorn
    import app.sync_journal_hook as hook_mod
    events = []
    monkeypatch.setattr(hook_mod, "install_if_enabled", lambda cfg: events.append("hook"))
    monkeypatch.setattr(uvicorn, "Server", lambda config: types.SimpleNamespace(run=lambda: events.append("run")))
    monkeypatch.setattr("app.sync_lan_server.build_config", lambda cfg, application=None: events.append("config"))
    assert lan_run(["serve"], settings=S(sync_tls_dir=str(tmp_path)), out=io.StringIO()) == 0
    assert events == ["hook", "config", "run"]


def test_the_client_context_has_a_tls_1_2_floor_and_trusts_no_name_or_authority(monkeypatch):
    import ssl
    seen = []
    real_ctx = ssl.SSLContext

    class Recorder:
        """Wraps the real context and records every attribute the client sets, so an explicit floor is proven, not the default."""
        def __init__(self, ctx):
            object.__setattr__(self, "_ctx", ctx)
            object.__setattr__(self, "assigned", {})

        def __setattr__(self, name, value):
            self.assigned[name] = value
            setattr(self._ctx, name, value)

        def __getattr__(self, name):
            return getattr(self._ctx, name)

    def Spy(*a, **k):
        ctx = Recorder(real_ctx(*a, **k))
        seen.append(ctx)
        return ctx

    import types
    import app.sync_device_client as client_mod
    monkeypatch.setattr(client_mod, "ssl", types.SimpleNamespace(**{**vars(ssl), "SSLContext": Spy}))
    call = urllib_transport("https://127.0.0.1:9", pin="a" * 32)
    with pytest.raises(OSError):
        call("GET", "/x")
    assert seen and seen[0].assigned.get("minimum_version") == ssl.TLSVersion.TLSv1_2
    assert seen[0].verify_mode == ssl.CERT_NONE and seen[0].check_hostname is False


def test_a_malformed_answer_from_main_is_an_oserror_so_nothing_changes(monkeypatch):
    import http.client

    class Boom(http.client.HTTPConnection):
        def request(self, *a, **k):
            raise http.client.BadStatusLine("junk")

    monkeypatch.setattr(http.client, "HTTPConnection", Boom)
    with pytest.raises(OSError):
        urllib_transport("http://127.0.0.1:9")("GET", "/x")


@pytest.mark.parametrize("host", ["localhost.evil.com", "localhost.", "xlocalhost", "localhost2", "127.evil.com"])
def test_only_the_exact_name_localhost_is_plain_http_loopback(host):
    with pytest.raises(DeviceClientError):
        urllib_transport("http://%s:8000" % host)
    urllib_transport("http://localhost:8000")


def test_the_default_key_directory_and_pem_files_are_ignored_by_git():
    import subprocess
    from app.config import Settings
    default = Settings.model_fields["sync_tls_dir"].default
    for path in (default + "/sync_key.pem", default + "/x", "any/where/cert.pem", "k.pem"):
        r = subprocess.run(["git", "check-ignore", "-q", path], capture_output=True)
        assert r.returncode == 0, path
