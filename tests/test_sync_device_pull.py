"""Device pull-apply P2: one page is one local transaction, values are not journaled back, main's answer is checked."""
import copy
import json
from datetime import date
from decimal import Decimal
import uuid

import pytest
from sqlalchemy import func, select, update

from app.models import AuditLog, Department, Employee, LeaveRecord, LeaveType, SyncChangeLog, SyncConflict
from app.sync_change_log import _encode
from app.sync_device_client import APPLIED, BLOCKED, NETWORK, REFUSED, UNAUTHORIZED, DeviceState
from app.sync_device_pull import apply_pull_page, pull_once
from app.sync_journal_hook import SUPPRESS_KEY
from tests.test_sync_device_client import real, st, wired  # noqa: F401
from tests.test_sync_stage4_push import env  # noqa: F401


class Crash(Exception):
    pass


def _emp(db, env):
    return db.scalar(select(Employee).where(Employee.sync_uid == env.emp_uid))


def _base(env):
    with env.factory() as db:
        return db.scalar(select(func.max(SyncChangeLog.main_seq))) or 0


def _main_edits(env, name="Zed", nationality="Kenyan"):
    """Main edits an employee through the ORM with the journal hook on, like a screen does. Returns the pull answer a
    paired assistant device gets, then puts the local row back, so the same database can play the device."""
    hdr = {"X-Sync-Device": env.asst, "Authorization": "Bearer tok-" + env.asst}
    real("GET", "/sync/pull", params={"since": _base(env), "limit": 1000}, headers=hdr)   # numbers the fixture's own journal rows
    base = _base(env)
    with env.factory() as db:
        emp = _emp(db, env)
        before = (emp.full_name, emp.nationality)
        emp.full_name, emp.nationality = name, nationality
        db.commit()
    status, body = real("GET", "/sync/pull", params={"since": base, "limit": 1000}, headers=hdr)
    assert status == 200 and len([r for r in body["rows"] if r["uid"] == env.emp_uid]) == 2, body
    _device_resets(env, before)
    state = st(env.asst, last_main_seq=base)
    state.role = "assistant_manager"
    return state, body, before


def _device_resets(env, before):
    with env.factory() as db:
        db.info[SUPPRESS_KEY] = True
        db.execute(update(Employee).where(Employee.sync_uid == env.emp_uid).values(full_name=before[0], nationality=before[1]))
        db.commit()
        db.info.pop(SUPPRESS_KEY)


def _local(env):
    with env.factory() as db:
        e = _emp(db, env)
        return e.full_name, e.nationality


def _log_count(env):
    with env.factory() as db:
        return db.scalar(select(func.count()).select_from(SyncChangeLog))


def test_a_real_pull_answer_is_applied_without_journaling_and_moves_the_checkpoint(wired):
    env = wired
    state, body, before = _main_edits(env)
    logged = _log_count(env)
    sessions = []

    def factory():
        sessions.append(env.factory())
        return sessions[-1]
    res = apply_pull_page(factory, state, body)
    assert all(SUPPRESS_KEY not in db.info for db in sessions)
    assert res.kind == APPLIED, (res, [(r["entity"], r["field"]) for r in body["rows"]])
    assert res.rows_applied == len(body["rows"])
    assert _local(env) == ("Zed", "Kenyan") and state.last_main_seq == body["last_main_seq"] > 0
    assert _log_count(env) == logged                       # nothing journaled back to main
    with env.factory() as db:                              # the hook is live again after the page
        _emp(db, env).full_name = "After"
        db.commit()
    assert _log_count(env) == logged + 1


@pytest.mark.parametrize("step,index", [("row", 0), ("row", 1), ("before_commit", 2)])
def test_a_crash_at_any_step_leaves_the_database_and_checkpoint_untouched(wired, step, index):
    env = wired
    state, body, before = _main_edits(env)
    seen = []

    def fault(s, i):
        seen.append((s, i))
        if (s, i) == (step, index):
            raise Crash()
    start = state.last_main_seq
    sessions = []

    def factory():
        sessions.append(env.factory())
        return sessions[-1]
    with pytest.raises(Crash):
        apply_pull_page(factory, state, body, fault=fault)
    assert all(SUPPRESS_KEY not in db.info for db in sessions)
    assert (step, index) in seen
    assert _local(env) == before and state.last_main_seq == start
    assert apply_pull_page(env.factory, state, body).kind == APPLIED   # retrying the same page gives the clean result
    assert _local(env) == ("Zed", "Kenyan")


def test_a_row_that_cannot_be_applied_refuses_the_whole_page(wired):
    env = wired
    state, body, before = _main_edits(env)
    bad = copy.deepcopy(body)
    ghost = "00000000-0000-4000-8000-000000000001"
    bad["rows"].append({"entity": "employees", "uid": ghost, "field": "full_name", "op": "set",
                        "value": _encode("employees", ghost, "full_name", "x"), "origin_counter": 9, "main_seq": 99})
    res = apply_pull_page(env.factory, state, bad)
    assert (res.kind, res.reason) == (REFUSED, "new_record_incomplete")   # one field is not enough to create a record
    assert _local(env) == before and state.last_main_seq < body["last_main_seq"]


