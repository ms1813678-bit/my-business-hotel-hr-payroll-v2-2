"""Instinct side of the product-core engine: the real sync core, harness glue marked.

Every decision the product owns is made by product code, executed against the
instance's real PostgreSQL database in the instance's own process:

- app/sync_change_log.py     record, verify, import_consumed, stamp_main_seq, export
- app/sync_apply.py          plan_session: duplicates, chain, hidden field (rule 6),
                             base-compare merge, conflicts
- app/sync_apply_ops.py      plan_to_ops, returned_record
- app/sync_executor.py       apply_session: device lock, restore guard (rule 9),
                             returned-session block, op application, import, stamping
- app/sync_rules.py          restore_guard, resolve_conflict, resolve_duplicate_code
- app/sync_conflict_decisions.py  administrator accept/reject (rules 3 and 4)
- app/sync_device_export.py  role-filtered export (rule 5)
- app/sync_uid.py + app/sync_visibility.py   identity mapping, column policy

What remains harness GLUE (the product has not built it; marked at each site):

- the wire envelope itself (contract.py is the harness contract),
- apply_op: the business-row write for one Op (the executor takes it injected;
  the product's real applier is part of a later item),
- code correction wiring around app/sync_rules.resolve_duplicate_code (rule 7):
  the executor has no hook for it, so the glue corrects during apply_op and then
  records a main-origin change with the corrected code,
- pull shaping: markers are dropped by sync_device_export.filter_rows by design
  ("deletes do not reach devices until part 1b handles markers"), so the glue
  regroups creates from the live row and passes delete markers through,
- conflict mirroring into the harness observation tables, the notified
  bookkeeping, and stamping main_seq on an ACCEPTED conflict's imported row
  (SYNC_DESIGN section 8 open item, marked there as belonging to the decision
  wiring),
- the edit policy may_edit: edit rights per role are UNDECIDED (SYNC_DESIGN
  section 8). The glue policy is "a role may edit exactly the fields it may
  read; create/delete markers for any replicated entity". The hidden-field
  check in plan_session (rule 6) fires before this policy is consulted,
- the epoch-to-integer mapping for restore_guard (the product epoch is the
  restore_lock string; restore_guard compares integers),
- salary ops are APPLIED by this glue. The executor docstring asks the caller
  to refuse them until the effective_date/reason gap (plan v3, D6) is closed.
  SYNC_DESIGN section 5 nevertheless expects a finance salary edit to merge;
  refusing here would hardcode one side of an open question. Reported.

Restore/rebaseline limitation (design open item, "pre-restore edits"):
after a rebaseline the device's queue is voided, so its next session carries no
rows and converges. A device edit made AFTER the rebaseline continues the
device's counter chain beyond the main device's restored log head, and neither
engine can continue that chain yet (reference: refused_chain; here: the same,
from plan_session). This is the section 8 open item made concrete, not a
harness bug.
"""

from __future__ import annotations

import datetime as dt
import json
from typing import Any

from sqlalchemy import select, text, tuple_
from sqlalchemy.engine import Connection

from app import sync_change_log, sync_device_export, sync_visibility
from app.models import SyncChangeLog, SyncConflict, SyncDeviceState, SyncReturnedSession
from app.sync_apply import plan_session
from app.sync_apply_ops import plan_to_ops
from app.sync_change_log import (
    ChainBroken,
    SyncLogError,
    canonical_time,
    export_changes,
    record_change,
    row_hash,
    stamp_main_seq,
    value_of,
    GENESIS_HASH,
)
from app.sync_conflict_decisions import apply_decision
from app.sync_device_export import filter_rows
from app.sync_executor import APPLIED, BLOCKED, REFUSED, RETURNED_SESSION
from app.sync_executor import apply_session as executor_apply_session
from app.sync_rules import resolve_duplicate_code
from app.sync_uid import ENTITIES as SYNC_ENTITIES
from app.sync_uid import PARENT_REFS, canonical_uid

from . import contract, reference_engine, store
from .reference_engine import EngineError, read_epoch, utcnow

# plan conflict reason -> harness kind (the observation tables keep the old names)
KIND_MAP = {"same_field_changed": "same_field", "delete_against_edit": "delete_vs_edit",
            "edit_on_deleted": "edit_vs_delete", "create_on_deleted": "create_on_deleted"}


def _json(value: Any) -> str | None:
    return None if value is None else json.dumps(value, sort_keys=True, separators=(",", ":"))


def _unjson(value: str | None) -> Any:
    return None if value is None else json.loads(value)


def _session(connection: Connection):
    return store._orm_session(connection)


# ---------------------------------------------------------------- pairing (glue)


def pair_device(connection: Connection, device_id: str, role: str, *, epoch: str | None) -> None:
    """Register a device: the real SyncDeviceState row plus the observation mirror."""
    if role not in sync_visibility.ROLES:
        raise EngineError(f"unknown role {role!r}")
    with _session(connection) as db:
        state = db.get(SyncDeviceState, device_id)
        if state is None:
            db.add(SyncDeviceState(device_id=device_id, role=role, status="active",
                                   paired_at=utcnow()))
        else:
            state.role = role
        db.commit()  # create_savepoint session: RELEASE keeps the outer transaction atomic
    reference_engine.pair_device(connection, device_id, role, epoch=epoch)


