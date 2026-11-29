"""Clearance dues: the leave line, pure (item 9 backend, step 1).

Mo's decisions (relayed by the main agent; see docs/CLEARANCE_DUES_LINE.md):
- Six months or more: the annual days Mo decided at settlement are ADDED to the clearance dues.
  No leave balance is touched.
- Before six months (hire date to last work day, both counted): the leave entitlement is cancelled
  and annual leave already taken is DEDUCTED from the dues.

Single source: the latest termination-decision audit payload (leave_termination_decision.py).
This module reads that payload and moves nothing. It writes no ledger row, no payroll line and
does not render the form.

WRITER DEFAULTS (not Mo decisions, each is one line to change):
- Owner decision (29 Nov 12:39): ONLY basic salary enters all dues calculations and all deductions;
  bonuses of any type are outside them. So both the added decided days and the deduction for a
  leaver before six months are valued BASIC ONLY / 30 (calculate_leave_cash with a zero bonus).
- An unknown or incomplete decision gives NO amount. It is never treated as zero.
- The decided days are never re-typed on the clearance form; they are read from the decision.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from fractions import Fraction

DEFAULT_VALUATION = 'basic_only_over_30'

ADD = 'add'                # six months or more: days added
DEDUCT = 'deduct'          # before six months: taken days deducted
INCOMPLETE = 'incomplete'  # unknown, shown as incomplete, no amount
NO_DECISION = 'no_decision'

_MODES = ('none', 'all', 'days')
# The only valuation text the writer records today (leave_termination_decision.record_decision).
KNOWN_DEDUCTION_VALUATIONS = ('owner decision 29 Nov: taken days x basic salary only / 30, bonuses excluded from all dues and deductions',)
# Rows saved before the 29 Nov 12:37 decision used basic + performance. They are not trusted:
# the line is incomplete until the decision is saved again.
KNOWN_INFORMATION_VALUATIONS = ('owner decision 29 Nov: decided days x basic salary only / 30, bonuses excluded from all dues and deductions',)
SUPERSEDED_DEDUCTION_VALUATIONS = ('writer default: taken days x (basic + performance bonus) / 30',)
_BASIS_KEYS = ('payroll_item_id', 'period_start', 'period_end')

INCOMPLETE_MESSAGES_AR = {
    'six_month_status_unknown': 'قرار قديم لا يحمل حالة الستة أشهر: أعد حفظ قرار الإجازة من شاشة القرار.',
    'information_valuation_superseded': 'قرار قديم بقيمة يوم قبل قرار الأساسي فقط: أعد حفظ قرار الإجازة من شاشة القرار.',
    'deduction_valuation_superseded': 'قرار قديم بقيمة يوم قبل قرار الأساسي فقط: أعد حفظ قرار الإجازة من شاشة القرار.',
}
GENERIC_INCOMPLETE_AR = 'قرار الإجازة غير مكتمل: راجع شاشة القرار وأعد حفظه.'


def incomplete_message_ar(reason):
    return INCOMPLETE_MESSAGES_AR.get(reason, GENERIC_INCOMPLETE_AR)


class ClearanceDuesError(ValueError):
    """The decision payload is malformed (not merely incomplete)."""


@dataclass(frozen=True)
class ClearanceLeaveLine:
    status: str
    days: Fraction                 # annual days that add to the dues (0 when cancelled or deducting)
    signed_amount: Decimal | None  # + added, - deducted, None when no amount can be stated
    reason: str                    # machine code, why incomplete or what applied
    operation_id: str | None = None
    evidence_sha256: str | None = None
    basis: tuple | None = None            # (payroll_item_id, period_start, period_end) of the valuation
    deduction_valuation: str | None = None
    valuation: str = DEFAULT_VALUATION


def _money(value, field):
    if value is None:
        return None
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ClearanceDuesError(f'{field} is not a number')
    if not amount.is_finite() or amount < 0:
        raise ClearanceDuesError(f'{field} must be finite and not negative')
    return amount


def _days(value, field):
    if value is None:
        return None
    try:
        days = Fraction(str(value))
    except (ValueError, ZeroDivisionError):
        raise ClearanceDuesError(f'{field} is not a number')
    if days < 0:
        raise ClearanceDuesError(f'{field} must not be negative')
    return days


def clearance_leave_line(payload) -> ClearanceLeaveLine:
    """Pure: one decision payload in, the signed leave line out."""
    if payload is None:
        return ClearanceLeaveLine(NO_DECISION, Fraction(0), None, 'no_decision_recorded')
    basis = payload.get('basis')
    ident = dict(operation_id=payload.get('operation_id'), evidence_sha256=payload.get('evidence_sha256'),
        basis=None if not basis else tuple(basis.get(k) for k in _BASIS_KEYS),
        deduction_valuation=payload.get('deduction_valuation'))
    if payload.get('mode') not in _MODES:
        raise ClearanceDuesError('decision mode is not none, all or days')
    under = payload.get('under_six_months')
    if under is None:
        return ClearanceLeaveLine(INCOMPLETE, Fraction(0), None, 'six_month_status_unknown', **ident)
    if not isinstance(under, bool):
        raise ClearanceDuesError('under_six_months must be true or false')
    if payload.get('entitlement_cancelled') is not under:
        raise ClearanceDuesError('entitlement_cancelled must equal under_six_months')
    if under:
        if _days(payload.get('days'), 'days'):
            raise ClearanceDuesError('decided days must be zero before six months')
        taken = _days(payload.get('deduction_days'), 'deduction_days')
        amount = _money(payload.get('deduction_amount'), 'deduction_amount')
        if taken is None:
            return ClearanceLeaveLine(INCOMPLETE, Fraction(0), None, 'deduction_days_unknown', **ident)
        valuation = ident['deduction_valuation']
        if valuation in SUPERSEDED_DEDUCTION_VALUATIONS:
            return ClearanceLeaveLine(INCOMPLETE, Fraction(0), None, 'deduction_valuation_superseded', **ident)
        if valuation not in KNOWN_DEDUCTION_VALUATIONS:
            raise ClearanceDuesError('unknown deduction valuation')
        if ident['basis'] is not None and any(v is None for v in ident['basis']):
            raise ClearanceDuesError('payroll basis is incomplete')
        if taken == 0:
            return ClearanceLeaveLine(DEDUCT, Fraction(0), Decimal('0.00'), 'nothing_taken', **ident)
        if amount is None:
            return ClearanceLeaveLine(INCOMPLETE, Fraction(0), None, 'deduction_basis_missing', **ident)
        if ident['basis'] is None:
            raise ClearanceDuesError('deduction amount without a recorded payroll basis')
        return ClearanceLeaveLine(DEDUCT, Fraction(0), -amount, 'entitlement_cancelled_taken_deducted', **ident)
    info_valuation = payload.get('information_valuation')
    if info_valuation is not None and info_valuation not in KNOWN_INFORMATION_VALUATIONS:
        raise ClearanceDuesError('unknown information valuation')
    days = _days(payload.get('days'), 'days')
    if days is None:
        return ClearanceLeaveLine(INCOMPLETE, Fraction(0), None, 'decided_days_unknown', **ident)
    if days == 0:
        return ClearanceLeaveLine(ADD, Fraction(0), Decimal('0.00'), 'none_decided', **ident)
    amount = _money(payload.get('information_amount'), 'information_amount')
    if amount is None:
        return ClearanceLeaveLine(INCOMPLETE, days, None, 'valuation_basis_missing', **ident)
    if info_valuation is None:
        # Saved before the basic-only decision (basic + performance): do not trust, save again.
        return ClearanceLeaveLine(INCOMPLETE, days, None, 'information_valuation_superseded', **ident)
    return ClearanceLeaveLine(ADD, days, amount, 'decided_days_added', **ident)


def leave_line_fresh(line: ClearanceLeaveLine, current_payload, current_evidence_sha256) -> bool:
    """Save-time check. current_evidence_sha256 must be recomputed by the caller from
    through_date_information (register, payroll and leave drift show up there). Comparing the stored
    payload with itself cannot see that drift, so a missing digest is never fresh."""
    if current_payload is None or line.operation_id is None or not current_evidence_sha256:
        return False
    return (current_payload.get('operation_id') == line.operation_id
            and current_payload.get('evidence_sha256') == line.evidence_sha256
            and current_evidence_sha256 == line.evidence_sha256)


def consumption_payload(operation_id: str, line: ClearanceLeaveLine, shown_total: Decimal | None,
                        current_evidence_sha256) -> dict:
    """Body of the one idempotent audit row written when the form is generated. No ledger effect."""
    if line.status not in (ADD, DEDUCT) or line.signed_amount is None:
        raise ClearanceDuesError('an incomplete leave line cannot be consumed')
    if not current_evidence_sha256 or current_evidence_sha256 != line.evidence_sha256:
        raise ClearanceDuesError('evidence changed since the decision; save the decision again')
    if len(operation_id) != 64 or any(c not in '0123456789abcdef' for c in operation_id):
        raise ClearanceDuesError('one-time operation id required')
    if line.status == DEDUCT and line.deduction_valuation not in KNOWN_DEDUCTION_VALUATIONS:
        raise ClearanceDuesError('unknown deduction valuation')
    basis = None if line.basis is None else dict(zip(_BASIS_KEYS, line.basis))
    return dict(operation_id=operation_id, decision_operation_id=line.operation_id,
        evidence_sha256=line.evidence_sha256, status=line.status, days=str(line.days),
        signed_amount=format(line.signed_amount, 'f'), valuation=line.valuation,
        basis=basis, deduction_valuation=line.deduction_valuation,
        shown_total=None if shown_total is None else format(shown_total, 'f'),
        posted=False, ledger_effect=False)
