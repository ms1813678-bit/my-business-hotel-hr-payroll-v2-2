"""Cumulative earned-only planning projection, no usable-credit/posting authority.

Consumes the locked DB fact snapshot, explicit tier schedule/policy and exact
resolved carry/opening evidence. Never substitutes all-time ledger SUM, an
unknown register day, or a current-active flag for these sources. Caller must
keep source transaction alive and bind selected inputs into its source digest.
"""
import json
from app.absence_weight_math import extra_unpaid
from calendar import monthrange
from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal, localcontext
from hashlib import sha256

from app.department_workbook import BalanceSnapshot, DepartmentWorkbookEmployee
from app.department_workbook_source import WorkbookSourceFacts
from app.leave_day_calculations import (
    annual_month_accrued,
    employed_dates,
    holiday_credit,
    weekly_accrued,
)
from app.leave_policy_preview import LeavePolicy, annual_deductible_count


@dataclass(frozen=True)
class EarnedWorkbookProjection:
    employees: tuple[DepartmentWorkbookEmployee, ...]
    source_digest: str
    earned_only: bool = True
    establishes_spendable_credit: bool = False
    unresolved_target_days: tuple[tuple[int, int], ...] = ()
    opening_effective_start: date | None = None
    integrity_sha256: str = ''
    policy_independent_source_sha256: str = ''



class UnknownEmployedDay(ValueError):
    """An employed day has no leave register entry, so the earned figure would be a guess. Carries the employee."""

    def __init__(self, employees, basis=None):
        self.employees = tuple(employees)
        # The opening basis the projection was asked for. The screen names it, because "a day has no register entry"
        # without a date leaves the person guessing which month to complete (Main, 9 Dec 2026).
        self.basis = basis
        super().__init__('Unknown employed day prevents earned projection.')

# One definition of an empty register cell, used by every check in this module. The same file used to call '\'\'' empty
# in one check and evidence in another, so an employee with a service gap whose days are blank was refused with
# "Remove the code on that day" when there was no code on it at all (reviewer, through Main, 9 Dec 2026).
EMPTY_CELL = (None, '', '—')


def has_evidence(code):
    """True when the register cell carries a real code, not an empty cell."""
    return code not in EMPTY_CELL