# ---------------------------------------------------------------- epochs (glue)


def _epoch_int(connection: Connection, epoch: str | None) -> int:
    """Monotone integers for restore_guard, mapped from restore_lock epoch strings."""
    if epoch in (None, ""):
        return 0
    registry = json.loads(store.meta_get(connection, "epoch_registry") or "{}")
    if epoch not in registry:
        registry[epoch] = len(registry) + 1
        store.meta_set(connection, "epoch_registry", json.dumps(registry, sort_keys=True))
    return registry[epoch]


# ---------------------------------------------------------------- main local edits


def main_local_change(connection: Connection, *, op: str, entity: str, uid: str,
                      field: str = "", value: Any = None, actor: str = "main") -> dict:
    """An administrator edit on the main device: business write + real change log.

    The mirror row's counter is the main_seq the change was stamped with, so the
    observation log orders main edits and device sessions in one unit.
    """
    if entity not in SYNC_ENTITIES:
        raise EngineError(f"entity outside sync scope: {entity!r}")
    canonical_uid(uid)
    epoch = read_epoch(connection)
    row = store.row_for_uid(connection, entity, uid)
    result: dict = {"op": op, "uid": uid}
    with _session(connection) as db:
        if op == "create":
            if row is not None:
                raise EngineError("record already exists on the main device")
            payload = dict(value or {})
            forbidden = reference_engine._reject_hidden_payload(entity, payload,
                                                                sync_visibility.ROLE_ADMIN)
            if forbidden:
                raise EngineError(f"payload carries fields outside the sync scope: {forbidden}")
            store.insert_row(connection, entity, uid, payload, role=sync_visibility.ROLE_ADMIN)
            stamped = [record_change(db, device_id="main", entity=entity, uid=uid, op="create",
                                     local_time=utcnow(), restore_epoch=epoch)]
            for key, val in payload.items():
                stamped.append(record_change(
                    db, device_id="main", entity=entity, uid=uid, op="set", field=key,
                    new=_typed(connection, entity, key, val), local_time=utcnow(),
                    restore_epoch=epoch))
            top = stamp_main_seq(db, stamped)
            counter = int(stamped[0].main_seq or top)
            reference_engine._log(connection, device_id=actor, seq=counter, op="create",
                                  entity=entity, uid=uid, field="", old=None, new=payload,
                                  local_time=utcnow(), counter=counter, status="applied")
            result["counter"] = counter
        elif op == "delete":
            if row is None:
                raise EngineError("record does not exist on the main device")
            before = store.row_payload(connection, entity, row, sync_visibility.ROLE_ADMIN)
            store.delete_row(connection, entity, uid)
            stamped_row = record_change(db, device_id="main", entity=entity, uid=uid, op="delete",
                                        local_time=utcnow(), restore_epoch=epoch)
            top = stamp_main_seq(db, [stamped_row])
            counter = int(stamped_row.main_seq or top)
            reference_engine._log(connection, device_id=actor, seq=counter, op="delete",
                                  entity=entity, uid=uid, field="", old=None, new=None,
                                  local_time=utcnow(), counter=counter, status="applied")
            result.update({"counter": counter, "deleted": before})
        elif op == "set":
            if row is None:
                raise EngineError("record does not exist on the main device")
            before = store.row_payload(connection, entity, row,
                                       sync_visibility.ROLE_ADMIN).get(field)
            store.update_field(connection, entity, uid, field, value)
            stamped_row = record_change(db, device_id="main", entity=entity, uid=uid, op="set",
                                        field=field,
                                        old=_typed(connection, entity, field, before),
                                        new=_typed(connection, entity, field, value),
                                        local_time=utcnow(), restore_epoch=epoch)
            top = stamp_main_seq(db, [stamped_row])
            counter = int(stamped_row.main_seq or top)
            reference_engine._log(connection, device_id=actor, seq=counter, op="set",
                                  entity=entity, uid=uid, field=field, old=before, new=value,
                                  local_time=utcnow(), counter=counter, status="applied")
            result.update({"counter": counter, "field": field, "old": before, "new": value})
        else:
            raise EngineError(f"unknown op {op!r}")
        db.commit()  # create_savepoint session: RELEASE keeps the outer transaction atomic
        top_value = top
    store.meta_set(connection, "counter", str(top_value + 1))
    return result


def _typed(connection: Connection, entity: str, field: str, value: Any) -> Any:
    if value is None:
        return None
    if field.endswith("_uid"):
        return str(value)
    return store.decode_value(value, store.entity_table(entity).c[field])


# ---------------------------------------------------------------- session