@pytest.mark.parametrize("mutate,reason", [
    (lambda b: b["rows"][0].update(value=_encode("employees", "00000000-0000-4000-8000-000000000002", "full_name", "y")), "value_not_decodable"),
    (lambda b: b["rows"][0].update(op="delete"), "unsupported_row"),
    (lambda b: b["rows"][0].update(field="*"), "unsupported_row"),
    (lambda b: b["rows"][0].update(entity="nope"), "unsupported_row"),
    (lambda b: b["rows"][0].update(field="id"), "field_not_synced"),
    (lambda b: b["rows"][0].update(uid="not-a-uid"), "value_not_decodable"),
])
def test_a_row_the_device_cannot_use_is_skipped_audited_and_the_page_continues(wired, mutate, reason):
    """One unusable row no longer stops the page (Main, 9 Dec 2026, decision (ب)): it is skipped, named in the audit
    with its reason, and the counter moves past it, so the device is never wedged on the same rows for ever."""
    from app.models import AuditLog
    env = wired
    state, body, before = _main_edits(env)
    bad = copy.deepcopy(body)
    mutate(bad)
    res = apply_pull_page(env.factory, state, bad)
    assert res.kind == APPLIED, res
    assert state.last_main_seq == bad["last_main_seq"]
    # The other row of the page did land; the unusable one did not, so the device never holds a value it refused.
    assert _local(env) in (("Ann", "Kenyan"), ("Zed", "egyptian"))
    with env.factory() as db:
        audited = db.scalars(select(AuditLog).where(AuditLog.action == "sync_pull_row_skipped")).all()
    assert [a.reason for a in audited] == [reason]


def test_a_row_that_is_not_even_a_row_still_refuses_the_page(wired):
    """A broken answer is not one bad row: the shape itself is wrong, so the page is refused and nothing moves."""
    env = wired
    state, body, before = _main_edits(env)
    bad = copy.deepcopy(body)
    bad["rows"].insert(0, "text")
    res = apply_pull_page(env.factory, state, bad)
    assert (res.kind, res.reason) == (REFUSED, "row_not_acceptable"), res
    assert _local(env) == before


@pytest.mark.parametrize("change,kind,reason", [
    ({"main_epoch": "9-ff"}, BLOCKED, "epoch_mismatch"),
    ({"protocol_version": 2}, REFUSED, "answer_not_understood"),
    ({"last_main_seq": "x"}, REFUSED, "answer_not_understood"),
    ({"last_main_seq": -1}, REFUSED, "answer_not_understood"),
    ({"rows": "no"}, REFUSED, "answer_not_understood"),
])
def test_an_answer_that_is_not_for_this_device_changes_nothing(wired, change, kind, reason):
    env = wired
    state, body, before = _main_edits(env)
    state.last_main_seq = 0
    bad = {**copy.deepcopy(body), **change}
    res = apply_pull_page(env.factory, state, bad)
    assert (res.kind, res.reason) == (kind, reason)
    assert _local(env) == before and state.last_main_seq == 0
    assert apply_pull_page(env.factory, state, None).kind == REFUSED


def test_pull_once_pages_through_with_a_small_limit_and_a_second_pull_finds_nothing(wired):
    env = wired
    state, body, before = _main_edits(env)
    state.main_epoch = body["main_epoch"]
    res = pull_once(real, env.factory, state, limit=1)
    assert res.kind == APPLIED and res.pages >= 2 and res.rows_applied >= 2
    assert _local(env) == ("Zed", "Kenyan") and state.last_main_seq >= body["last_main_seq"]
    again = pull_once(real, env.factory, state, limit=1)
    assert again.kind == APPLIED and again.rows_applied == 0 and again.pages == 1


@pytest.mark.parametrize("status,answer,kind,reason", [
    (401, {"detail": "unauthorized"}, UNAUTHORIZED, "unauthorized"),
    (409, {"detail": "epoch_mismatch"}, BLOCKED, "epoch_mismatch"),
    (409, {"detail": "x" * 200}, BLOCKED, "blocked"),
    (500, {}, REFUSED, "not_acceptable"),
])
def test_pull_once_maps_main_answers(status, answer, kind, reason):
    state = DeviceState("d", "finance", "t", main_epoch="1-ab", last_main_seq=7)
    seen = {}

    def transport(method, path, json_body=None, params=None, headers=None):
        seen.update(params)
        return status, answer
    res = pull_once(transport, None, state)
    assert (res.kind, res.reason) == (kind, reason) and state.last_main_seq == 7
    assert seen == {"since": 7, "limit": 500, "device_epoch": "1-ab"}


def test_pull_once_network_error_and_endless_has_more_stop():
    state = DeviceState("d", "finance", "t")

    def down(*a, **k):
        raise ConnectionError("down")
    assert pull_once(down, None, state).kind == NETWORK
    forever = lambda *a, **k: (200, {"protocol_version": 1, "main_epoch": None, "rows": [], "last_main_seq": 0, "has_more": True})  # noqa: E731

    class DB:
        def __init__(self):
            self.info = {}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def commit(self): pass
        def rollback(self): pass
    res = pull_once(forever, DB, state, max_pages=3)
    assert (res.kind, res.reason, res.pages) == (REFUSED, "too_many_pages", 3)
    no_epoch_param = {}

    def spy(method, path, json_body=None, params=None, headers=None):
        no_epoch_param.update(params)
        return 401, {}
    pull_once(spy, None, state)
    assert "device_epoch" not in no_epoch_param


def _row(body, field):
    return next(r for r in body["rows"] if r["entity"] == "employees" and r["field"] == field)


def test_a_value_of_the_wrong_type_is_skipped_and_audited(wired):
    """One unusable value no longer refuses the page: it is skipped with its reason and the rest lands."""
    from app.models import AuditLog
    env = wired
    state, body, before = _main_edits(env)
    bad = copy.deepcopy(body)
    _row(bad, "full_name")["value"] = _encode("employees", env.emp_uid, "full_name", 5)
    res = apply_pull_page(env.factory, state, bad)
    assert res.kind == APPLIED
    assert _local(env) == ("Ann", "Kenyan")          # the wrong-typed name did not land; the other row did
    with env.factory() as db:
        audited = db.scalars(select(AuditLog).where(AuditLog.action == "sync_pull_row_skipped")).all()
    assert [a.reason for a in audited] == ["wrong_value_type"]


