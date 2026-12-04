"""Employee identity aliases for attendance uploads (owner decision 29 Nov 2026 9:13:53, answer "1").

Employee code and fingerprint number are strong identifiers: if two employees share one, the upload is refused, because
punches could go to the wrong person. A full name is the weakest identifier: a name shared by two or more employees is
left out of the alias map, so punches identified only by that name stay unmatched (counted, never guessed) and the
clashing names are returned for an HR notice. Pure: no database access.
"""
from app.attendance_import import canonical_key, normalize


class StrongAliasClash(ValueError):
    """Two employees share a code or fingerprint number. employee_ids names them so the screen can say who."""

    def __init__(self, message='ambiguous_employees', employee_ids=()):
        super().__init__(message)
        self.employee_ids = tuple(employee_ids)


def build_aliases(employees):
    """employees: iterable of (id, code, fingerprint_id, full_name). Returns (aliases, clashing_names, ids_by_name)."""
    employees = list(employees)
    aliases, owners = {}, {}
    for employee_id, code, fingerprint_id, _name in employees:
        for value in (code, fingerprint_id):
            if not value:
                continue
            key = canonical_key(value)
            if owners.get(key) not in (None, employee_id):
                raise StrongAliasClash('ambiguous_employees', (owners[key], employee_id))
            owners[key] = employee_id
            aliases[str(value)] = employee_id
    by_name = {}
    for employee_id, _code, _fingerprint, name in employees:
        if name:
            by_name.setdefault(normalize(name), {'display': str(name), 'ids': set()})['ids'].add(employee_id)
    clashes = []
    for key, item in by_name.items():
        (only,) = item['ids'] if len(item['ids']) == 1 else (None,)
        if only is None or owners.get(key) not in (None, only):
            clashes.append(item['display'])      # shared by employees, or equal to another employee's code/number
            continue
        aliases[item['display']] = only
    return aliases, sorted(clashes)
