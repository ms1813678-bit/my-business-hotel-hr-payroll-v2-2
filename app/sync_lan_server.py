"""Network listener for secondary devices (B4). Off unless SYNC_LAN_ENABLED=true. No screen. Writer defaults, see docs/SYNC_DESIGN.md.

    python -m app.sync_lan_server fingerprint     show the address and the key fingerprint to type on the secondary device
    python -m app.sync_lan_server serve           listen with TLS on SYNC_LAN_HOST:SYNC_LAN_PORT, sync routes only

The program itself keeps listening on 127.0.0.1 only. This second listener is a separate process: it wraps the same app in the
sync-only gate and serves it over TLS with the key from SYNC_TLS_DIR. It never serves plain HTTP. It refuses to start unless sync is
on, this is the main device, the host is a literal private IP address (not 0.0.0.0, not a public address, not a name) and the port
differs from the program's own. The journal hook is installed here as at normal startup. Not built: starting it from the launcher.
"""
from __future__ import annotations

import ipaddress
import sys

from app.sync_tls import cert_der, display_fingerprint, ensure_certificate


_LAN_NETWORKS = tuple(ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7"))


def _lan_address_ok(address) -> bool:
    """Loopback, RFC 1918 or IPv6 ULA only. Link-local (169.254.x.x, fe80::), unspecified, multicast and public are refused."""
    if address.is_loopback:
        return True
    return any(address.version == n.version and address in n for n in _LAN_NETWORKS)


def lan_settings_problem(settings) -> str | None:
    """A fixed reason code when the LAN listener must not start, else None."""
    if not settings.sync_enabled or settings.sync_device_role != "main":
        return "sync_main_device_required"
    if not settings.sync_lan_enabled:
        return "lan_access_is_off"
    try:
        address = ipaddress.ip_address(settings.sync_lan_host)
    except ValueError:
        return "lan_host_must_be_an_ip_address"
    if not _lan_address_ok(address):
        return "lan_host_must_be_a_private_address"
    if not 1024 <= settings.sync_lan_port <= 65535 or settings.sync_lan_port == settings.app_port:
        return "lan_port_invalid"
    return None


def build_config(settings, application=None):
    import uvicorn

    from app.sync_lan_gate import SyncOnlyGate
    if application is None:
        from app.main import app as application
    cert, key = ensure_certificate(settings.sync_tls_dir, settings.sync_lan_host)
    return uvicorn.Config(SyncOnlyGate(application), host=settings.sync_lan_host, port=settings.sync_lan_port,
                          ssl_certfile=cert, ssl_keyfile=key, lifespan="off",
                          log_config=None, server_header=False)


def run(argv, *, settings, out=None) -> int:
    out = out or sys.stdout
    if len(argv) != 1 or argv[0] not in ("fingerprint", "serve"):
        out.write("usage: python -m app.sync_lan_server fingerprint | serve\n")
        return 2
    problem = lan_settings_problem(settings)
    if problem:
        out.write(problem + "\n")
        return 2
    if argv[0] == "fingerprint":
        cert, _ = ensure_certificate(settings.sync_tls_dir, settings.sync_lan_host)
        out.write("address: https://%s:%d\nkey fingerprint: %s\n" % (
            settings.sync_lan_host, settings.sync_lan_port, display_fingerprint(cert_der(cert))))
        return 0
    import uvicorn

    from app.sync_journal_hook import install_if_enabled
    install_if_enabled(settings)
    uvicorn.Server(build_config(settings)).run()
    return 0


if __name__ == "__main__":
    from app.config import settings as _settings
    raise SystemExit(run(sys.argv[1:], settings=_settings))