def test_a_department_change_arrives_as_a_uid_and_an_unknown_parent_is_skipped_and_audited(wired):
    """A row whose parent the device never received is skipped, audited and the page continues (Main, 9 Dec 2026,
    decision (ب)). It used to refuse the whole page, which wedged the device on the same rows for ever."""
    from app.models import AuditLog, Department
    env = wired
    hdr = {"X-Sync-Device": env.asst, "Authorization": "Bearer tok-" + env.asst}
    real("GET", "/sync/pull", params={"since": _base(env), "limit": 1000}, headers=hdr)
    base = _base(env)
    with env.factory() as db:
        other = Department(name="other-" + env.tag)
        db.add(other)
        db.flush()
        other_uid, other_id = other.sync_uid, other.id
        _emp(db, env).department_id = other_id
        db.commit()
    status, body = real("GET", "/sync/pull", params={"since": base, "limit": 1000}, headers=hdr)
    assert any(r["uid"] == env.emp_uid and r["field"] == "department_uid" and r["value"] for r in body["rows"])
    with env.factory() as db:
        db.info[SUPPRESS_KEY] = True
        db.execute(update(Employee).where(Employee.sync_uid == env.emp_uid).values(department_id=_dept_id(db, env.dept_uid)))
        db.commit()
        db.info.pop(SUPPRESS_KEY)
    state = st(env.asst, last_main_seq=base)
    state.role = "assistant_manager"
    ghost = copy.deepcopy(body)
    next(r for r in ghost["rows"] if r["field"] == "department_uid" and r["uid"] == env.emp_uid)["value"] = _encode(
        "employees", env.emp_uid, "department_uid", "00000000-0000-4000-8000-0000000000aa")
    res = apply_pull_page(env.factory, state, ghost)
    assert res.kind == APPLIED and state.last_main_seq == ghost["last_main_seq"]   # the page was not blocked
    with env.factory() as db:
        assert _emp(db, env).department_id == _dept_id(db, env.dept_uid)           # the unusable value was not written
        audited = db.scalars(select(AuditLog).where(AuditLog.action == "sync_pull_row_skipped")).all()
    assert len(audited) == 1
    assert audited[0].entity_type == "employees" and audited[0].entity_id == env.emp_uid
    assert audited[0].reason == "parent_not_found" and env.emp_uid in audited[0].entity_id
    res = apply_pull_page(env.factory, state, body)
    assert res.kind == APPLIED
    with env.factory() as db:
        assert _emp(db, env).department_id == other_id


def test_one_refused_row_does_not_stop_the_rows_around_it(wired):
    """The row in the middle is unusable; the rows before and after it still land, and the counter moves past all three."""
    from app.models import AuditLog
    env = wired
    state, body, before = _main_edits(env)
    broken = copy.deepcopy(body)
    rows = [r for r in broken["rows"] if r["uid"] == env.emp_uid]
    assert len(rows) == 2
    broken["rows"].insert(1, dict(rows[0], field="department_uid",
                                  value=_encode("employees", env.emp_uid, "department_uid",
                                                "00000000-0000-4000-8000-0000000000bb")))
    res = apply_pull_page(env.factory, state, broken)
    assert res.kind == APPLIED
    assert _local(env) == ("Zed", "Kenyan")          # the two good rows landed
    with env.factory() as db:
        audited = db.scalars(select(AuditLog).where(AuditLog.action == "sync_pull_row_skipped")).all()
    assert [a.reason for a in audited] == ["parent_not_found"]


def _dept_id(db, uid):
    from app.models import Department
    return db.scalar(select(Department.id).where(Department.sync_uid == uid))


def test_a_callers_unflushed_and_uncommitted_edits_are_untouched_by_a_page_applied_or_refused(wired):
    env = wired
    state, body, before = _main_edits(env)
    with env.factory() as mine:
        emp = _emp(mine, env)
        emp.position = "Unflushed edit"                       # dirty, not flushed, in the CALLER's session
        assert apply_pull_page(env.factory, state, body).kind == APPLIED
        assert emp in mine.dirty and emp.position == "Unflushed edit"      # the caller's edit is still pending, uncommitted
        with env.factory() as other:                          # what any other session reads: the page, not the edit
            assert (_emp(other, env).full_name, _emp(other, env).position) == ("Zed", "clerk")
    state2, body2, before2 = _main_edits(env, name="Yan", nationality="Peruvian")
    bad = copy.deepcopy(body2)
    bad["rows"].append({"entity": "employees", "uid": "00000000-0000-4000-8000-000000000003", "field": "full_name",
                        "value": _encode("employees", "00000000-0000-4000-8000-000000000003", "full_name", "x")})
    with env.factory() as mine:
        emp = _emp(mine, env)
        emp.position = "Kept in my session"
        assert apply_pull_page(env.factory, state2, bad).kind == REFUSED
        assert emp in mine.dirty and emp.position == "Kept in my session"  # a refused page does not roll the caller back


def test_the_previous_suppress_flag_is_restored_not_dropped():
    from sqlalchemy.orm import Session

    class Factory:
        def __call__(self):
            s = Session()
            s.info[SUPPRESS_KEY] = "caller-set"
            self.session = s
            return s
    state = DeviceState("d", "finance", "t")
    f = Factory()
    res = apply_pull_page(f, state, {"protocol_version": 1, "main_epoch": None, "rows": [], "last_main_seq": 1})
    assert res.kind == APPLIED and f.session.info[SUPPRESS_KEY] == "caller-set"


