"""How a changed field is written into the audit log.

The audit log is immutable and the finance role can read it, so an identifier must not be stored there by value: the
row records the field name and that it changed, and nothing about the change is lost because the employee's own change
rows keep the values for the people who need them (security round, 11 Dec 2026).
"""

# The three identifiers the security round named. Kept as a pinned set by name: a fourth field joins by being added
# here, deliberately, not by matching a pattern.
SENSITIVE_AUDIT_FIELDS = ("national_id", "passport_number", "fingerprint_id")


def audit_field_value(field_name: str, value):
    """The value as the audit log may hold it: the value itself, or the word that says it changed."""
    if field_name in SENSITIVE_AUDIT_FIELDS:
        return "changed" if value is not None else "—"
    return value


def audit_change_text(changes, which: str) -> str:
    """`field=value; field=value` for the old or the new side of a change list of (name, old, new) tuples."""
    if which not in ("old", "new"):
        raise ValueError("audit_change_text takes old or new.")
    index = 1 if which == "old" else 2
    return "; ".join(f"{change[0]}={audit_field_value(change[0], change[index])}" for change in changes)


def audit_value(field_name: str, value):
    """The same rule for one value, for a row that records a single field rather than a change list."""
    return audit_field_value(field_name, value)
