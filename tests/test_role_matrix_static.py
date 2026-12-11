"""5a: server-side role/route matrix, STATIC (AST) over pinned source snapshot (e60b73f, src/).
No DB, no HTTP, no role session executed: proves what guards are declared, not runtime behavior."""
import ast, hashlib, json, os, sys
HERE = os.path.dirname(__file__)
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from _route_matrix import all_rows

SRC = os.environ.get("G5A_SRC", os.path.join(ROOT, "app"))
rows = all_rows(SRC)
by_key = {f"{r['method']} {r['path']}": sorted(d for d in r["deps"] if d != "get_db") for r in rows}

PUBLIC = {"GET /language/{language}", "GET /health", "GET /login", "POST /login", "POST /logout",
          "GET /login/recover", "POST /login/recover"}
# Stage 3 device API: authenticated by a device token (or, for redeem, by the one-time code), not by a session.
# No cookie is involved, so there is nothing for CSRF to protect on these two.
DEVICE_API = {"POST /sync/pairing/redeem", "POST /sync/pairing/status", "GET /sync/device/ping", "GET /sync/pull", "POST /sync/push", "POST /sync/rebaseline"}
ADMIN = "require_system_admin"; PAY = "require_payroll_access"; AW = "require_attendance_write"
AR = "require_attendance_read"; LR = "require_leave_read"; ER = "require_employee_read"; ANY = "get_current_admin"


def roles_of(dep_names):
    """Role set of the effective (most restrictive) role guard on a route."""
    sets = [BUNDLES[d] for d in dep_names if d in BUNDLES]
    if not sets:
        return None
    out = set(sets[0])
    for s in sets[1:]: out &= s
    return out


def _bundles():
    t = ast.parse(open(os.path.join(SRC, "dependencies.py"), encoding="utf-8").read())
    consts, out = {}, {}
    for n in t.body:
        if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name):
            name = n.targets[0].id
            if isinstance(n.value, ast.Constant): consts[name] = n.value.value
            elif isinstance(n.value, ast.Call) and getattr(n.value.func, "id", "") == "require_roles":
                out[name] = {consts[a.id] for a in n.value.args}
            elif isinstance(n.value, ast.Name) and n.value.id in out:
                out[name] = out[n.value.id]
    out["get_current_admin"] = {"system_admin", "finance", "assistant_manager"}
    return out


BUNDLES = _bundles()


def test_source_pin():
    h = hashlib.sha256(open(os.path.join(SRC, "dependencies.py"), "rb").read()).hexdigest()
    assert h.startswith("d0ae005700388bb94a56a674")  # 10 Dec 2026: the relay-phrasing rewrite touched three comments
    # in this file and changed nothing else - no guard, no bundle member (test_bundles_match_owner_split is unchanged,
    # and the golden matrix differs only where a guard changed). Was 295a533cfb3ca9ef640ef219.
    # 295a533cfb3ca9ef640ef219 was 7 Dec 2026 (item 5 of Mo's answers):
    # require_excel_only_write added - the Excel-only attendance flag belongs to the HR manager and the HR assistant,
    # and finance cannot set it (see HR_ONLY_EXCEPTIONS). Was 98e00aaf22c06f0b4495ffe9.
    # 98e00aaf22c06f0b4495ffe9 was 7 Dec 2026 (batch 47 item C): SESSION_IDLE_TIMEOUT_SECONDS and the
    # idle-session refusal added; no role bundle changes (test_bundles_match_owner_split is unchanged). Was ed15b6ab7e2ead876b08ac9b.
    # Mo 4 Dec 18:10/18:20 (5 Dec): require_schedule_access added for the 3 /schedules routes;
    # 6 Dec 2026 (batch 45 item 3): _session_ended added, so a POST after the session ended redirects to /login with the
    # reason instead of a dead 403. No role bundle changes (test_bundles_match_owner_split is unchanged). Was 8063385b5610fc69c179bc39.
    # was 4c66fc51d5e7c4ce7d119a91 before. Mo 4 Dec 2026 21:47 : HR alone sets the leave
    # policy, so require_leave_policy_read (HR+Finance) and require_leave_policy_write (HR) were added.
    # was b464deb5863e9cca25019b9d after 4682cba wrote the leave write rule as a comment above require_staff_write,
    # 0dbdd93f75b943a99973 after item 25 finance write parity, and e0df96d372ebc7c3efb5 before that.