def project_earned_workbook(*, facts: WorkbookSourceFacts, policy: LeavePolicy,
                            opening: dict[tuple[int, str], Decimal],
                            annual_tiers: dict[tuple[int, date], int],
                            planning_target_month: bool = False,
                            opening_effective_start: date | None = None,
                            tier_segments: dict | None = None) -> EarnedWorkbookProjection:
    """Prior-month days must be resolved. Output is NOT released annual credit.

    Explicit target-month planning may project unknown service days without
    assigning attendance codes. Known U/S still reduce projected accrual.
    Unknown counts remain explicit and final balances require real evidence.

    Year is explicitly calendar, confirmed owner basis. Tier schedule comes
    from separately resolved anniversary/age/insurance evidence, not a guessed
    constant. Opening covers carry once by category, including negative debt.
    Availability windows/settlements are NOT solved here; caller must select
    valid opening evidence. No missing opening is inferred zero.
    """
    if not isinstance(facts, WorkbookSourceFacts) or not isinstance(policy, LeavePolicy):
        raise TypeError('Explicit source facts and resolved policy required.')
    source = json.loads(facts.canonical_json)
    target = date.fromisoformat(source['month_start'])
    first = date.fromisoformat(source['window_start'])
    if policy.annual_year_basis != 'calendar' or first != date(target.year, 1, 1):
        raise ValueError('Calendar year source window required.')
    if facts.missing_service_employee_ids:
        raise ValueError('Resolve missing service evidence before projection.')
    basis_start = opening_effective_start or first
    if type(basis_start) is not date:
        raise ValueError('Opening basis must be a date.')
    # Main, 9 Dec 2026: a hire in May is an ordinary case, so a basis inside the window is shown from its own date, and a
    # basis before the window start is shown from the window start. Only a basis AFTER the selected month has no meaning.
    # Clipping here, before the range check, is the same clipping the month loop already applies: usage after the basis is
    # still counted once, so clipping adds no accrual.
    if basis_start > date(target.year, target.month, monthrange(target.year, target.month)[1]):
        raise ValueError('Opening basis must not be after the selected month.')
    # The date the opening actually claims, kept for the usage rule below: the accrual basis is clipped to the window
    # start, but usage between the claimed basis and the window start still counts.
    basis_claimed = basis_start
    basis_start = max(basis_start, first)
    ids = {e['id'] for e in source['employees']}
    expected = {(i, c) for i in ids for c in ('A', 'H', 'W')}
    if set(opening) != expected or any(not isinstance(v, Decimal) or not v.is_finite() for v in opening.values()):
        raise ValueError('Exact complete resolved opening evidence required.')
    months = [date(target.year, m, 1) for m in range(1, target.month + 1)]
    if set(annual_tiers) != {(i, month) for i in ids for month in months}:
        raise ValueError('Complete explicit annual tier schedule required.')
    if type(planning_target_month) is not bool:
        raise TypeError('Explicit planning mode required.')
    output = []
    unresolved = []
    for employee in source['employees']:
        i = employee['id']
        periods = [(date.fromisoformat(p['start_date']), date.fromisoformat(p['end_date']) if p['end_date'] else None)
                   for p in source['service_periods'] if p['employee_id'] == i]
        entries = {date.fromisoformat(r['work_date']): r['code'] for r in source['register'] if r['employee_id'] == i}
        # The last day this employee is recorded as serving. A code after it is evidence the termination review
        # reports (register_evidence_after_final_service_end_requires_review), not a conflict, and it is read the
        # same way whichever month is projected (Main, 9 Dec 2026: same input, same treatment).
        final_service_end = max((end for _start, end in periods if end is not None), default=None)
        heavy = {date.fromisoformat(r['work_date']) for r in source.get('absence_weights', []) if r['employee_id'] == i}
        earned = dict.fromkeys(('A', 'H', 'W'), Decimal(0))
        used_before = dict.fromkeys(('A', 'H', 'W'), Decimal(0))
        # Usage on a day between the opening basis and the window start. The accrual is clipped at the window start, but
        # usage never is: an opening recorded in November must still carry the usage of the rest of that year, or the
        # employee gains those days back (Main, 9 Dec 2026). Counted once, and only on a day the employee served.
        for row in source.get('pre_window_usage', ()):
            if row['employee_id'] != i or row['code'] not in used_before:
                continue
            day = date.fromisoformat(row['work_date'])
            if basis_claimed <= day < first and any(start <= day and (_end is None or day <= _end)
                                                  for start, _end in periods):
                used_before[row['code']] += Decimal(1)
        target_service = frozenset()
        with localcontext() as context:
            context.prec = 50
            for month in months:
                end = date(month.year, month.month, monthrange(month.year, month.month)[1])
                service = employed_dates(max(month, basis_start), end, periods) if end >= basis_start else frozenset()
                if month == target:
                    target_service = employed_dates(month, end, periods)
                unknown = {day for day in service if day not in entries or entries[day] is None}
                if any(has_evidence(entries.get(day)) and entries.get(day) not in ('U', 'S', 'W', 'H', 'A')
                       for day in service):
                    raise ValueError('Conflicting employed day prevents earned projection.')
                if unknown and not (month == target and planning_target_month):
                    raise UnknownEmployedDay((i,), basis_claimed)
                if month == target:
                    unresolved.append((i, len(unknown)))
                conflict = sorted(day for day, code in entries.items()
                    if max(month, basis_start) <= day <= end and day not in service
                    and has_evidence(code)
                    and not (final_service_end is not None and day > final_service_end))
                if conflict:
                    raise ValueError(
                        f'Day evidence outside service conflicts with source: employee {i}, day '
                        f'{conflict[0].isoformat()}. Remove the code on that day or correct the service period.')
                counts = {code: sum(entries.get(d) == code for d in service) for code in ('U', 'S', 'W', 'H', 'A')}
                extra = extra_unpaid(heavy, [d for d in service if entries.get(d) == 'U'])
                earned['W'] += weekly_accrued(len(service), counts['U'] + extra, counts['S'])
                split = (tier_segments or {}).get((i, month), ())
                if split and tuple(split) != ((annual_tiers[i, month], 1, end.day),):
                    # Day-exact tier switch: each run keeps tier*(employed-deductible)/(12*days_in_month).
                    for seg_tier, first_day, last_day in split:
                        run = [d for d in service if first_day <= d.day <= last_day]
                        run_counts = {code: sum(entries.get(d) == code for d in run) for code in ('U', 'S')}
                        run_counts['U'] += extra_unpaid(heavy, [d for d in run if entries.get(d) == 'U'])
                        earned['A'] += annual_month_accrued(seg_tier, end.day, len(run),
                            annual_deductible_count(run_counts['U'], run_counts['S'], policy))
                else:
                    earned['A'] += annual_month_accrued(annual_tiers[i, month], end.day, len(service),
                        annual_deductible_count(counts['U'] + extra, counts['S'], policy))
                holidays = {date.fromisoformat(h['holiday_date']) for h in source['holidays']
                            if month <= date.fromisoformat(h['holiday_date']) <= end}
                earned['H'] += holiday_credit(holidays, service, {d for d in service if entries.get(d) == 'S'},
                    credit_during_sick=policy.holiday_credit_during_sick)
                if month < target:
                    for code in used_before:
                        used_before[code] += Decimal(counts[code])
        output.append(DepartmentWorkbookEmployee(i, employee['code'], employee['full_name'],
            max(first, min(start for start, _end in periods)), target_service,
            *(BalanceSnapshot(opening[i, code], earned[code], used_before[code]) for code in ('A', 'H', 'W')),
            balance_usage_from=max(target, basis_start)))
    # Only a month that really splits is bound, so every projection without a split keeps its earlier digest.
    split_binding = {}
    day_splits = sorted([i, d.isoformat(), [list(x) for x in seg]]
        for (i, d), seg in (tier_segments or {}).items()
        if (i, d) in annual_tiers and tuple(seg) != ((annual_tiers[i, d], 1, monthrange(d.year, d.month)[1]),))
    if day_splits:
        split_binding = {'tier_rule': 'day_exact_v1', 'tier_segments': day_splits}
    binding = json.dumps({'facts': facts.digest, 'policy': asdict(policy),
        'planning_target_month': planning_target_month, 'opening_effective_start': basis_start.isoformat(),
        'opening': [[i, c, format(opening[i, c], 'f')] for i, c in sorted(opening)],
        'tiers': [[i, d.isoformat(), annual_tiers[i, d]] for i, d in sorted(annual_tiers)],
        **split_binding},
        sort_keys=True, separators=(',', ':'))
    result = EarnedWorkbookProjection(tuple(output), sha256(binding.encode()).hexdigest(),
                                    unresolved_target_days=tuple(unresolved), opening_effective_start=basis_start)
    from dataclasses import replace
    return replace(result, integrity_sha256=projection_integrity(result))


def projection_integrity(projection):
    payload = asdict(projection)
    payload.pop('integrity_sha256', None)
    def encode(value):
        if isinstance(value, Decimal): return format(value, 'f')
        if type(value) is date: return value.isoformat()
        if isinstance(value, frozenset): return sorted(d.isoformat() for d in value)
        raise TypeError('Unexpected projection field.')
    return sha256(json.dumps(payload, sort_keys=True, default=encode, separators=(',', ':')).encode()).hexdigest()
