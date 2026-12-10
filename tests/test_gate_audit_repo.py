"""The reverse call-graph audit: every route that can reach the exclusive gate must declare it.

the analyzer (scripts/gate_audit.py, 10 Dec 2026) walks UP from take_exclusive_credential_gate, which is the only
direction that catches a route reaching the gate through a function referenced as an argument
(`bounded_workbook_operation(leave_write_guard)`) or through a helper nested beside it in a router factory. A forward
sweep missed `POST /leave/month-review/earning/{c}/{e}/review` and the screen answered 500.

The count is pinned so a route that stops being detected fails here too, not only a new undeclared one.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from gate_audit import audit


def test_no_route_reaches_the_exclusive_gate_without_declaring_it():
    rows = audit(ROOT)
    undeclared = [f"{row['method']} {row['route']} ({row['path']}:{row['line']}, via {row['via']})"
                  for row in rows if not row["declared"]]
    assert undeclared == [], "routes reach the exclusive credential gate without declaring it: " + "; ".join(undeclared)


# The exact set of routes that reach the exclusive gate at this head: (method, route as written, file). A route that
# STARTS reaching the gate changes this set and the test fails until it is updated on purpose; a route that STOPS
# reaching it (someone removed its guard, and it quietly leaves the audit's list) fails the same way. A count or a text
# search for a function name catches neither reliably (Instinct, 10 Dec 2026). `route` is the expression as the source
# writes it, so `root + '/review'` is pinned as that, not as a resolved path.
PINNED_GATE_ROUTES = {
    ('POST', '/ai/approve', 'app/main.py'),
    ('POST', '/attendance/shift-evidence/{comparison_id}/{employee_id}/confirm', 'app/shift_day_routes.py'),
    ('POST', '/attendance/shift-evidence/{comparison_id}/{employee_id}/review', 'app/shift_day_routes.py'),
    ('POST', '/forms/salary-certificate/issue', 'app/salary_certificate_routes.py'),
    ('POST', '/leave/balance-explanation', 'app/leave_balance_explanation_routes.py'),
    ('POST', '/leave/departments/compare', 'app/department_workflow_routes.py'),
    ('POST', '/leave/departments/export', 'app/department_workflow_routes.py'),
    ('POST', '/leave/departments/return', 'app/department_workflow_routes.py'),
    ('POST', '/leave/month-review/reconciliation-approve', 'app/leave_reconciliation_editor_routes.py'),
    ('POST', '/leave/month-review/reconciliation-draft', 'app/leave_reconciliation_editor_routes.py'),
    ('POST', '/leave/month-review/reconciliation-record', 'app/leave_reconciliation_editor_routes.py'),
    ('POST', '/leave/month-review/reconciliation-snapshot', 'app/leave_reconciliation_editor_routes.py'),
    ('POST', '/leave/opening/confirm-source', 'app/leave_manual_opening_routes.py'),
    ('POST', '/leave/opening/policy-defaults', 'app/leave_manual_opening_routes.py'),
    ('POST', '/leave/opening/review', 'app/leave_manual_opening_routes.py'),
    ('POST', '/leave/policies/confirm', 'app/leave_policy_routes.py'),
    ('POST', '/leave/policies/impact', 'app/leave_policy_impact_routes.py'),
    ('POST', '/leave/policies/preview', 'app/leave_policy_routes.py'),
    ('POST', '/leave/records/{record_id}/confirm', 'app/main.py'),
    ('POST', '/login', 'app/main.py'),
    ('POST', '/login/recover', 'app/main.py'),
    ('POST', '/payroll/items/{item_id}/allowances', 'app/allowance_routes.py'),
    ('POST', '/payroll/items/{item_id}/overtime-days/confirm', 'app/overtime_day_routes.py'),
    ('POST', '/payroll/items/{item_id}/overtime-days/monthly', 'app/overtime_day_routes.py'),
    ('POST', '/payroll/items/{item_id}/overtime-days/review', 'app/overtime_day_routes.py'),
    ('POST', '/schedules/export', 'app/schedule_routes.py'),
    ('POST', '/schedules/return', 'app/schedule_routes.py'),
    ('POST', '/schedules/security-export', 'app/schedule_routes.py'),
    ('POST', '/settings/accounts', 'app/main.py'),
    ('POST', '/settings/accounts/recovery-codes', 'app/main.py'),
    ('POST', '/settings/accounts/sessions/{session_id}/end', 'app/main.py'),
    ('POST', '/settings/accounts/{account_id}/activate', 'app/main.py'),
    ('POST', '/settings/accounts/{account_id}/deactivate', 'app/main.py'),
    ('POST', '/settings/accounts/{account_id}/reset-password', 'app/main.py'),
    ('POST', '/settings/advance-policy', 'app/advance_policy_routes.py'),
    ('POST', '/settings/backup/restore', 'app/main.py'),
    ('POST', '/settings/password', 'app/main.py'),
    ('POST', '/settings/telegram', 'app/main.py'),
    ('POST', '/settings/telegram/bind-confirm', 'app/main.py'),
    ('POST', '/settings/telegram/bind-link', 'app/main.py'),
    ('POST', '/settings/telegram/test', 'app/main.py'),
    ('POST', 'root', 'app/leave_termination_decision_routes.py'),
    ('POST', "root + '/batches'", 'app/leave_tier_recalc_routes.py'),
    ('POST', "root + '/batches/{batch_id}/decide'", 'app/leave_tier_recalc_routes.py'),
    ('POST', "root + '/confirm'", 'app/leave_annual_settlement_routes.py'),
    ('POST', "root + '/confirm'", 'app/leave_carry_consumption_routes.py'),
    ('POST', "root + '/confirm'", 'app/leave_carry_expiry_routes.py'),
    ('POST', "root + '/confirm'", 'app/leave_carry_grant_routes.py'),
    ('POST', "root + '/confirm'", 'app/leave_cash_out_routes.py'),
    ('POST', "root + '/confirm'", 'app/leave_month_earning_routes.py'),
    ('POST', "root + '/confirm'", 'app/leave_opening_rebind_routes.py'),
    ('POST', "root + '/confirm'", 'app/leave_zero_decision_routes.py'),
    ('POST', "root + '/receipts/{receipt_id}/cancel'", 'app/leave_cash_out_routes.py'),
    ('POST', "root + '/reverse'", 'app/leave_carry_grant_routes.py'),
    ('POST', "root + '/reverse'", 'app/leave_zero_decision_routes.py'),
    ('POST', "root + '/review'", 'app/leave_annual_settlement_routes.py'),
    ('POST', "root + '/review'", 'app/leave_carry_consumption_routes.py'),
    ('POST', "root + '/review'", 'app/leave_carry_expiry_routes.py'),
    ('POST', "root + '/review'", 'app/leave_carry_grant_routes.py'),
    ('POST', "root + '/review'", 'app/leave_cash_out_routes.py'),
    ('POST', "root + '/review'", 'app/leave_month_earning_routes.py'),
    ('POST', "root + '/review'", 'app/leave_opening_rebind_routes.py'),
    ('POST', "root + '/review'", 'app/leave_zero_decision_routes.py'),
}


def test_the_set_of_routes_that_reach_the_gate_is_exactly_the_pinned_set():
    found = {(row["method"], row["route"], Path(row["path"]).resolve().relative_to(ROOT).as_posix())
             for row in audit(ROOT)}
    assert found == PINNED_GATE_ROUTES, (
        "reaching the gate now but not pinned: " + repr(sorted(found - PINNED_GATE_ROUTES))
        + "; pinned but no longer reaching it: " + repr(sorted(PINNED_GATE_ROUTES - found)))
    assert len(PINNED_GATE_ROUTES) == 63


# Where a `writing` keyword still exists in app/: (file, "def" for a parameter or "call" for a keyword argument, the
# function it sits in). The four leave route modules take the flag from the request now (request_writes); what is left
# is the SERVICES below, which are called from routes and from code with no request at all (scripts, background work,
# tests), so there is nothing to derive the flag from. A new `writing=` anywhere else fails here until it is pinned on
# purpose, and one that disappears fails too: "the route derives it" without a test that pins it is a comment, and a
# comment is not a guard (Instinct, 10 Dec 2026).
WRITING_KEYWORD_SITES = {
    ('app/department_preparation_workflow.py', 'call', '_confirmed_department_projection'),
    # The workbook source read grew the same flag on 10 Dec 2026: it took the exclusive gate unconditionally, so every
    # clearance request took it inside a read and answered 500. The read is told which it is by its caller.
    ('app/department_preparation_workflow.py', 'call', '_manual_department_projection'),
    ('app/department_workbook_source.py', 'def', 'read_workbook_source'),
    ('app/department_preparation_workflow.py', 'call', 'prepare_confirmed_source_department_export'),
    ('app/department_preparation_workflow.py', 'call', 'prepare_department_return_fingerprint_review'),
    ('app/department_preparation_workflow.py', 'call', 'prepare_manual_department_export'),
    ('app/department_preparation_workflow.py', 'def', '_confirmed_department_projection'),
    ('app/department_preparation_workflow.py', 'def', '_manual_department_projection'),
    ('app/leave_carry_consumption.py', 'def', 'consumption_guard'),
    ('app/leave_carry_consumption_routes.py', 'call', 'options'),
    ('app/leave_policy_impact.py', 'call', 'preview_earned_policy_impact'),
    ('app/leave_source_reconciliation.py', 'call', 'reconcile_selected_opening'),
    ('app/leave_source_reconciliation.py', 'def', 'reconcile_selected_opening'),
    ('app/leave_termination_decision.py', 'call', 'record_decision'),
    ('app/leave_termination_decision.py', 'call', 'through_date_information'),
    ('app/leave_termination_decision.py', 'def', 'through_date_information'),
    ('app/leave_termination_evidence.py', 'call', 'read_termination_evidence'),
    ('app/leave_termination_evidence.py', 'def', 'read_termination_evidence'),
}


def _writing_keyword_sites():
    import ast

    found = set()
    for path in sorted((ROOT / "app").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        parents = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}

        def owner(node):
            while node in parents and not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                node = parents[node]
            return getattr(node, "name", "<module>")

        relative = path.relative_to(ROOT).as_posix()
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                arguments = node.args.posonlyargs + node.args.args + node.args.kwonlyargs
                if any(argument.arg == "writing" for argument in arguments):
                    found.add((relative, "def", node.name))
            if isinstance(node, ast.Call) and any(keyword.arg == "writing" for keyword in node.keywords):
                found.add((relative, "call", owner(node)))
    return found


def test_the_only_places_that_still_take_a_writing_keyword_are_the_pinned_services():
    found = _writing_keyword_sites()
    assert found == WRITING_KEYWORD_SITES, (
        "a `writing` keyword now but not pinned: " + repr(sorted(found - WRITING_KEYWORD_SITES))
        + "; pinned but gone: " + repr(sorted(WRITING_KEYWORD_SITES - found)))