def _mint_rows(change: dict, counters: list[int], epoch: str | None) -> list[dict]:
    """Product rows for a hand-built (forged) contract change without a plog.

    A real device embeds its verbatim log rows; a forged session carries only
    contract fields, so the main device mints the rows itself, typed by the
    target column. Counters continue from counters[0]; each minted row takes
    the next value.
    """
    entity, uid, op = change["entity"], change["uid"], change["op"]
    try:
        when = canonical_time(dt.datetime.fromisoformat(str(change["local_time"])))
    except (ValueError, SyncLogError):
        when = canonical_time(utcnow())

    def encode(field: str, value: Any) -> str | None:
        if value is None:
            return None
        from app.snapshot_codec import encode_snapshot
        if field.endswith("_uid"):
            typed = str(value)
        else:
            table = store.entity_table(entity)
            if field not in table.c:
                raise SyncLogError("field is not a column of this entity")
            typed = store.decode_value(value, table.c[field])
        return encode_snapshot(entity, uid, {field: typed}).decode("utf-8")

    specs = []
    if op == "create":
        specs.append(("create", "*", None, None))
        for key, val in (change.get("new") or {}).items():
            specs.append(("set", key, None, val))
    elif op == "set":
        specs.append(("set", change["field"], change.get("old"), change.get("new")))
    else:
        specs.append(("delete", "*", None, None))

    rows = []
    prev = counters[1]  # hash the chain continues from (GENESIS for a new device)
    for row_op, field, old, new in specs:
        counter = counters[0]
        counters[0] += 1
        old_text, new_text = None, None
        if row_op == "set":
            old_text, new_text = encode(field, old), encode(field, new)
        digest = row_hash(prev, change["device_id"], counter, row_op, entity, uid, field,
                          old_text, new_text, when, epoch)
        rows.append({"origin_device_id": change["device_id"], "origin_counter": counter,
                     "restore_epoch": epoch, "op": row_op, "entity": entity, "uid": uid,
                     "field": field, "old_value": old_text, "new_value": new_text,
                     "local_time": when, "prev_hash": prev, "row_hash": digest})
        prev = digest
    counters[1] = prev  # the next minted change continues the same request's chain
    return rows


def _mint_seed(connection: Connection, device_id: str) -> list[Any]:
    """The next counter and the hash a device's chain continues from.

    A session that arrives without its own rows is minted here, and minting must continue the
    device's chain rather than restart at counter 1: a real device's next change continues its
    own chain, so restarting would make every second session from one device look like a
    counter reused with other content (ChainBroken), which is a harness artefact, not a product
    decision (D5).
    """
    with _session(connection) as db:
        last = db.scalars(select(SyncChangeLog)
                          .where(SyncChangeLog.origin_device_id == device_id)
                          .order_by(SyncChangeLog.origin_counter.desc()).limit(1)).first()
    if last is None:
        return [1, GENESIS_HASH]
    return [int(last.origin_counter) + 1, last.row_hash]


def _session_rows(connection: Connection, request: dict) -> tuple[list[dict], dict[int, int]]:
    """Flatten every contract change to product rows; map product counter -> contract seq."""
    rows: list[dict] = []
    counter_to_seq: dict[int, int] = {}
    seeds: dict[str, list[Any]] = {}
    for change in request["changes"]:
        plog = change.get("plog")
        if isinstance(plog, dict) and isinstance(plog.get("rows"), list) and plog["rows"]:
            group = plog["rows"]
        else:
            device = change["device_id"]
            if device not in seeds:
                seeds[device] = _mint_seed(connection, device)
            group = _mint_rows(change, seeds[device], request.get("epoch") or None)
        for row in group:
            rows.append(row)
            counter_to_seq[int(row["origin_counter"])] = int(change["seq"])
    return rows, counter_to_seq


def _encode_current(connection: Connection, entity: str, uid: str, field: str) -> str | None:
    """The current value on main, snapshot-coded exactly as record_change would."""
    from app.snapshot_codec import encode_snapshot
    table = store.entity_table(entity)
    row = store.row_for_uid(connection, entity, uid)
    if row is None:
        return None
    if field.endswith("_uid"):
        column = field[:-4] + "_id"
        parent_id = row[column]
        if parent_id is None:
            return None
        parent_table = store.entity_table(PARENT_REFS[entity][column])
        parent = connection.execute(
            parent_table.select().where(parent_table.c.id == parent_id)).mappings().first()
        value = None if parent is None else parent["sync_uid"]
    else:
        value = row[field]
    if value is None:
        return None
    return encode_snapshot(entity, uid, {field: value}).decode("utf-8")


def _plan_inputs(connection: Connection, rows: list[dict], base_main_seq: int):
    """main_values / main_deleted / main_touched, read only for what the session can ask about.

    Two bounded reads, not the whole stamped log (P1): the session's own records decide which
    of them main has deleted, and the window after the device's base decides which main touched.
    """
    main_values: dict = {}
    for row in rows:
        if row["op"] == "set":
            key = (row["entity"], row["uid"], row["field"])
            if key not in main_values:
                main_values[key] = _encode_current(connection, *key)
    records = sorted({(row["entity"], row["uid"]) for row in rows})
    deleted: set = set()
    touched: set = set()
    with _session(connection) as db:
        if records:
            for entry in db.scalars(select(SyncChangeLog)
                                    .where(SyncChangeLog.main_seq.is_not(None),
                                           tuple_(SyncChangeLog.entity, SyncChangeLog.uid)
                                           .in_(records))
                                    .order_by(SyncChangeLog.main_seq)):
                rec = (entry.entity, entry.uid)
                if entry.op == "create":
                    deleted.discard(rec)
                elif entry.op == "delete":
                    deleted.add(rec)
        for entry in db.execute(select(SyncChangeLog.entity, SyncChangeLog.uid).distinct()
                                .where(SyncChangeLog.main_seq > base_main_seq)):
            touched.add((entry.entity, entry.uid))
    return main_values, deleted, touched


