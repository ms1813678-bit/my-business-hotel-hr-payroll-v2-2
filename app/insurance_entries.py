"""Per-month insurance evidence resolved from append-only HR entries.

An entry is a snapshot of (whole insurance years, date entered, birth date) that takes effect from its first unposted
month (`effective_month`, day 1). The entry in force for a month is the one with the greatest (effective_month, id)
that is not later than that month, so a correction never reaches a month already posted: new entries are only ever
created with an effective month after every posted month. Employees without entries keep the single employee row
values, so every source and binding built before entries existed stays byte-identical.
"""
from datetime import date


def entry_in_force(entries, month: date):
    """The entry in force for `month` (a first-of-month date), or None when no entry is yet in effect."""
    best = None
    for entry in entries:
        # A baseline (legacy mirror snapshot) has no effective month: it is in force for every month, below any entry.
        effective = entry.get('effective_month')
        if effective is None or date.fromisoformat(effective) <= month:
            if best is None or _rank(entry) > _rank(best):
                best = entry
    return best


def _rank(entry):
    return (entry.get('effective_month') is not None, entry.get('effective_month') or '', entry['id'])


def employee_as_of(employee: dict, entries, month: date) -> dict:
    """The employee row with the three insurance fields taken from the entry in force for `month`.

    No entries: the row is returned unchanged. Entries but none in force yet: the three fields are cleared, so a month
    whose evidence cannot be resolved never matches a stored binding (refused, never guessed)."""
    if not entries:
        return employee
    row = {k: v for k, v in employee.items() if k not in ('birth_date', 'prior_insurance_years', 'insurance_years_entered_on')}
    entry = entry_in_force(entries, month)
    row['birth_date'] = entry['birth_date'] if entry else None
    row['prior_insurance_years'] = entry['whole_years'] if entry else None
    # An unset entry date is left out, as in the source built before the counter.
    if entry and entry['entered_on'] is not None:
        row['insurance_years_entered_on'] = entry['entered_on']
    # An HR entry (not the legacy baseline) counts its typed years from day 1 of its month (never part of the binding).
    row['_hold_before_entry'] = bool(entry and entry.get('kind', 'entry') == 'entry' and entry['entered_on'] is not None)
    return row