def test_a_row_the_database_refuses_is_isolated_recorded_and_the_page_still_applies(wired):
    """Decision 54, and the defect Main found on 9 Dec 2026: one rejected row must not stop the page.

    Before the per-row savepoint the whole page was refused and `last_main_seq` stayed put, so the same page came back
    forever and the device stopped syncing anything at all. Now the refused row is recorded as a pending conflict for the
    manager, the rest of the page applies, and the checkpoint moves past it.
    """
    from app.models import SyncConflict
    env = wired
    state, body, before = _main_edits(env)
    with env.factory() as db:
        other = Employee(code="DUP" + env.tag, full_name="Dup", department_id=_emp(db, env).department_id, position="p",
                         hire_date=_emp(db, env).hire_date, basic_salary=1, daily_hours=8)
        db.add(other)
        db.commit()
    bad = copy.deepcopy(body)
    bad["rows"].append({"entity": "employees", "uid": env.emp_uid, "field": "code",
                        "value": _encode("employees", env.emp_uid, "code", "DUP" + env.tag),
                        "origin_counter": 424242})
    res = apply_pull_page(env.factory, state, bad)
    assert (res.kind, res.reason) == (APPLIED, None)          # the page applies, the refused row does not stop it
    assert state.last_main_seq == body["last_main_seq"]        # the checkpoint moves past the refused row
    assert _local(env) != before                              # the other rows in the page did land
    with env.factory() as db:
        conflict = db.scalar(select(SyncConflict).where(SyncConflict.origin_counter == 424242))
        assert conflict is not None and conflict.status == "pending" and conflict.reason == "unique_collision"
        assert conflict.entity == "employees" and conflict.uid == env.emp_uid and conflict.field == "code"
    # A second pull at the new checkpoint has nothing left to do: the device is not wedged.
    answer = lambda *a, **k: (200, {"protocol_version": bad["protocol_version"], "main_epoch": bad["main_epoch"],  # noqa: E731
                                   "last_main_seq": bad["last_main_seq"], "rows": [], "has_more": False})
    out = pull_once(answer, env.factory, state)
    assert (out.kind, out.reason, out.rows_applied) == (APPLIED, None, 0)


# ---- P2 follow-up tests (reviewer 2): boundaries and normalisation ----

class _FakeDB:
    def __init__(self):
        self.info = {}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def commit(self): pass
    def rollback(self): pass


def _page(seq, more, epoch=None, rows=()):
    return (200, {"protocol_version": 1, "main_epoch": epoch, "rows": list(rows), "last_main_seq": seq, "has_more": more})


def _pages(n):
    """A main that has exactly n pages: page i answers last_main_seq i, has_more until the last."""
    def transport(method, path, json_body=None, params=None, headers=None):
        i = params["since"] + 1
        return _page(i, i < n)
    return transport


def test_p2_the_default_page_cap_is_100_so_100_pages_apply_and_101_are_refused():
    ok = DeviceState("d", "finance", "t")
    res = pull_once(_pages(100), _FakeDB, ok)
    assert (res.kind, res.reason, res.pages, ok.last_main_seq) == (APPLIED, None, 100, 100)
    over = DeviceState("d", "finance", "t")
    res = pull_once(_pages(101), _FakeDB, over)
    assert (res.kind, res.reason, res.pages, over.last_main_seq) == (REFUSED, "too_many_pages", 100, 100)   # 100 committed, kept


def test_p2_a_network_error_after_applied_pages_reports_what_was_applied_so_far():
    state = DeviceState("d", "finance", "t")
    calls = []

    def transport(method, path, json_body=None, params=None, headers=None):
        calls.append(params["since"])
        if len(calls) == 3:
            raise ConnectionError("down")
        return _page(len(calls), True)
    res = pull_once(transport, _FakeDB, state)
    assert (res.kind, res.reason, res.rows_applied, res.pages) == (NETWORK, "network_error", 0, 2)
    assert state.last_main_seq == 2


@pytest.mark.parametrize("later,kind,reason", [
    ((401, {}), UNAUTHORIZED, "unauthorized"),
    ((409, {"detail": "epoch_mismatch"}), BLOCKED, "epoch_mismatch"),
    ((500, {}), REFUSED, "not_acceptable"),
])
def test_p2_every_stop_after_an_applied_page_keeps_its_page_count_and_checkpoint(later, kind, reason):
    state = DeviceState("d", "finance", "t")
    n = []

    def transport(method, path, json_body=None, params=None, headers=None):
        n.append(1)
        return _page(1, True) if len(n) == 1 else later
    res = pull_once(transport, _FakeDB, state)
    assert (res.kind, res.reason, res.pages) == (kind, reason, 1) and state.last_main_seq == 1


@pytest.mark.parametrize("detail,reason", [("x" * 60, "x" * 60), ("x" * 61, "blocked"), ("", ""), (None, "blocked"),
                                           (5, "blocked"), (["epoch_mismatch"], "blocked")])
def test_p2_a_409_detail_is_kept_up_to_60_characters_otherwise_blocked(detail, reason):
    state = DeviceState("d", "finance", "t")
    res = pull_once(lambda *a, **k: (409, {"detail": detail}), None, state)
    assert (res.kind, res.reason) == (BLOCKED, reason)


