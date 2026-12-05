"""Source-bound annual year-end review, no cash payment or ledger mutation.

Full entitlement is verified against one unambiguous earned-year tier. A year
with changing tiers refuses here until an explicit entitlement-basis workflow
exists. No December-tier, average-tier or half-unused-balance policy is invented.
"""
from fractions import Fraction

from app.department_workbook_guard import bounded_workbook_operation
from app.leave_annual_settlement import annual_settlement_split
from app.leave_completed_year_source import review_completed_year_source
from app.leave_exact_amount import as_fraction, canonical_amount, exact_sum, ledger_amount
from app.leave_month_earning import digest
from app.models import Employee


def year_earned_annual_days(db, *, employee_id, source_year):
    """Annual days actually earned in the year: the verified monthly receipts plus their corrections, exact."""
    from datetime import date
    from sqlalchemy import select
    from app.leave_month_earning import _verify_receipt
    from app.leave_month_correction import verify_correction_receipt
    from app.models import LeaveMonthCorrection, LeaveMonthEarning
    rows = db.scalars(select(LeaveMonthEarning).where(LeaveMonthEarning.employee_id == employee_id)
        .order_by(LeaveMonthEarning.month_start)).all()
    total = Fraction()
    for row in rows:
        result = _verify_receipt(db, row)
        # The year an entry belongs to is the month it was earned, not the month of the receipt that released it: a
        # held annual month released later sits inside a later receipt and would otherwise inflate that year's cap
        # while the year that earned it loses the days (M15).
        total += sum((Fraction(item['amount']) for item in result['ledger']
                      if item['category'] == 'A' and item['kind'] == 'earned'
                      and str(item.get('earning_month') or '').startswith(f'{source_year}-')), Fraction())
    # A corrected month keeps its original receipt, so the receipt sum above still holds the uncorrected figure. The
    # correction's own reversal and replacement rows carry the difference and are the only record of it (M1); without
    # them the settlement cap is computed on a total that was never earned.
    corrections = db.scalars(select(LeaveMonthCorrection).where(LeaveMonthCorrection.employee_id == employee_id,
        LeaveMonthCorrection.month_start >= date(source_year, 1, 1),
        LeaveMonthCorrection.month_start <= date(source_year, 12, 1))
        .order_by(LeaveMonthCorrection.month_start, LeaveMonthCorrection.sequence)).all()
    for correction in corrections:
        for item in verify_correction_receipt(db, correction)['ledger']:
            if item['category'] == 'A':
                total += Fraction(item['signed'])
    # Days released by the standalone annual release are written only into its leave_annual_released audit and sit in
    # no receipt, so the receipt walk above cannot see them. The same verified helper the cash-out source uses proves
    # those rows, and each counts in the year it was earned (Main, 4 Dec 2026).
    from app.leave_month_earning import verified_annual_release_ledger_ids
    from app.models import LeaveBalanceTransaction
    released = verified_annual_release_ledger_ids(db, employee_id)
    if released:
        for released_row in db.scalars(select(LeaveBalanceTransaction).where(
                LeaveBalanceTransaction.id.in_(released))).all():
            if released_row.earning_year == source_year:
                total += as_fraction(ledger_amount(released_row))
    return total


def cash_paid_for_source_year(db, *, employee_id, leave_type_id, source_year, exclude_cash_out_id=None):
    """Cash days already paid against one source year, exact.

    Mo 1 Dec 2026 19:28 (through Main): the half cap is on the total cash for the source year, so a manual
    cash-out of the same year's days comes off the settlement's half. A receipt with an explicit source_year
    belongs to it. A manual receipt without one is attributed by the annual earning rows it debited, which is
    the year those days were earned, not the day the cash was paid.
    """
    import json
    from sqlalchemy import select
    from app.models import LeaveBalanceTransaction, LeaveCashOut
    total = Fraction()
    rows = db.scalars(select(LeaveCashOut).where(LeaveCashOut.employee_id == employee_id,
                                                LeaveCashOut.leave_type_id == leave_type_id)).all()
    for row in rows:
        if exclude_cash_out_id is not None and row.id == exclude_cash_out_id:
            continue
        source = json.loads(row.source_json or '{}')
        year = source.get('source_year')
        if year is None:
            ledger_ids = source.get('ledger_ids') or [row.ledger_id]
            for ledger_id in ledger_ids:
                ledger = db.get(LeaveBalanceTransaction, ledger_id, populate_existing=True)
                key = (ledger.source_operation_key or '') if ledger else ''
                if key.startswith('month_earning:'):
                    try:
                        year = int(key.split(':')[2][:4])
                    except (IndexError, ValueError):
                        year = None
                    break
        if year == source_year:
            total += as_fraction(row.days_canonical)
    return total


