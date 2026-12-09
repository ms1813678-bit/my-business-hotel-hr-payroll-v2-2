"""Role-filtered export of change-log rows for one device. Pure: no database or network of its own.

The caller passes the UNFILTERED rows from sync_change_log (export_changes) and the device role taken
from the credential bound at pairing. Anything a role may not read is dropped before it leaves the
main device. Fail-closed: unknown entity, role or field yields nothing.

Row shape (dict or attribute object): entity, uid, field, value, main_seq, origin_device_id,
origin_counter, restore_epoch.
"""
from __future__ import annotations

from app.sync_visibility import ROLES, derive_branch_name, visible_columns

# `op` travels with every row: the device needs to know whether a row sets a field, creates a record, or deletes one.
# Without it the device read a default `set` for every row and a delete marker could never be applied (Main, 9 Dec 2026).
_OUT_KEYS = ("entity", "uid", "field", "value", "op", "main_seq", "origin_device_id", "origin_counter", "restore_epoch")
BRANCH_REF = "branch_id"
BRANCH_NAME = "branch_name"


def _get(row, key):
    return row.get(key) if isinstance(row, dict) else getattr(row, key, None)


def _column_for(field):
    """Visibility column a logged field maps to. A parent reference may be logged as <x>_uid."""
    if isinstance(field, str) and field.endswith("_uid"):
        return field[:-4] + "_id"
    return field


def can_read(role, entity, field):
    """READ visibility only: True when this role may SEE (receive or name) this field.

    This function has never granted a write right and must never be used to authorize one. It was named
    ``can_write``; the rename changes no result and exists so a caller cannot mistake a visibility check for an
    edit policy. Edit rights per role are undecided (SYNC_DESIGN section 8) and belong, once decided, in the
    executor's explicit ``may_edit`` policy. Derived columns (branch_name, id, sync_uid) are never readable as
    source fields.
    """
    if role not in ROLES or not isinstance(entity, str) or not isinstance(field, str):
        return False
    if field == BRANCH_NAME or field in ("id", "sync_uid"):
        return False
    return _column_for(field) in visible_columns(entity, role)


def validate(role, entity, field):
    """READ visibility only: True = this role may see this field, False = a hidden field.

    Do NOT use this to authorize a write. Edit rights per role are a separate rule nobody has decided;
    app/sync_apply.py takes an explicit may_edit policy for that and refuses to plan without one.
    """
    return can_read(role, entity, field)


# The old public name ``can_write`` is removed, not aliased: an alias would keep the misleading name importable.


MARKER = "*"


def marker_entities(role):
    """The entities this role may receive a create/delete marker for: the ones it may see at all.

    A marker carries no column, so column visibility cannot decide it. The decision Mo recorded (23 Nov 2026) is that
    what a role may not see never reaches its device, so a marker travels only for an entity whose columns the role can
    read. Read here rather than in the caller so the rule lives in one place.
    """
    if role not in ROLES:
        return frozenset()
    return frozenset(entity for entity in ("employees", "departments", "leave_types", "leave_records")
                     if visible_columns(entity, role))


def filter_rows(rows, role, branch_name_for=None, markers=None):
    """Return plain dicts of the rows this role may receive, in input order.

    branch_name_for(uid) -> Branch row/name or None. When given, a role that may read branch_name gets a
    derived employees/branch_name row wherever the log shows a branch_id change; the id never leaves.

    markers: the entities whose create/delete markers this role may receive (see `marker_entities`). Omitted, markers
    are dropped as before - the output of every existing call is unchanged, which is what
    tests/test_sync_can_write_rename.py::test_filter_rows_output_is_unchanged_for_all_roles pins.
    """
    if role not in ROLES:
        return []
    out = []
    for row in rows:
        entity, field = _get(row, "entity"), _get(row, "field")
        if field == MARKER:
            if markers is not None and entity in markers:
                out.append({k: _get(row, k) for k in _OUT_KEYS})
            continue
        if entity == "employees" and field == BRANCH_REF:
            if branch_name_for is not None and BRANCH_NAME in visible_columns(entity, role):
                branch = branch_name_for(_get(row, "uid"))
                name = branch if isinstance(branch, str) else derive_branch_name(branch)
                item = {k: _get(row, k) for k in _OUT_KEYS}
                item["field"], item["value"] = BRANCH_NAME, name
                out.append(item)
            continue
        if not can_read(role, entity, field):
            continue
        out.append({k: _get(row, k) for k in _OUT_KEYS})
    return out


def export_for_device(db, role, since_main_seq, fetch, branch_name_for=None):
    """fetch is sync_change_log's export_changes(db, since_main_seq); kept injectable so this stays pure."""
    return filter_rows(fetch(db, since_main_seq), role, branch_name_for)