@pytest.mark.parametrize("have,sent,kind", [(None, "", APPLIED), ("", None, APPLIED), (None, None, APPLIED), ("", "", APPLIED),
                                            (None, "1-ab", BLOCKED), ("1-ab", None, BLOCKED), ("1-ab", "", BLOCKED),
                                            ("1-ab", "1-ac", BLOCKED), ("1-ab", "1-ab", APPLIED)])
def test_p2_an_empty_epoch_and_no_epoch_are_the_same_and_any_other_difference_blocks(have, sent, kind):
    state = DeviceState("d", "finance", "t", main_epoch=have)
    res = apply_pull_page(_FakeDB, state, _page(3, False, epoch=sent)[1])
    assert res.kind == kind
    assert state.last_main_seq == (3 if kind == APPLIED else 0)


# ---- Mo, 30 Nov 2026 (Q-A option 1): a record the device does not have is created from main's rows ---------------------

def _new_emp_rows(env, uid, *, code="MY-9001", start=1000, skip=()):
    fields = [("code", code), ("full_name", "New Person"), ("department_uid", env.dept_uid),
              ("hire_date", __import__("datetime").date(2026, 5, 1)), ("nationality", "egyptian"), ("status", "active")]
    rows = []
    for n, (field, value) in enumerate(f for f in fields if f[0] not in skip):
        rows.append({"entity": "employees", "uid": uid, "field": field, "op": "set",
                     "value": _encode("employees", uid, field, value), "origin_counter": n + 1, "main_seq": start + n})
    return rows


def _new_page(env, rows, *, has_more=False, last=None):
    state = st(env.asst, last_main_seq=_base(env))
    state.role = "assistant_manager"
    body = {"protocol_version": 1, "main_epoch": state.main_epoch, "rows": rows,
            "last_main_seq": last if last is not None else rows[-1]["main_seq"], "has_more": has_more}
    return state, body


def _new(env, uid):
    with env.factory() as db:
        return db.scalar(select(Employee).where(Employee.sync_uid == uid))


def test_a_new_employee_is_created_from_main_rows_with_placeholders_for_hidden_columns(wired):
    import uuid
    env = wired
    uid = str(uuid.uuid4())
    state, body = _new_page(env, _new_emp_rows(env, uid))
    body["protocol_version"] = __import__("app.sync_device_client", fromlist=["PROTOCOL_VERSION"]).PROTOCOL_VERSION
    logged = _log_count(env)
    res = apply_pull_page(env.factory, state, body)
    assert res.kind == APPLIED, res
    emp = _new(env, uid)
    assert (emp.code, emp.full_name, emp.position, emp.basic_salary, emp.daily_hours) == ("MY-9001", "New Person", "-", 0, 8)
    assert state.last_main_seq == body["last_main_seq"] and _log_count(env) == logged   # not journaled back


def test_a_new_employee_split_over_pages_waits_for_the_next_page(wired):
    import uuid
    env = wired
    uid = str(uuid.uuid4())
    rows = _new_emp_rows(env, uid)
    state, body = _new_page(env, rows[:3], has_more=True)       # code, name, department: hire date is on the next page
    body["protocol_version"] = __import__("app.sync_device_client", fromlist=["PROTOCOL_VERSION"]).PROTOCOL_VERSION
    res = apply_pull_page(env.factory, state, body)
    # nothing half-built is stored; the checkpoint stops just before this record's first row so the next fetch repeats it
    assert res.kind == APPLIED and _new(env, uid) is None and state.last_main_seq == rows[0]["main_seq"] - 1
    body2 = dict(body, rows=rows, has_more=False, last_main_seq=rows[-1]["main_seq"])
    assert apply_pull_page(env.factory, state, body2).kind == APPLIED and _new(env, uid) is not None
    assert state.last_main_seq == rows[-1]["main_seq"]


def test_a_record_larger_than_the_page_refuses_instead_of_looping(wired):
    import uuid
    env = wired
    uid = str(uuid.uuid4())
    rows = _new_emp_rows(env, uid, start=_base(env) + 1)
    state, body = _new_page(env, rows[:3], has_more=True)
    body["protocol_version"] = __import__("app.sync_device_client", fromlist=["PROTOCOL_VERSION"]).PROTOCOL_VERSION
    res = apply_pull_page(env.factory, state, body)
    assert (res.kind, res.reason) == (REFUSED, "record_split_across_pages") and _new(env, uid) is None


def test_a_split_record_after_other_work_moves_the_checkpoint_to_just_before_it(wired):
    import uuid
    env = wired
    state, body, before = _main_edits(env)
    uid = str(uuid.uuid4())
    partial = _new_emp_rows(env, uid, start=body["last_main_seq"] + 1)[:2]
    body["rows"] = body["rows"] + partial
    body["has_more"], body["last_main_seq"] = True, partial[-1]["main_seq"]
    res = apply_pull_page(env.factory, state, body)
    assert res.kind == APPLIED and _local(env) == ("Zed", "Kenyan") and _new(env, uid) is None
    assert state.last_main_seq == partial[0]["main_seq"] - 1


def test_a_new_record_that_never_gets_its_required_fields_refuses_the_page(wired):
    import uuid
    env = wired
    uid = str(uuid.uuid4())
    state, body = _new_page(env, _new_emp_rows(env, uid, skip=("hire_date",)))
    body["protocol_version"] = __import__("app.sync_device_client", fromlist=["PROTOCOL_VERSION"]).PROTOCOL_VERSION
    res = apply_pull_page(env.factory, state, body)
    assert (res.kind, res.reason) == (REFUSED, "new_record_incomplete") and _new(env, uid) is None