def annual_cash_cap(db, *, employee_id, leave_type_id, ledger_ids, source_year=None):
    """The half cap that binds a manual annual cash-out, on the year the debited days were earned.

    Mo 1 Dec 2026 19:28 (through Main): manual cash-out and the annual settlement both draw on the same
    year's half, so the manual path is capped the same way. The year comes from an explicit source_year or
    from the annual earning rows the cash-out debits. No attribution means the released balance stays the
    only cap, because a carried balance from another year was never part of this year's half.
    """
    from app.models import LeaveBalanceTransaction
    years = set()
    if source_year is not None:
        years.add(source_year)
    for ledger_id in ledger_ids or ():
        ledger = db.get(LeaveBalanceTransaction, ledger_id, populate_existing=True)
        key = (ledger.source_operation_key or '') if ledger else ''
        if key.startswith('month_earning:'):
            try:
                years.add(int(key.split(':')[2][:4]))
            except (IndexError, ValueError):
                pass
    if not years:
        return None
    total = Fraction()
    for year in sorted(years):
        half = year_earned_annual_days(db, employee_id=employee_id, source_year=year) / 2
        paid = cash_paid_for_source_year(db, employee_id=employee_id, leave_type_id=leave_type_id, source_year=year)
        total += max(half - paid, Fraction())
    return total


@bounded_workbook_operation
def review_annual_settlement(db, *, source_selection, full_annual_entitlement, other_half_action):
    """Earned-year basis only (settlement_basis=earned_year_v1; Mo 30 Nov 2026 1:01:09 AM and 1:03:26 AM, every employee).
    full_annual_entitlement must be None: an explicit 15/21/30 can no longer create a new settlement review or plan."""
    if full_annual_entitlement is not None:
        raise ValueError('Annual settlement uses the earned-year basis; an explicit full entitlement is not accepted.')
    if db.new or db.dirty or db.deleted:
        raise ValueError('Clean annual settlement review required.')
    # Annual-only dispatch, not a change to current earning or the old
    # completed-year API. The current verified opening determines its scope.
    from app.leave_opening_source import read_confirmed_opening_source
    from datetime import date
    identity = {k: source_selection[k] for k in ('actor_id','session_id','session_version','expected_epoch')}
    reviews, _policy, _opening_digest = read_confirmed_opening_source(db,
        selection_id=source_selection['selection_id'], **identity)
    baselines = {date.fromisoformat(row['effective_start']) for row in reviews}
    if len(baselines) != 1:
        raise ValueError('One explicit opening baseline required.')
    baseline = baselines.pop()
    if type(source_selection['source_year']) is int and baseline.year < source_selection['source_year']:
        from app.leave_year2_recorded_source import build_year2_recorded_source
        built = build_year2_recorded_source(db, **source_selection)
        source = dict(source=built['stored']['source'], source_digest=built['stored']['source_digest'],
            amount=built['amount'], held_annual=built['held_annual'])
        completed = source['source']['own']
    else:
        source = review_completed_year_source(db, **source_selection)
        completed = source['source']
    if completed['source']['leave_type_code'] != 'annual':
        raise ValueError('Annual settlement requires the actual annual leave type.')
    covered = set(completed['covered_months'])
    earned_basis = True
    employee = db.get(Employee, source_selection['employee_id'], populate_existing=True)
    total = exact_sum((source['amount'], source['held_annual']))
    released = source['held_annual'] == 0
    earned_days = year_earned_annual_days(db, employee_id=employee.id, source_year=source_selection['source_year']) if earned_basis else None
    paid = cash_paid_for_source_year(db, employee_id=employee.id, leave_type_id=source_selection['leave_type_id'],
        source_year=source_selection['source_year'])
    split = annual_settlement_split(full_annual_entitlement=full_annual_entitlement, earned_year_days=earned_days,
        remaining=total, hire_date=employee.hire_date, source_year=source_selection['source_year'],
        other_half_action=other_half_action, annual_release_proven=released, cash_already_paid=paid)
    # The owner's latest examples explicitly retain the full entitlement / 2
    # basis, cap it by positive unused days, then carry the unused amount left.
    payload = dict(employee_id=employee.id, leave_type_id=source_selection['leave_type_id'],
        source_year=source_selection['source_year'], source_digest=source['source_digest'],
        source=source['source'],
        remaining=canonical_amount(total), released_remaining=canonical_amount(source['amount']),
        held_remaining=canonical_amount(source['held_annual']), other_half_action=other_half_action,
        cash_days=canonical_amount(split.cash_days), carried_days=canonical_amount(split.carried_days),
        cleared_days=canonical_amount(split.cleared_days), held_days=canonical_amount(split.held_days),
        late_year_preservation=split.late_year_preservation, ledger_delta='0/1',
        cash_already_paid=canonical_amount(paid),
        cash_payment_committed=False, operational_spending_allowed=False)
    if earned_basis:
        payload.update(settlement_basis='earned_year_v1', earned_year_days=canonical_amount(earned_days))
    else:
        payload['full_annual_entitlement'] = full_annual_entitlement
    if Fraction(payload['cash_days']) + Fraction(payload['carried_days']) + Fraction(payload['cleared_days']) != total:
        raise ValueError('Annual settlement does not conserve the verified unused source.')
    return dict(plan=payload, reviewed_digest=digest(payload), posting_allowed=False)
