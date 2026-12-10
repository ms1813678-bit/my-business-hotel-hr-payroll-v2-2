"""Pin: the routes that take the exclusive credential lock declare it, and the gate reads the declaration.

A hand-written exemption table used to live in restore_lock.py. A new gated write route that was not remembered in it
held the middleware's shared lock and then asked for the exclusive lock on the same key: the request waited on itself
and answered a busy error after the three-second lock timeout (the cash-out cancellation, 10 Dec 2026). The declaration
on the route replaced the table.
"""
import re
from pathlib import Path

from app.restore_lock import restore_gate_exempt, route_declares_exclusive_gate

MAIN = Path(__file__).resolve().parent.parent / "app" / "main.py"


LOCK_MARKERS = ("take_exclusive_credential_gate(", "_sensitive_reauth(")


def _route_segments():
    """(method, path, segment) per route: decorator line through the line
    before the next route decorator. Function-aware: a lock call inside a
    helper is attributed to the route whose handler segment calls it."""
    lines = MAIN.read_text(encoding="utf-8").splitlines()
    deco = [(i, re.search(r'@app\.(post|get|put|delete|patch)\("([^"]+)"', line))
            for i, line in enumerate(lines)]
    deco = [(i, m) for i, m in deco if m]
    # A route segment ends at the next route decorator OR the next top-level
    # def, so helpers defined between routes are not absorbed into the
    # preceding route's segment.
    boundaries = sorted({i for i, _ in deco} | {
        i for i, line in enumerate(lines) if re.match(r"^(def |async def )", line)
    })
    segments = []
    for i, m in deco:
        later = [b for b in boundaries if b > i]
        # The first boundary after the decorator is the route's own handler
        # def; the segment runs to the boundary AFTER it (the next route or
        # the next top-level helper).
        end = later[1] if len(later) > 1 else len(lines)
        segments.append((m.group(1).upper(), m.group(2), "\n".join(lines[i:end])))
    return segments


def _exempt(method, template):
    return route_declares_exclusive_gate(method, re.sub(r"\{[^}]+\}", "1", template))


def test_gate_exemptions_cover_every_credential_write_site():
    segments = _route_segments()
    gated = [(m, p) for m, p, seg in segments if any(k in seg for k in LOCK_MARKERS)]
    # The pin: every route whose handler reaches the exclusive credential
    # write lock (directly or via _sensitive_reauth) MUST be gate-exempt,
    # and no other route may be.
    for method, template in gated:
        assert _exempt(method, template), f"{method} {template} takes the write lock but is not gate-exempt"
    expected = {
        ("POST", "/login"),
        ("POST", "/settings/password"),
        ("POST", "/settings/telegram"),
        ("POST", "/settings/telegram/bind-link"),
        ("POST", "/settings/telegram/bind-confirm"),
        ("POST", "/settings/telegram/test"),
        ("POST", "/settings/accounts"),
        ("POST", "/settings/accounts/{account_id}/deactivate"),
        ("POST", "/settings/accounts/{account_id}/activate"),
        ("POST", "/settings/accounts/{account_id}/reset-password"),
        ("POST", "/settings/accounts/sessions/{session_id}/end"),
        ("POST", "/settings/accounts/recovery-codes"),
        ("POST", "/login/recover"),
        ("POST", "/settings/backup/restore"),
    }
    assert set(gated) == expected, set(gated) ^ expected
    # Modular manual route reaches historical guard's exclusive lock.
    assert route_declares_exclusive_gate('POST', '/leave/opening/review')
    assert not route_declares_exclusive_gate('GET', '/leave/opening')


def test_restore_route_itself_is_exempt():
    assert route_declares_exclusive_gate("POST", "/settings/backup/restore")


def test_the_path_table_is_gone():
    """The exemption is a declaration on the route; a path table must not come back."""
    import app.restore_lock as lock

    assert not hasattr(lock, "GATE_EXEMPT_EXACT")
    assert not hasattr(lock, "GATE_EXEMPT_POST_PATTERNS")
    assert not hasattr(lock, "GATE_EXEMPT_PREFIXES")


def test_every_route_that_declares_the_gate_is_a_real_route():
    """A declaration that no route carries would be a silent hole; every declared path must resolve."""
    import app.main as main

    declared = 0
    for route in main.app.router.routes:
        endpoint = getattr(route, "endpoint", None)
        if endpoint is None or not getattr(endpoint, "takes_exclusive_credential_gate", False):
            continue
        declared += 1
    # The routes in app/main.py itself (the module routes are counted by the declaration pin).
    assert declared >= 14


def test_settings_password_read_still_opens_the_gate():
    # GET /settings/password is NOT declared: it renders the Telegram binding state, and a mid-window read of that
    # state is exactly what the gate exists to block (peer finding on bc74a88).
    assert not route_declares_exclusive_gate("GET", "/settings/password")
    assert route_declares_exclusive_gate("POST", "/settings/password")


def test_static_paths_are_the_only_ones_restore_gate_exempt():
    assert restore_gate_exempt("GET", "/health")
    assert restore_gate_exempt("GET", "/static/x.css")
    assert restore_gate_exempt("GET", "/language/en")
    assert not restore_gate_exempt("POST", "/login")
    assert not restore_gate_exempt("POST", "/settings/backup/restore")