def _rows(entity, uid, pairs, start=1):
    out = []
    for i, (field, value) in enumerate(pairs):
        encoded = _encode(entity, uid, field, value)
        out.append({"entity": entity, "uid": uid, "field": field, "op": "set",
                    "value": encoded, "main_seq": start + i, "origin_counter": start + i,
                    "origin_device_id": "main-hook", "restore_epoch": None})
    return out


def _pull_page(rows):
    return {"protocol_version": 1, "main_epoch": None, "rows": rows, "last_main_seq": len(rows), "has_more": False}


def test_main_s_default_leave_types_adopt_the_row_this_device_made_for_itself(env):
    """A device that opened before it was paired has the six default leave types under its own uids.

    Main's copy of the same type carries the same `code`. Matching on the code and adopting main's uid keeps one row,
    keeps every local reference to it valid, and lets a leave record that names main's leave-type uid arrive at all
    (Main, 9 Dec 2026). This used to be six pending conflicts and every leave record refused `parent_not_found`.
    """
    main_uid = str(uuid.uuid4())
    local_uid = env.lt_uid
    fields = [("code", "lt-" + env.tag), ("name_ar", "ا"), ("name_en", "x"), ("is_paid", True),
              ("tracks_balance", True), ("active", True), ("name_zh", None)]
    record_uid = str(uuid.uuid4())
    rows = _rows("leave_types", main_uid, fields)
    rows += _rows("leave_records", record_uid,
                  [("employee_uid", env.emp_uid), ("leave_type_uid", main_uid),
                   ("start_date", date(2026, 3, 1)), ("end_date", date(2026, 3, 3)),
                   ("calendar_days", 3), ("charged_days", Decimal("3")), ("reason", "Synthetic pull"),
                   ("status", "confirmed"), ("created_by", "pull-test")], start=len(rows) + 1)
    state = st(env.asst, last_main_seq=0)
    result = apply_pull_page(env.factory, state, _pull_page(rows))
    assert result.kind == APPLIED, result
    with env.factory() as db:
        types = db.scalars(select(LeaveType).where(LeaveType.code == "lt-" + env.tag)).all()
        assert len(types) == 1, "main's copy is the row this device already had, not a second one"
        assert types[0].sync_uid == main_uid, "the row carries main's uid"
        assert local_uid != main_uid
        record = db.scalar(select(LeaveRecord).where(LeaveRecord.sync_uid == record_uid))
        assert record is not None, "the leave record that names main's leave-type uid must be built"
        assert record.leave_type_id == types[0].id
        assert db.scalar(select(func.count()).select_from(SyncConflict).where(SyncConflict.uid == main_uid)) == 0


def test_a_record_the_local_database_refuses_is_named_once_and_does_not_wedge_the_page(env):
    """An employee whose code this device already uses cannot be inserted. The remaining field rows for it used to open
    a fresh half-built record that could never complete, so the last page always ended `new_record_incomplete` and the
    device applied nothing, ever (Main, 9 Dec 2026, A/B on 155e5094 vs 6a409ce2)."""
    main_uid = str(uuid.uuid4())
    rows = _rows("employees", main_uid,
                 [("code", "E" + env.tag), ("full_name", "Second Ann"), ("department_uid", env.dept_uid),
                  ("hire_date", date(2026, 1, 1)), ("position", "clerk"), ("nationality", "Egyptian"),
                  ("status", "active")])
    state = st(env.asst, last_main_seq=0)
    result = apply_pull_page(env.factory, state, _pull_page(rows))
    assert result.kind == APPLIED, result
    assert result.rows_applied == len(rows)
    assert state.last_main_seq == len(rows), "the counter must move past the refused record"
    with env.factory() as db:
        conflicts = db.scalars(select(SyncConflict).where(SyncConflict.uid == main_uid)).all()
        assert len(conflicts) == 1, "one conflict for the record, not one per field row"
        assert conflicts[0].reason == "unique_collision"
        assert db.scalar(select(func.count()).select_from(Employee).where(Employee.sync_uid == main_uid)) == 0


def test_a_duplicate_leave_type_is_adopted_and_keeps_the_local_leave_record_on_it(env):
    """Same rule on the other reference table: a leave record typed before pairing stays on its type after main's record
    takes the row's place (Main, 9 Dec 2026)."""
    with env.factory() as db:
        local = db.scalar(select(LeaveType).where(LeaveType.code == "lt-" + env.tag))
        local_id = local.id
        emp = _emp(db, env)
        db.add(LeaveRecord(employee_id=emp.id, leave_type_id=local.id, start_date=date(2026, 2, 1),
                           end_date=date(2026, 2, 2), calendar_days=2, charged_days=Decimal("2"),
                           reason="Typed before pairing", status="confirmed", created_by="hotel"))
        db.commit()
    main_uid = str(uuid.uuid4())
    rows = _rows("leave_types", main_uid,
                 [("code", "lt-" + env.tag), ("name_ar", "ا"), ("name_en", "x"), ("is_paid", True),
                  ("tracks_balance", True), ("active", True), ("name_zh", None)])
    state = st(env.asst, last_main_seq=0)
    result = apply_pull_page(env.factory, state, _pull_page(rows))
    assert result.kind == APPLIED, result
    assert state.last_main_seq == len(rows)
    with env.factory() as db:
        types = db.scalars(select(LeaveType).where(LeaveType.code == "lt-" + env.tag)).all()
        assert len(types) == 1 and types[0].sync_uid == main_uid
        assert db.scalar(select(func.count()).select_from(LeaveType).where(LeaveType.id == local_id)) == 0
        record = db.scalar(select(LeaveRecord).where(LeaveRecord.reason == "Typed before pairing"))
        assert record is not None and record.leave_type_id == types[0].id, "the leave record stays on its type"
        assert db.scalar(select(func.count()).select_from(SyncConflict).where(SyncConflict.uid == main_uid)) == 0