def _may_edit(role: str, entity: str, field: str) -> bool:
    """GLUE edit policy (edit rights are undecided, SYNC_DESIGN section 8):
    a role may set the fields it may see (export can_read), plus create/delete
    markers for replicated entities. Flagged for Mo: the real policy is his call."""
    if field == sync_change_log.MARKER_FIELD:
        return entity in SYNC_ENTITIES
    return sync_device_export.can_read(role, entity, field)


def apply_session(connection: Connection, request: dict, *, session_id: str,
                  fault=None) -> dict:
    """One session through the real executor; mirrors outcomes for the scenarios."""
    device_id, role = request["device_id"], request["role"]
    with _session(connection) as db:
        state = db.get(SyncDeviceState, device_id)
        state_role = None if state is None else state.role
        state_last_counter = 0 if state is None else int(state.last_counter_received)
    mirror_device = reference_engine.device_row(connection, device_id)
    if state is None or mirror_device is None:
        return contract.refusal("refused_role", "This device is not paired with the main device.")
    if state_role != role:
        return contract.refusal("refused_role", "The device role does not match its pairing.")

    main_epoch = read_epoch(connection)
    if (request.get("epoch") or None) != (main_epoch or None):
        if request["changes"]:
            head = request["changes"][-1]
            connection.execute(
                text("UPDATE harness_sync_device SET last_seq = :seq, last_hash = :hash "
                     "WHERE device_id = :d"),
                {"seq": head["seq"], "hash": head["hash"], "d": device_id})
        return contract.refusal(
            "refused_restore",
            "The main device's database was restored from a backup. Sync is refused until the "
            "administrator decides which side is current.")

    existing = connection.execute(
        text("SELECT request_sha256, response_json FROM harness_sync_session WHERE session_id = :s"),
        {"s": session_id}).mappings().first()
    request_sha = contract.sha256_text(contract.canonical(
        {k: v for k, v in request.items() if k != "changes"} |
        {"changes": [{k: v for k, v in c.items() if k != "plog"} for c in request["changes"]]}))
    if existing is not None:
        if existing["request_sha256"] != request_sha:
            return contract.refusal("refused_protocol",
                                    "This session id was already used for a different session.")
        response = json.loads(existing["response_json"])
        response["replayed"] = True
        return response

    rows, counter_to_seq = _session_rows(connection, request)
    base_main_seq = int(request["base_counter"])
    main_values, main_deleted, main_touched = _plan_inputs(connection, rows, base_main_seq)
    with _session(connection) as db:
        applied_map = {int(r.origin_counter): r.row_hash for r in db.scalars(
            select(SyncChangeLog).where(SyncChangeLog.origin_device_id == device_id))}
    try:
        plan = plan_session(role=role, device_id=device_id, rows=rows, applied=applied_map,
                            last_counter=state_last_counter, main_values=main_values,
                            main_deleted=main_deleted, main_touched=main_touched,
                            may_edit=_may_edit)
    except ChainBroken as exc:
        return contract.refusal("refused_chain", f"The device's change history is not continuous: {exc}")
    except SyncLogError as exc:
        return contract.refusal("refused_protocol", f"Malformed session content: {exc}")

    corrections: list[dict] = []
    created: dict[str, list[str]] = {}   # uid -> fields set this session (create tracking)
    apply_counter = {"n": 0}

    # Payload of each create in this session (its set rows), so the create INSERT
    # carries real foreign keys instead of placeholders. Counter-ordered rows.
    create_values: dict[str, dict] = {}
    create_marker: dict[str, int] = {}
    for r in rows:
        counter, op_name, row_uid = int(r["origin_counter"]), r["op"], r["uid"]
        if counter <= state_last_counter:
            continue
        if op_name == "create" and row_uid not in create_marker:
            create_marker[row_uid] = counter
            create_values.setdefault(row_uid, {})
        elif op_name == "set" and row_uid in create_marker and counter > create_marker[row_uid]:
            create_values[row_uid][r["field"]] = \
                value_of(r["new_value"], r["entity"], row_uid, r["field"]) \
                if r["new_value"] is not None else None
    fresh_count = max(1, len([r for r in rows
                              if int(r["origin_counter"]) > state_last_counter]))

    correction_by_uid: dict[str, str] = {}

    def correct_code(conn, uid: str, value: str) -> str:
        """GLUE around product rule 7 (the executor has no correction hook): a code
        another row already holds becomes the next free one. Returns the code to use."""
        if uid in correction_by_uid:
            return correction_by_uid[uid]
        codes = [r[0] for r in conn.execute(
            text("SELECT code FROM employees WHERE sync_uid <> :u"), {"u": uid})]
        if value not in codes:
            return value
        numbers = [int(c.split("-")[1]) for c in codes if isinstance(c, str)
                   and c.startswith("MY-") and c.split("-")[1].isdigit()]
        fixed = resolve_duplicate_code(value, codes, max(numbers or [0]))
        corrections.append({"entity": "employees", "uid": uid, "old": value, "new": fixed.code})
        correction_by_uid[uid] = fixed.code
        return fixed.code

    def apply_op(db, op, as_decided: bool = False):
        conn = db.connection()
        apply_counter["n"] += 1
        if fault is not None and fresh_count > 1 and apply_counter["n"] == fresh_count // 2:
            fault("main_mid_apply")
        if op.kind == "create":
            payload = dict(create_values.get(op.uid) or {})
            if op.entity == "employees" and isinstance(payload.get("code"), str):
                payload["code"] = correct_code(conn, op.uid, payload["code"])
            store.insert_row(conn, op.entity, op.uid, payload,
                             role=sync_visibility.ROLE_ADMIN)
            created[op.uid] = []
        elif op.kind == "delete":
            store.delete_row(conn, op.entity, op.uid)
        else:
            value = value_of(op.new_value, op.entity, op.uid, op.field) if op.new_value else None
            if op.entity == "employees" and op.field == "code" and op.uid in created and \
                    isinstance(value, str):
                value = correct_code(conn, op.uid, value)
            store.update_field(conn, op.entity, op.uid, op.field, value)
            if op.uid in created:
                created[op.uid].append(op.field)

    with _session(connection) as db:
        try:
            result = executor_apply_session(
                db, device_id=device_id, role=role, rows=rows, applied=applied_map,
                main_values=main_values, main_deleted=main_deleted, main_touched=main_touched,
                may_edit=_may_edit, apply_op=apply_op, main_epoch=_epoch_int(connection, main_epoch),
                device_epoch=_epoch_int(connection, request.get("epoch") or None),
                device_last_synced_counter=int(request.get("device_last_counter") or 0),
                protocol_version=contract.PROTOCOL, now=utcnow())
        except ChainBroken as exc:
            return contract.refusal("refused_chain", f"The device's change history is not continuous: {exc}")
        db.commit()  # create_savepoint session: RELEASE keeps the outer transaction atomic

    if result.outcome == REFUSED:
        status = {"protocol_version": "refused_protocol", "unknown_device": "refused_role",
                  "role_mismatch": "refused_role", "device_revoked": "refused_role"}.get(
                      result.reason, "refused_restore")
        messages = {"refused_restore": "The main device's database was restored from a backup. "
                                       "Sync is refused until the administrator decides which side "
                                       "is current.",
                    "refused_role": "This device is not paired with the main device, or its "
                                    "pairing was revoked.",
                    "refused_protocol": "The session does not match the sync protocol."}
        return contract.refusal(status, messages[status])
    if result.outcome == BLOCKED:
        return contract.refusal(
            "blocked", "A session from this device was returned and waits for the administrator; "
                       "sync stays stopped until then.")
    if result.outcome == RETURNED_SESSION:
        warning = {}
        if result.session_digest:
            with _session(connection) as db:
                returned = db.scalar(select(SyncReturnedSession).where(
                    SyncReturnedSession.session_digest == result.session_digest))
                if returned is not None:
                    warning = json.loads(returned.warning_json)
        names = ".".join(str(warning.get(k) or "?") for k in ("entity", "field"))
        _alert(connection, kind="hidden_field_edit", device_id=device_id,
               entity=str(warning.get("entity") or ""), uid=str(warning.get("uid") or ""),
               field=str(warning.get("field") or ""),
               detail=f"session returned: {result.reason}")
        return contract.refusal(
            "returned",
            f"Sync stopped: this device sent a change it may not make ({names}). "
            "The administrator who entered it must remove it before sync can continue.")

    # APPLIED: mirror the outcomes into the observation tables and answer.
    conflict_ids: dict[int, int] = {}
    with _session(connection) as db:
        for row in db.scalars(select(SyncConflict).where(SyncConflict.device_id == device_id,
                                                         SyncConflict.status == "pending")):
            conflict_ids[int(row.origin_counter)] = int(row.id)

    ops = plan_to_ops(plan, device_id=device_id,
                      applied_last_counter=state_last_counter, received_at=utcnow())
    seqs_applied = sorted({counter_to_seq[o.origin_counter] for o in ops.ops})
    seqs_duplicate = sorted({counter_to_seq[int(_g(r, "origin_counter"))] for r in plan.duplicates})
    conflict_seqs: dict[int, dict] = {}
    for c in ops.conflicts:
        seq = counter_to_seq[c["origin_counter"]]
        conflict_seqs.setdefault(seq, {
            "seq": seq, "conflict_id": conflict_ids.get(c["origin_counter"]),
            "kind": KIND_MAP[c["reason"]], "entity": c["entity"], "uid": c["uid"],
            "field": "" if c["field"] == "*" else c["field"]})
        src_row = next((r for r in rows if int(r["origin_counter"]) == c["origin_counter"]), None)
        _mirror_conflict(connection, conflict_seqs[seq], c, request, session_id, src_row)
    applied_counters = {o.origin_counter for o in ops.ops}
    for change in request["changes"]:
        group_counters = [c for c, s in counter_to_seq.items() if s == int(change["seq"])]
        if any(c in applied_counters for c in group_counters):
            _mirror_applied(connection, change, group_counters, session_id)
    for correction in corrections:
        with _session(connection) as db:
            row = record_change(db, device_id="main", entity=correction["entity"],
                                uid=correction["uid"], op="set", field="code",
                                old=correction["old"], new=correction["new"],
                                local_time=utcnow(), restore_epoch=main_epoch)
            stamp_main_seq(db, [row])
            correction_seq = int(row.main_seq)
            db.commit()  # create_savepoint session: RELEASE keeps the outer transaction atomic
        reference_engine._log(connection, device_id="main", seq=correction_seq, op="set",
                              entity=correction["entity"], uid=correction["uid"], field="code",
                              old=correction["old"], new=correction["new"], local_time=utcnow(),
                              counter=correction_seq, status="applied", session_id=session_id)
    _mirror_incomplete(connection, created)

    top = connection.execute(text("SELECT coalesce(max(main_seq), 0) FROM sync_change_log")).scalar()
    store.meta_set(connection, "counter", str(int(top) + 1))
    response = {
        "protocol": contract.PROTOCOL,
        "status": "ok",
        "message": "",
        "replayed": False,
        "main_epoch": main_epoch,
        "server_counter": int(top),
        "applied": seqs_applied,
        "duplicate": seqs_duplicate,
        "conflicts": list(conflict_seqs.values()),
        "rejected": [],
        "resolved": reference_engine._collect_resolutions(connection, device_id),
        "code_corrections": corrections,
        "changes": pull_items(connection, role=role, since_counter=base_main_seq,
                              device_id=device_id),
        "incomplete": reference_engine._incomplete(connection),
    }
    connection.execute(
        text("""INSERT INTO harness_sync_session(session_id, device_id, request_sha256, response_json)
                VALUES (:s, :d, :sha, :json)"""),
        {"s": session_id, "d": device_id, "sha": request_sha,
         "json": json.dumps(response, sort_keys=True, default=str)})
    return response


