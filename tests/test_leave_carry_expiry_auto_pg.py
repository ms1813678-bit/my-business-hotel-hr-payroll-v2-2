"""The automatic exclusion posts a real expired grant once, as the named system principal.

Main's decision (9 Dec 2026): days that have expired are not balance from the moment the window closes, so
the exclusion is posted by the system as soon as it is proven. This runs the real automatic pass against a
real grant built by the real carry workflow, not hand-made rows.
"""
from datetime import date
from fractions import Fraction

import pytest
from sqlalchemy import func, select

from app.leave_carry_expiry_auto import AUTO_REASON_CODE, expire_due_grants
from app.models import AuditLog, LeaveBalanceTransaction, LeaveCarryExpiry
from app.system_guard import SYSTEM_EXPIRY_PRINCIPAL
from tests.test_department_workbook_store import context  # noqa: F401
from tests.test_leave_carry_expiry import prepared_expiry
from tests.test_leave_completed_year_source import prior_year  # noqa: F401
from tests.test_leave_historical_evidence import history_context  # noqa: F401
from tests.test_leave_next_year_earning import FULL

SYSTEM = dict(system_principal=SYSTEM_EXPIRY_PRINCIPAL, expected_epoch=None)


def counts(db):
    return tuple(db.scalar(select(func.count()).select_from(m))
                 for m in (LeaveCarryExpiry, LeaveBalanceTransaction))


@pytest.mark.parametrize('prior_year', [{'hire_date': FULL, 'used_annual': 6}], indirect=True)
def test_the_automatic_pass_posts_the_proven_exclusion_once_as_the_system_principal(prior_year):
    db, call, usage, review = prepared_expiry(prior_year, 'W')
    before = counts(db)
    result = expire_due_grants(db, as_of=date(2026, 5, 1), reason=AUTO_REASON_CODE, **SYSTEM)
    # The pass posts every grant it can prove, and the one this test built is among them.
    entry = next(p for p in result['posted'] if p['grant_id'] == call['grant_id'])
    assert entry['excluded'] == review['plan']['excluded']
    assert counts(db) == (before[0] + len(result['posted']), before[1] + len(result['posted']))
    posted = db.scalar(select(LeaveCarryExpiry).where(LeaveCarryExpiry.grant_id == call['grant_id']))
    ledger = db.get(LeaveBalanceTransaction, posted.ledger_id)
    # The ledger row and the audit row both name the system principal, never a person.
    assert ledger.created_by == SYSTEM_EXPIRY_PRINCIPAL
    from app.leave_exact_amount import ledger_amount
    assert Fraction(ledger_amount(ledger)) == -Fraction(review['plan']['excluded'])
    audit = db.scalar(select(AuditLog).where(AuditLog.entity_id == posted.id))
    assert audit.actor == SYSTEM_EXPIRY_PRINCIPAL and audit.reason == AUTO_REASON_CODE
    # A second pass adds nothing: the grant already carries its recorded exclusion.
    after = counts(db)
    again = expire_due_grants(db, as_of=date(2026, 5, 1), reason=AUTO_REASON_CODE, **SYSTEM)
    assert [p for p in again['posted'] if p['grant_id'] == call['grant_id']] == []
    assert counts(db) == after