def test_two_rows_claiming_main_s_uid_are_a_conflict_not_an_adoption(env):
    """The edge case: a local row already carries main's uid and another local row holds the name main sends.

    Adopting would duplicate a record the hotel made, so nothing is touched: the page still applies and the record is
    named once, with both sides, for a person to decide. Before this, the update hit the unique name constraint as a bare
    database error, the record was counted in the audit with names only, and the row ended up half main's and half the
    device's (Main, 9 Dec 2026: anything that cannot be fixed automatically must be named and shown).
    """
    with env.factory() as db:
        dep = db.scalar(select(Department).where(Department.sync_uid == env.dept_uid))
        dep_name, dep_uid = dep.name, dep.sync_uid
        # a second local row, already carrying main's uid, with a different name
        twin = Department(name="twin-" + env.tag, name_en="Twin", sync_uid=str(uuid.uuid4()))
        db.add(twin)
        db.commit()
        main_uid, twin_name = twin.sync_uid, twin.name
    rows = _rows("departments", main_uid,
                 [("name", dep_name), ("name_en", "Front"), ("name_zh", None), ("active", True)])
    state = st(env.asst, last_main_seq=0)
    result = apply_pull_page(env.factory, state, _pull_page(rows))
    assert result.kind == APPLIED, result
    assert state.last_main_seq == len(rows)
    with env.factory() as db:
        deps = db.scalars(select(Department).where(Department.name == dep_name)).all()
        assert len(deps) == 1 and deps[0].sync_uid == dep_uid, "the hotel's own row was not touched"
        twin_now = db.scalar(select(Department).where(Department.sync_uid == main_uid))
        assert twin_now.name == twin_name and twin_now.name_en == "Twin", "main's other fields did not land either"
        conflicts = db.scalars(select(SyncConflict).where(SyncConflict.uid == main_uid)).all()
        assert len(conflicts) == 1, "one conflict for the record"
        conflict = conflicts[0]
        assert conflict.reason == "unique_collision" and conflict.field == "name"
        assert conflict.device_old_value == dep_name and conflict.device_new_value == dep_uid
        assert conflict.main_value == dep_name, "both sides are named, so a person can decide"
    # the same page again must not add a second conflict for the same record
    second = apply_pull_page(env.factory, st(env.asst, last_main_seq=0), _pull_page(rows))
    assert second.kind == APPLIED, second
    with env.factory() as db:
        assert db.scalar(select(func.count()).select_from(SyncConflict).where(SyncConflict.uid == main_uid)) == 1


def test_a_failure_after_one_table_moved_rolls_back_and_is_named(env, monkeypatch):
    """Inject the failure at the worst moment: one reference table has already been moved onto main's row.

    Main, 9 Dec 2026: prove the rollback by running it, not by reading it. The page must still apply, the counter must
    move, the device's row must be exactly as it was (same id, name and uid), main's row must not exist, the leave record
    must still point at the device's row, every counter must be as before the pull, and the record must be named.
    """
    from sqlalchemy.orm import Session as OrmSession
    with env.factory() as db:
        local = db.scalar(select(LeaveType).where(LeaveType.code == "lt-" + env.tag))
        local_id, local_uid, local_name = local.id, local.sync_uid, local.name_ar
        emp = _emp(db, env)
        db.add(LeaveRecord(employee_id=emp.id, leave_type_id=local.id, start_date=date(2026, 2, 1),
                           end_date=date(2026, 2, 2), calendar_days=2, charged_days=Decimal("2"),
                           reason="Typed before pairing", status="confirmed", created_by="hotel"))
        db.commit()
        record_id = db.scalar(select(LeaveRecord.id).where(LeaveRecord.reason == "Typed before pairing"))
        before = dict(types=db.scalar(select(func.count()).select_from(LeaveType)),
                      records=db.scalar(select(func.count()).select_from(LeaveRecord)),
                      conflicts=db.scalar(select(func.count()).select_from(SyncConflict)),
                      audit=db.scalar(select(func.count()).select_from(AuditLog)))
    main_uid = str(uuid.uuid4())
    rows = _rows("leave_types", main_uid,
                 [("code", "lt-" + env.tag), ("name_ar", "ا"), ("name_en", "x"), ("is_paid", True),
                  ("tracks_balance", True), ("active", True), ("name_zh", None)])
    moves = {"n": 0}
    original_execute = OrmSession.execute
    def one_then_fail(self, statement, *args, **kwargs):
        if getattr(statement, "is_update", False):
            moves["n"] += 1
            moved = original_execute(self, statement, *args, **kwargs)   # the first table really moves
            if moves["n"] == 1:
                raise RuntimeError("synthetic failure after exactly one table moved")
            return moved
        return original_execute(self, statement, *args, **kwargs)
    monkeypatch.setattr(OrmSession, "execute", one_then_fail)
    state = st(env.asst, last_main_seq=0)
    result = apply_pull_page(env.factory, state, _pull_page(rows))
    assert moves["n"] == 1, "the injection has to fire: one table moved, then the failure"
    assert result.kind == APPLIED, result
    assert state.last_main_seq == len(rows), "the counter moved past the record instead of wedging the page"
    with env.factory() as db:
        assert db.scalar(select(func.count()).select_from(LeaveType)) == before["types"]
        kept = db.get(LeaveType, local_id)
        assert kept is not None and kept.sync_uid == local_uid and kept.name_ar == local_name, \
            "the device's row is exactly as it was"
        assert db.scalar(select(func.count()).select_from(LeaveType).where(LeaveType.sync_uid == main_uid)) == 0, \
            "main's row is not half-there"
        assert db.get(LeaveRecord, record_id).leave_type_id == local_id, "the record still points at the device's row"
        assert db.scalar(select(func.count()).select_from(LeaveRecord)) == before["records"]
        assert db.scalar(select(func.count()).select_from(SyncConflict)) == before["conflicts"] + 1
        conflict = db.scalar(select(SyncConflict).where(SyncConflict.uid == main_uid))
        assert conflict.reason == "unique_collision" and conflict.status == "pending"
        # Both values, not names only: a manager who cannot see them cannot decide (Main, 9 Dec 2026).
        assert conflict.field == "code"
        assert conflict.device_old_value == ("lt-" + env.tag) and conflict.device_new_value == local_uid
        assert conflict.main_value == ("lt-" + env.tag)
        audit = db.scalar(select(AuditLog).where(AuditLog.entity_id == main_uid,
                                                AuditLog.action == "sync_pull_row_skipped"))
        assert audit is not None and audit.reason == "reference_adoption_incomplete", "the record is named with why"