def _g(row, key):
    return row.get(key) if isinstance(row, dict) else getattr(row, key, None)


def _alert(connection: Connection, *, kind: str, device_id: str, entity: str, uid: str,
           field: str, detail: str) -> None:
    reference_engine._alert(connection, kind=kind, device_id=device_id, entity=entity, uid=uid,
                            field=field, detail=detail)


def _mirror_applied(connection: Connection, change: dict, group_counters: list[int],
                    session_id: str) -> None:
    """One observation row per applied contract change (a create keeps its payload)."""
    seq = int(change["seq"])
    with _session(connection) as db:
        seqs = db.scalars(select(SyncChangeLog.main_seq).where(
            SyncChangeLog.origin_device_id == change["device_id"],
            SyncChangeLog.origin_counter.in_(group_counters),
            SyncChangeLog.main_seq.is_not(None))).all()
    marker_seq = int(min(seqs)) if seqs else 0
    if change["op"] == "create":
        payload = None
        row = store.row_for_uid(connection, change["entity"], change["uid"])
        if row is not None:
            payload = store.row_payload(connection, change["entity"], row,
                                        sync_visibility.ROLE_ADMIN)
        reference_engine._log(connection, device_id=change["device_id"], seq=seq, op="create",
                              entity=change["entity"], uid=change["uid"], field="", old=None,
                              new=payload, local_time=_parse_time(change["local_time"]),
                              counter=marker_seq, status="applied", session_id=session_id,
                              prev_hash=change["prev_hash"], change_hash=change["hash"])
    else:
        reference_engine._log(connection, device_id=change["device_id"], seq=seq,
                              op=change["op"], entity=change["entity"], uid=change["uid"],
                              field=change.get("field", ""), old=change.get("old"),
                              new=change.get("new"), local_time=_parse_time(change["local_time"]),
                              counter=marker_seq, status="applied", session_id=session_id,
                              prev_hash=change["prev_hash"], change_hash=change["hash"])