def test_bundles_match_owner_split():
    assert BUNDLES[ADMIN] == {"system_admin"}
    assert BUNDLES[PAY] == {"system_admin", "finance"}
    assert BUNDLES[AW] == {"system_admin", "finance", "assistant_manager"}  # item 25: finance writes like HR
    assert BUNDLES[AR] == {"system_admin", "finance", "assistant_manager"}
    assert BUNDLES[LR] == {"system_admin", "finance", "assistant_manager"}
    assert BUNDLES[ER] == {"system_admin", "finance"}


def test_every_route_authenticated_except_public_allowlist():
    unauth = {k for k, v in by_key.items() if not (set(v) & (set(BUNDLES)))}
    assert unauth == PUBLIC | DEVICE_API


def test_every_unsafe_method_has_csrf():
    missing = {k for k, v in by_key.items() if not k.startswith("GET ") and "csrf_protect" not in v and k not in DEVICE_API}
    assert missing == set()


def _eff(prefix_pred):
    return {k: roles_of(v) for k, v in by_key.items() if prefix_pred(k.split(" ", 1)[1])}


def test_assistant_never_reaches_payroll_money_routes():
    pay = _eff(lambda p: p.startswith(("/payroll", "/advances", "/staff-actions", "/overtime", "/leave/payroll-day-handoff")))
    assert pay, "no payroll routes found"
    for k, r in pay.items():
        assert r is not None and "assistant_manager" not in r, k


# Device pairing and enrollment stay with the system administrator: pairing a machine changes what can read the
# hotel database, like backup/restore and accounts (3 Dec 2026 20:08). Status, refused pushes and sync-now are open.
ADMIN_ONLY_PREFIXES = ("/settings/accounts", "/settings/telegram", "/ai", "/settings/backup",
                       "/sync/devices", "/sync/pairing")

# Mo's standing rule (4 Dec 2026): finance writes wherever HR writes, EXCEPT the department file's export,
# return and compare, which stay with the system administrator alone. The three-source review is that compare, and the
# weekly schedule screens are that export and return, so these two surfaces are the named exception to item 25.
HR_ONLY_EXCEPTIONS = ("/attendance/threeway-review", "/leave/departments/export",
                      "/leave/departments/return", "/leave/departments/compare")
# Mo, 7 Dec 2026: the Excel-only attendance flag is the HR manager's and the HR assistant's decision.
# Finance keeps its attendance access but does not set this flag, so these routes are the named exception to finance
# write parity and are asserted on their own below.
EXCEL_ONLY_SURFACES = ("/attendance/excel-only",)
# Mo 4 Dec 2026 21:47 : HR alone sets the leave policy; Finance reads it and cannot change it.
POLICY_WRITE_ONLY = ("POST /leave/policies",)

def test_admin_only_surfaces():
    for k, r in _eff(lambda p: p.startswith(ADMIN_ONLY_PREFIXES)).items():
        if k in DEVICE_API:
            continue  # the pairing device API authenticates by one-time code/device token, not a session role
        assert r == {"system_admin"}, k
    for k in by_key:
        m, p = k.split(" ", 1)
        if p.startswith(("/employees", "/departments", "/branches", "/employee-data-change-requests")) and m == "POST":
            assert roles_of(by_key[k]) == {"system_admin", "finance"}, k


def test_finance_writes_wherever_hr_writes():
    """Item 25: finance has the HR write set on every screen; only account management,
    telegram credentials, backup passphrase/root and restore stay system-admin only."""
    for k, v in by_key.items():
        m, p = k.split(" ", 1)
        if (p.startswith(ADMIN_ONLY_PREFIXES) or p.startswith(HR_ONLY_EXCEPTIONS)
                or p.startswith(EXCEL_ONLY_SURFACES) or k.startswith(POLICY_WRITE_ONLY)):
            continue
        r = roles_of(v)
        if r and "system_admin" in r:
            assert "finance" in r, k


def test_leave_policy_writes_are_hr_only_and_reads_include_finance():
    """Mo 4 Dec 2026 21:47 : "HR alone sets it, Finance must not be able to change it"."""
    writes = [k for k in by_key if k.startswith(POLICY_WRITE_ONLY)]
    assert writes and all(roles_of(by_key[k]) == {"system_admin"} for k in writes), writes
    assert roles_of(by_key["GET /leave/policies"]) == {"system_admin", "finance"}
    assert roles_of(by_key["GET /leave/policies/impact"]) == {"system_admin", "finance"}


def test_the_excel_only_flag_belongs_to_hr_and_the_assistant():
    """Mo, 7 Dec 2026: the HR manager and the HR assistant set the Excel-only flag; finance cannot."""
    seen = 0
    for k, v in by_key.items():
        if k.split(" ", 1)[1].startswith(EXCEL_ONLY_SURFACES):
            assert roles_of(v) == {"system_admin", "assistant_manager"}, k
            seen += 1
    assert seen == 3


