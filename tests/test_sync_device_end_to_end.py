"""Device A pushes (client), main applies or conflicts, device B pulls and applies (client). Real routes, one process.
Device A keeps its chain going after a conflict. (The A5 base_moved race itself needs threads: tests/test_sync_adversarial.py.)"""
import copy

from sqlalchemy import func, select, update

from app.models import Employee, SyncChangeLog, SyncConflict
from app.sync_change_log import record_change
from app.sync_device_client import APPLIED, build_push_body, send_push
from app.sync_device_pull import pull_once
from app.sync_journal_hook import SUPPRESS_KEY
from tests.test_sync_device_client import real, st, wired  # noqa: F401
from tests.test_sync_stage4_push import env  # noqa: F401


def _emp(db, env):
    return db.scalar(select(Employee).where(Employee.sync_uid == env.emp_uid))


def test_a_conflict_does_not_stop_the_device_chain_and_another_device_pulls_what_main_kept(wired):
    env = wired
    hdr_b = {"X-Sync-Device": env.asst, "Authorization": "Bearer tok-" + env.asst}
    real("GET", "/sync/pull", params={"since": 0, "limit": 1}, headers=hdr_b)       # touch the route
    with env.factory() as db:
        top = db.scalar(select(func.max(SyncChangeLog.main_seq))) or 0
    real("GET", "/sync/pull", params={"since": top, "limit": 1000}, headers=hdr_b)  # numbers the fixture's own rows
    with env.factory() as db:
        base = db.scalar(select(func.max(SyncChangeLog.main_seq))) or 0
        nat = _emp(db, env).national_id
        _emp(db, env).full_name = "Main Name"                                        # main changes the name first
        db.commit()

    # Device A (admin) edits from a stale view: the name conflicts, the national_id does not.
    a = st(env.adm)
    with env.factory() as db:
        record_change(db, device_id=env.adm, entity="employees", uid=env.emp_uid, field="full_name", old="Ann", new="Dev Name")
        record_change(db, device_id=env.adm, entity="employees", uid=env.emp_uid, field="national_id", old=nat, new="29801010101011")
        every = build_push_body(db, a)
        db.rollback()
    first = {**every, "rows": every["rows"][:1]}
    second = {**copy.deepcopy(every), "device_last_synced_counter": 1, "rows": every["rows"][1:]}

    res1 = send_push(real, a, first)
    assert res1.kind == APPLIED and res1.conflicts == 1 and a.last_synced_counter == 1
    with env.factory() as db:
        assert _emp(db, env).full_name == "Main Name"                                # main kept its own value
        assert db.scalar(select(func.count()).select_from(SyncConflict).where(SyncConflict.device_id == env.adm)) == 1
    res2 = send_push(real, a, second)                                               # the chain continues
    assert res2.kind == APPLIED and res2.conflicts == 0 and a.last_synced_counter == 2, res2
    with env.factory() as db:
        assert _emp(db, env).national_id == "29801010101011"

    # Device B (assistant) pulls main's view: main's name and A's national_id. B's local row is put back first.
    with env.factory() as db:
        db.info[SUPPRESS_KEY] = True
        db.execute(update(Employee).where(Employee.sync_uid == env.emp_uid).values(full_name="Ann", national_id=nat))
        db.commit()
        db.info.pop(SUPPRESS_KEY)
    b = st(env.asst, last_main_seq=base)
    b.role = "assistant_manager"
    pulled = pull_once(real, env.factory, b)
    assert pulled.kind == APPLIED and pulled.rows_applied >= 2, pulled
    with env.factory() as db:
        e = _emp(db, env)
        assert (e.full_name, e.national_id) == ("Main Name", "29801010101011")               # never A's conflicted "Dev Name"
    assert pull_once(real, env.factory, b).rows_applied == 0                              # second pull: nothing new