def _parse_time(value: Any) -> dt.datetime:
    try:
        return dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return utcnow()


def _mirror_conflict(connection: Connection, entry: dict, c: dict, request: dict,
                     session_id: str, src_row: dict | None = None) -> None:
    """The observation-table row for one product conflict (id kept equal)."""
    main_value = None
    if c["reason"] == "same_field_changed":
        main_value = _decode_or_none(c["entity"], c["uid"], c["field"],
                                     _encode_current(connection, c["entity"], c["uid"], c["field"]))
    elif c["reason"] == "delete_against_edit":
        row = store.row_for_uid(connection, c["entity"], c["uid"])
        if row is not None:
            role = request["role"]
            main_value = store.row_payload(connection, c["entity"], row, role)
    device_value = _decode_or_none(c["entity"], c["uid"], c["field"], c["new_value"])
    connection.execute(
        text("""INSERT INTO harness_sync_conflict(id, kind, entity, uid, field, device_id,
                 device_seq, device_value, device_time, main_value, main_time, main_device,
                 session_id)
                VALUES (:id, :kind, :entity, :uid, :field, :device_id, :device_seq,
                        :device_value, :device_time, :main_value, :main_time, 'main', :session_id)
                ON CONFLICT (id) DO NOTHING"""),
        {"id": entry["conflict_id"], "kind": entry["kind"], "entity": c["entity"],
         "uid": c["uid"], "field": entry["field"], "device_id": c["origin_device_id"],
         "device_seq": entry["seq"], "device_value": _json(device_value),
         "device_time": _parse_time((src_row or {}).get("local_time")),
         "main_value": _json(main_value), "main_time": utcnow(),
         "session_id": session_id})