def test_a_reference_rename_from_main_is_written_and_recorded(env):
    """A local row already carries main's uid under a different name, and no other row holds the new one.

    Main is the reference for reference data, so the value is written - but it must not happen silently: the old and new
    values are kept, and the status screen counts the change (Main, 9 Dec 2026).
    """
    from app.sync_status_routes import _overwrites
    with env.factory() as db:
        twin = Department(name="Other-" + env.tag, name_en="Other", sync_uid=str(uuid.uuid4()))
        db.add(twin)
        db.commit()
        main_uid, old_name = twin.sync_uid, twin.name
    new_name = "Front-" + env.tag
    rows = _rows("departments", main_uid,
                 [("name", new_name), ("name_en", "Front"), ("name_zh", None), ("active", True)])
    state = st(env.asst, last_main_seq=0)
    result = apply_pull_page(env.factory, state, _pull_page(rows))
    assert result.kind == APPLIED, result
    with env.factory() as db:
        row = db.scalar(select(Department).where(Department.sync_uid == main_uid))
        assert row.name == new_name, "main is the reference: the value is written"
        audits = db.scalars(select(AuditLog).where(AuditLog.action == "sync_pull_main_value_overwrote_device",
                                                   AuditLog.entity_id == main_uid)).all()
        assert len(audits) == 1
        data = json.loads(audits[0].new_value)
        assert (data["field"], data["device_old_value"], data["main_value"]) == ("name", old_name, new_name)
        assert db.scalar(select(func.count()).select_from(SyncConflict).where(SyncConflict.uid == main_uid)) == 0, \
            "main decides reference data, so this is not a question waiting for the manager"
        assert len(_overwrites(db)) == 1, "the screen counts it"


def test_a_duplicate_department_nothing_points_at_is_replaced_by_main_s(env):
    """The eight standard departments are the same eight on both sides. With no local row pointing at it, main's record
    takes its place, so the device ends with one department per name carrying main's uid."""
    with env.factory() as db:
        db.add(Department(name="dup-" + env.tag, name_en="Dup"))
        db.commit()
    main_uid = str(uuid.uuid4())
    rows = _rows("departments", main_uid,
                 [("name", "dup-" + env.tag), ("name_en", "Dup"), ("name_zh", None), ("active", True)])
    state = st(env.asst, last_main_seq=0)
    result = apply_pull_page(env.factory, state, _pull_page(rows))
    assert result.kind == APPLIED, result
    with env.factory() as db:
        deps = db.scalars(select(Department).where(Department.name == "dup-" + env.tag)).all()
        assert len(deps) == 1 and deps[0].sync_uid == main_uid
        assert db.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.entity_id == main_uid)) == 0


def test_a_record_refused_on_its_first_field_row_does_not_wedge_the_page(env):
    """A department needs only its name, so the first field row completes it and the insert can be refused right there.

    That refusal used to be missed (the page only remembered a record it had already started collecting), so the later
    rows reopened a half-built record and the last page always ended `new_record_incomplete`. The page now commits, the
    counter moves and the record is named once (Main, 9 Dec 2026: one local record must not stop the pull for good).
    """
    main_uid = str(uuid.uuid4())
    rows = _rows("departments", main_uid,
                 [("name", "x" * 300), ("name_en", "Too long"), ("name_zh", None), ("active", True)])
    good_uid = str(uuid.uuid4())
    rows += _rows("departments", good_uid,
                  [("name", "ok-" + env.tag), ("name_en", "Fine"), ("name_zh", None), ("active", True)],
                  start=len(rows) + 1)
    state = st(env.asst, last_main_seq=0)
    result = apply_pull_page(env.factory, state, _pull_page(rows))
    assert result.kind == APPLIED, result
    assert state.last_main_seq == len(rows), "the counter must move past the refused record"
    with env.factory() as db:
        assert db.scalar(select(func.count()).select_from(Department).where(Department.sync_uid == main_uid)) == 0
        named = db.scalars(select(AuditLog).where(AuditLog.entity_id == main_uid)).all()
        assert len(named) == 1, "named once, not once per field row"
        assert db.scalar(select(func.count()).select_from(SyncConflict).where(SyncConflict.uid == main_uid)) == 0
        later = db.scalars(select(Department).where(Department.sync_uid == good_uid)).all()
        assert len(later) == 1 and later[0].name == "ok-" + env.tag, "the records after it still arrive"