def test_the_department_file_exception_stays_hr_only():
    """The one exception to finance write parity, asserted rather than assumed: export, return and compare."""
    seen = 0
    for k, v in by_key.items():
        if k.split(" ", 1)[1].startswith(HR_ONLY_EXCEPTIONS):
            assert roles_of(v) == {"system_admin"}, k
            seen += 1
    assert seen >= 6  # the three review routes and the department file's export, return and compare


def test_all_leave_workflow_routes_admin_or_attendance_writers():
    for k, v in by_key.items():
        if k.split(" ", 1)[1].startswith("/leave/") and "/payroll-day-handoff" not in k and k not in ("GET /leave/workbench", "GET /leave/insurance-years"):  # insurance years: finance reads (owner, 30 Nov 2026)
            # policy writes are HR only since Mo's 21:47 decision; every other leave workflow route keeps HR+Finance.
            assert roles_of(v) in ({"system_admin", "finance"}, {"system_admin", "finance", "assistant_manager"},
                                   {"system_admin"}), k


def test_insurance_years_is_all_three_roles_for_read_and_write():
    assert roles_of(by_key["GET /leave/insurance-years"]) == {"system_admin", "finance", "assistant_manager"}
    for k in by_key:
        if "/leave/insurance-years/" in k:
            assert roles_of(by_key[k]) == {"system_admin", "finance", "assistant_manager"}, k


def test_report_routes_gate_in_body():
    t = ast.parse(open(os.path.join(SRC, "main.py"), encoding="utf-8").read())
    src = open(os.path.join(SRC, "main.py"), encoding="utf-8").read()
    fn = {n.name: ast.get_source_segment(src, n) for n in ast.walk(t) if isinstance(n, ast.FunctionDef)}
    assert "_enforce_report_scope(selection, admin)" in fn["view_hr_report"]
    for name in ("export_hr_reports", "export_hr_reports_pdf"):
        assert 'admin.role != "system_admin" and not _custom_report_requested' in fn[name]
        assert "_enforce_report_scope(selection, admin)" in fn[name]
    assert "_REPORT_TYPES_BY_ROLE" in fn["reports_download_saved_file"] and "403" in fn["reports_download_saved_file"]
    assert "_monthly_allowed_types(admin)" in fn["reports_monthly_pdf"] and "rejected" in fn["reports_monthly_pdf"]


def test_report_type_scopes():
    src = open(os.path.join(SRC, "main.py"), encoding="utf-8").read()
    t = ast.parse(src)
    d = next(n for n in t.body if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "_REPORT_TYPES_BY_ROLE")
    text = ast.unparse(d.value)
    assert "ROLE_ASSISTANT: {REPORT_TYPE_ATTENDANCE}" in text
    fin = text.split("ROLE_FINANCE:")[1]
    assert "REPORT_TYPE_COMPREHENSIVE" not in fin and "REPORT_TYPE_PAYROLL" in fin


def test_golden_matrix_unchanged():
    """Any new/removed route or changed guard fails here and needs a conscious golden update."""
    golden = json.load(open(os.path.join(HERE, "golden_route_guards.json"), encoding="utf-8"))
    assert by_key == golden


def test_tier_recalc_routes_are_hr_and_finance():
    keys = [k for k in by_key if "/leave/tier-recalc" in k]
    assert len(keys) == 4
    for k in keys:
        assert roles_of(by_key[k]) == {"system_admin", "finance"}, k


def test_audit_page_is_hr_and_finance_read_only_and_has_no_write_route():
    """Mo, 3 Dec 2026 18:41 ("2"): finance may view the audit page; backup creation stays admin-only."""
    assert roles_of(by_key["GET /settings/audit"]) == {"system_admin", "finance"}
    assert not [k for k in by_key if k.startswith("POST /settings/audit")]


def test_assistant_prepares_leave_but_does_not_post_a_balance_or_decide():
    """Mo 4 Dec 2026 20:57 : the assistant may create a draft leave record and review a carry consumption.
    It may not add a balance, confirm or cancel a leave record, or confirm a carry consumption."""
    for key in ('POST /leave/balances', 'POST /leave/records/{record_id}/confirm',
                'POST /leave/records/{record_id}/cancel', 'POST /leave/carry-consumption/{employee_id}/confirm'):
        assert roles_of(by_key[key]) == {'system_admin', 'finance'}, key
    for key in ('POST /leave/records', 'POST /leave/carry-consumption/{employee_id}/review'):
        assert 'assistant_manager' in roles_of(by_key[key]), key