def _decode_or_none(entity: str, uid: str, field: str, text_value: str | None) -> Any:
    if text_value is None or field == "*":
        return None
    try:
        return store.encode_value(value_of(text_value, entity, uid, field))
    except (SyncLogError, ValueError):
        return None


def _mirror_incomplete(connection: Connection, created: dict[str, list[str]]) -> None:
    """Rule 8 glue: a record created without required fields waits for the administrator."""
    for uid, fields in created.items():
        missing = _missing_required_for("employees", fields)
        if not missing:
            continue
        connection.execute(
            text("""INSERT INTO harness_sync_incomplete(entity, uid, device_id) VALUES (:e, :u, :d)
                    ON CONFLICT (entity, uid) DO NOTHING"""),
            {"e": "employees", "u": uid, "d": "sync"})
        _alert(connection, kind="incomplete_employee", device_id="sync", entity="employees",
               uid=uid, field=",".join(sorted(missing)),
               detail="created on a device that cannot see required fields; the administrator "
                      "must complete it")


def _missing_required_for(entity: str, fields: list[str]) -> list[str]:
    table = store.entity_table(entity)
    seen = {f[:-4] + "_id" if f.endswith("_uid") else f for f in fields}
    missing = []
    for column in table.c:
        if column.name in ("id", "sync_uid") or column.name in store.NEVER_SYNCED:
            continue
        if column.nullable or column.default is not None or column.server_default is not None:
            continue
        if column.name not in seen:
            missing.append(column.name)
    return missing


# ---------------------------------------------------------------- pull (glue over product export)


def pull_items(connection: Connection, *, role: str, since_counter: int,
               device_id: str | None = None) -> list[dict]:
    """Pull items keyed by main_seq; set rows filtered by the REAL role filter.

    Markers are glue: sync_device_export.filter_rows drops them by design, so
    creates are regrouped from the live row (same as the reference engine) and
    delete markers pass through for every role that held the record.
    """
    items: list[dict] = []
    if since_counter <= 0:
        for entity in store.BUSINESS_ENTITIES:
            table = store.entity_table(entity)
            for row in connection.execute(table.select()).mappings().all():
                payload = store.row_payload(connection, entity, row, role)
                if not payload:
                    continue
                items.append({"counter": 0, "op": "create", "entity": entity,
                              "uid": row["sync_uid"], "field": "", "new": payload,
                              "main_time": None, "main_device": "main"})
    # A full-state pull is the whole picture as it stands now; replaying the change log after it sent every record a
    # second time (review I9, 16 Dec 2026).
    if since_counter <= 0:
        # Same rule as the reference engine: the snapshot carries the tombstones, so a device that still holds a record
        # main deleted lets go of it without replaying the whole log (I9).
        with _session(connection) as db:
            logged = db.execute(text("SELECT DISTINCT entity, uid FROM sync_change_log")).all()
        # A delete ROW in the log is not a deleted record: a device's delete that main refused as a conflict is imported
        # into the log too, and sending it as a tombstone removed a record from a device that main still holds
        # (delete_vs_edit, product engine, 16 Dec 2026). A record is deleted when main has no live row for it.
        deleted = sorted((entity, uid) for entity, uid in logged
                         if store.row_for_uid(connection, entity, uid) is None)
        for entity, uid in deleted:
            items.append({"counter": 0, "op": "delete", "entity": entity, "uid": uid,
                          "field": "", "new": None, "main_time": None, "main_device": "main"})
        return items
    with _session(connection) as db:
        rows = export_changes(db, since_counter)
    visible = {r["main_seq"] for r in filter_rows(rows, role)}
    # Only the newest value per (entity, uid, field): replaying a value a later row
    # (e.g. a code correction) replaced can violate constraints on the device, and
    # the end state is the same.
    latest: dict[tuple, int] = {}
    for r in rows:
        if r["op"] == "set":
            key = (r["entity"], r["uid"], r["field"])
            latest[key] = max(latest.get(key, 0), int(r["main_seq"]))
    for entry in rows:
        entity, uid = entry["entity"], entry["uid"]
        if device_id is not None and entry["origin_device_id"] == device_id:
            continue  # the device already holds its own rows; echoing them double-applies
        if entry["op"] == "set":
            if entry["main_seq"] not in visible or \
                    int(entry["main_seq"]) < latest[(entity, uid, entry["field"])]:
                continue
            items.append({"counter": entry["main_seq"], "op": "set", "entity": entity, "uid": uid,
                          "field": entry["field"],
                          "new": _decode_or_none(entity, uid, entry["field"], entry["value"]),
                          "main_time": None, "main_device": entry["origin_device_id"]})
        elif entry["op"] == "create":
            row = store.row_for_uid(connection, entity, uid)
            if row is None:
                continue
            payload = store.row_payload(connection, entity, row, role)
            if not payload:
                continue
            items.append({"counter": entry["main_seq"], "op": "create", "entity": entity,
                          "uid": uid, "field": "", "new": payload,
                          "main_time": None, "main_device": entry["origin_device_id"]})
        else:
            items.append({"counter": entry["main_seq"], "op": "delete", "entity": entity,
                          "uid": uid, "field": "", "new": None,
                          "main_time": None, "main_device": entry["origin_device_id"]})
    items.sort(key=lambda item: item["counter"])
    return items


def confirm_session(connection: Connection, *, session_id: str, device_id: str,
                    applied_counter: int) -> None:
    reference_engine.confirm_session(connection, session_id=session_id, device_id=device_id,
                                     applied_counter=applied_counter)
    with _session(connection) as db:
        state = db.get(SyncDeviceState, device_id)
        if state is not None:
            state.last_main_seq_sent = applied_counter
            db.commit()  # create_savepoint session


# ---------------------------------------------------------------- conflicts (product decision)


def resolve_conflict(connection: Connection, *, conflict_id: int, decision: str,
                     actor: str = "admin") -> dict:
    """The administrator's accept or reject through app/sync_conflict_decisions.py."""
    if decision not in ("accept", "reject"):
        raise EngineError("decision must be accept or reject")

    def apply_op(db, op, as_decided: bool = False):
        conn = db.connection()
        if op.kind == "delete":
            store.delete_row(conn, op.entity, op.uid)
        elif op.kind == "set":
            value = value_of(op.new_value, op.entity, op.uid, op.field) if op.new_value else None
            store.update_field(conn, op.entity, op.uid, op.field, value)

    with _session(connection) as db:
        try:
            row = apply_decision(db, conflict_id, decision=decision, decided_by=actor,
                                 apply_op=apply_op, now=utcnow())
        except SyncLogError as exc:
            raise EngineError(str(exc)) from None
        if decision == "accept" and row.status == "accepted":
            # GLUE (section 8 open item, "belongs to the decision wiring"): broadcast
            # the decision as a MAIN-origin row. Stamping the conflicted device row
            # would not reach the deciding device itself (its own rows are not echoed
            # back) and would mark a row applied that never won on its own.
            if row.reason == "delete_against_edit":
                stamped_row = record_change(db, device_id="main", entity=row.entity,
                                            uid=row.uid, op="delete",
                                            field=sync_change_log.MARKER_FIELD,
                                            local_time=utcnow())
                accepted_value = None
                mirrored_op, mirrored_field = "delete", ""
            else:
                accepted_value = (value_of(row.device_new_value, row.entity, row.uid, row.field)
                                  if row.device_new_value is not None else None)
                stamped_row = record_change(
                    db, device_id="main", entity=row.entity, uid=row.uid, op="set",
                    field=row.field, new=accepted_value, local_time=utcnow())
                mirrored_op, mirrored_field = "set", row.field
            stamp_main_seq(db, [stamped_row])
            # The accepted value is a real change on the main device, so the observation
            # table records it as applied, exactly as an imported session is mirrored.
            # Without this row the "no lost change" guard reads the value the conflict
            # replaced as the last applied change and reports a silent overwrite. The
            # value is read back in the harness's own encoding, not the typed Python
            # value the product stores (a date is not JSON serialisable).
            mirrored_new = None if mirrored_op == "delete" else _decode_or_none(
                row.entity, row.uid, mirrored_field,
                _encode_current(db.connection(), row.entity, row.uid, mirrored_field))
            reference_engine._log(
                db.connection(), device_id="main", seq=int(stamped_row.main_seq),
                op=mirrored_op, entity=row.entity, uid=row.uid, field=mirrored_field,
                old=None, new=mirrored_new, local_time=utcnow(),
                counter=int(stamped_row.main_seq), status="applied")
        db.commit()  # create_savepoint session: RELEASE keeps the outer transaction atomic
    connection.execute(
        text("""UPDATE harness_sync_conflict SET status = :status, resolved_by = :actor,
                resolved_at = now(), notified_at = NULL WHERE id = :i"""),
        {"status": decision + "ed", "actor": actor, "i": conflict_id})
    return {"conflict_id": conflict_id, "decision": decision, "counter": None}


def rebaseline_device(connection: Connection, *, device_id: str) -> dict:
    """Administrator decision after a restore: the restored main device is the truth.

    The device record rewinds to the log head the restored database actually
    holds. A later edit from the device still cannot continue the chain (design
    open item, see the module docstring); the empty-queue resync below works.
    """
    reference_engine.rebaseline_device(connection, device_id=device_id)
    with _session(connection) as db:
        head = db.scalar(select(SyncChangeLog.origin_counter).where(
            SyncChangeLog.origin_device_id == device_id).order_by(
            SyncChangeLog.origin_counter.desc()).limit(1))
        state = db.get(SyncDeviceState, device_id)
        if state is not None:
            state.last_counter_received = int(head or 0)
            state.last_main_seq_sent = 0
            db.commit()  # create_savepoint session
    return {"device_id": device_id, "epoch": read_epoch(connection)}


def complete_employee(connection: Connection, *, uid: str, values: dict,
                      actor: str = "admin") -> dict:
    for field, value in values.items():
        main_local_change(connection, op="set", entity="employees", uid=uid, field=field,
                          value=value, actor=actor)
    connection.execute(
        text("UPDATE harness_sync_incomplete SET status = 'complete' "
             "WHERE entity = 'employees' AND uid = :u"), {"u": uid})
    return {"uid": uid, "completed": sorted(values)}
