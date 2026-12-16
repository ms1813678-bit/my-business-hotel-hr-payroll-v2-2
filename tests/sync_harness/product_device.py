"""Device side of the product-core engine: real app/sync_change_log.py recording.

Every local edit is written to the device's own database and recorded in the
device's real ``sync_change_log`` table through
``app.sync_change_log.record_change``: per-device counter, hash chain,
canonical UTC time, snapshot-coded values. That is product code making the
record, not a test double.

The harness contract envelope stays the transport between processes, so this
module also keeps the glue bookkeeping the contract needs but the product log
does not carry:

- ``harness_sync_outbox``: queue state per CONTRACT change (queued, applied,
  conflict, ...). One row per contract change; its seq is the FIRST product
  counter of the change, because a create is one contract change but several
  log rows (a marker plus one set row per field).
- ``harness_sync_plog``: the verbatim product log rows behind each contract
  change. The main device must feed app/sync_apply.py the exact rows this
  device minted: re-encoding values on the main device could change the bytes
  (datetime offsets, decimal scale) and break the hash chain.

KNOWN DIFFERENCE FROM THE REFERENCE DEVICE, on purpose (16 Dec 2026): the reference device sends the record hash it
deleted and its main device compares that hash with the record it holds. This device cannot, because the product's log
refuses any value on a create or delete marker - `app/sync_change_log.py:114-120` raises "create and delete markers
carry no field or value", the table's own constraint is `(op = 'set') = (field <> '*')` (`app/models.py:258`), and the
log has one writer. The product protects the same case elsewhere: `app/sync_apply.py:136-143` compares the delete's
arrival with the record's change history on main and refuses it as `delete_against_edit`. So the behaviour is covered
(the `delete_vs_edit` scenario runs on this device too), but the wire shape of a delete is NOT modelled here. Do not
read this device as evidence that the product carries a base hash for a delete: it does not, by design.

Pull-apply, response handling and rebaseline reuse the reference engine's
device glue: the product has no device-side apply yet (build order item 5).
That glue is marked as such in device_engine.py and is shared, not copied.
"""

from __future__ import annotations

import datetime as dt
import json
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app import sync_visibility
from app.sync_change_log import record_change
from app.sync_uid import ENTITIES as SYNC_ENTITIES
from app.sync_uid import canonical_uid

from . import contract, device_engine, store

initialise = device_engine.initialise
identity = device_engine.identity
pending_state = device_engine.pending_state
apply_response = device_engine.apply_response          # glue (item 5 not built)
apply_pull = device_engine.apply_pull                  # glue (item 5 not built)
rebaseline_local = device_engine.rebaseline_local      # glue (item 5 not built)


class DeviceError(device_engine.DeviceError):
    pass


def _typed(connection: Connection, entity: str, field: str, value: Any) -> Any:
    """A wire value as the typed python value snapshot_codec encodes canonically."""
    if value is None:
        return None
    if field.endswith("_uid"):
        return str(value)
    column = field
    table = store.entity_table(entity)
    return store.decode_value(value, table.c[column])


def _record(connection: Connection, *, device_id: str, epoch: str | None, op: str, entity: str,
            uid: str, field: str, old: Any, new: Any, when: dt.datetime) -> list[dict]:
    """Mint the product log rows for one contract change. Returns them as dicts."""
    rows = []

    def add(**kwargs):
        with store._orm_session(connection) as session:
            row = record_change(session, device_id=device_id, entity=entity, uid=uid,
                                local_time=when, restore_epoch=epoch, **kwargs)
            data = {
                "origin_device_id": row.origin_device_id,
                "origin_counter": int(row.origin_counter),
                "restore_epoch": row.restore_epoch, "op": row.op, "entity": row.entity,
                "uid": row.uid, "field": row.field, "old_value": row.old_value,
                "new_value": row.new_value, "local_time": row.local_time,
                "prev_hash": row.prev_hash, "row_hash": row.row_hash,
            }
            session.commit()  # create_savepoint session: RELEASE keeps the outer tx atomic
        rows.append(data)

    if op == "create":
        add(op="create", field="*", old=None, new=None)
        for key, value in (new or {}).items():
            add(op="set", field=key, old=None,
                new=_typed(connection, entity, key, value))
    elif op == "set":
        add(op="set", field=field, old=old, new=new)
    else:
        add(op="delete", field="*", old=None, new=None)
    return rows


def queue_local_change(connection: Connection, *, op: str, entity: str, uid: str,
                       field: str = "", value: Any = None,
                       local_time: dt.datetime | None = None) -> dict:
    """A screen edit on this device: apply locally, record in the real change log."""
    me = identity(connection)
    if entity not in SYNC_ENTITIES:
        raise DeviceError(f"entity outside sync scope: {entity!r}")
    canonical_uid(uid)
    role = me["role"]
    when = local_time or dt.datetime.now(dt.timezone.utc)
    if when.tzinfo is None:
        when = when.replace(tzinfo=dt.timezone.utc)

    if op == "create":
        if store.row_for_uid(connection, entity, uid) is not None:
            raise DeviceError("record already exists on this device")
        payload = dict(value or {})
        store.insert_row(connection, entity, uid, payload, role=role)
        old_wire, new_wire, wire_field = None, payload, ""
    elif op == "set":
        row = store.row_for_uid(connection, entity, uid)
        if row is None:
            raise DeviceError("record does not exist on this device")
        base_column = field[:-4] + "_id" if field.endswith("_uid") else field
        if base_column not in sync_visibility.visible_columns(entity, role):
            raise DeviceError(f"this device may not edit {entity}.{field}")
        old_wire = store.row_payload(connection, entity, row, role).get(field)
        store.update_field(connection, entity, uid, field, value)
        new_wire, wire_field = value, field
    elif op == "delete":
        row = store.row_for_uid(connection, entity, uid)
        if row is None:
            raise DeviceError("record does not exist on this device")
        old_wire = store.record_sha256(connection, entity, uid, role)
        store.delete_row(connection, entity, uid)
        new_wire, wire_field = None, ""
    else:
        raise DeviceError(f"unknown op {op!r}")

    old_typed = new_typed = None
    if op == "set":
        old_typed = _typed(connection, entity, field, old_wire)
        new_typed = _typed(connection, entity, field, new_wire)

    rows = _record(connection, device_id=me["device_id"], epoch=me["epoch"], op=op,
                   entity=entity, uid=uid, field=wire_field if op == "set" else "",
                   old=old_typed, new=payload if op == "create" else new_typed, when=when)

    seq = rows[0]["origin_counter"]
    connection.execute(
        text("""INSERT INTO harness_sync_outbox(seq, op, entity, uid, field, old_value, new_value,
                 local_time, prev_hash, hash) VALUES (:seq, :op, :entity, :uid, :field, :old,
                 :new, :local_time, :prev_hash, :hash)"""),
        {"seq": seq, "op": op, "entity": entity, "uid": uid, "field": wire_field,
         "old": _json(old_wire), "new": _json(new_wire), "local_time": when,
         "prev_hash": rows[0]["prev_hash"], "hash": rows[-1]["row_hash"]},
    )
    connection.execute(
        text("INSERT INTO harness_sync_plog(seq, rows_json) VALUES (:seq, :rows)"),
        {"seq": seq, "rows": json.dumps(rows)},
    )
    return {"seq": seq, "hash": rows[-1]["row_hash"]}


def _json(value: Any) -> str | None:
    return None if value is None else json.dumps(value, sort_keys=True, separators=(",", ":"))


def _unjson(value: str | None) -> Any:
    return None if value is None else json.loads(value)


def build_request(connection: Connection, *, session_id: str) -> dict:
    """The session the device sends: its unsent queue, product rows embedded verbatim."""
    me = identity(connection)
    rows = connection.execute(
        text("""SELECT o.seq, o.op, o.entity, o.uid, o.field, o.old_value, o.new_value,
                       o.local_time, o.prev_hash, o.hash, p.rows_json
                FROM harness_sync_outbox o JOIN harness_sync_plog p ON p.seq = o.seq
                WHERE o.state = 'queued' ORDER BY o.seq""")
    ).mappings().all()
    changes = []
    for row in rows:
        changes.append({
            "device_id": me["device_id"], "seq": int(row["seq"]), "op": row["op"],
            "entity": row["entity"], "uid": row["uid"], "field": row["field"],
            "old": _unjson(row["old_value"]), "new": _unjson(row["new_value"]),
            "local_time": row["local_time"].astimezone(dt.timezone.utc).isoformat(),
            "prev_hash": row["prev_hash"], "hash": row["hash"],
            "plog": {"rows": json.loads(row["rows_json"])},
        })
    return {"protocol": contract.PROTOCOL, "session_id": session_id,
            "device_id": me["device_id"], "role": me["role"], "epoch": me["epoch"],
            "base_counter": me["applied_counter"],
            "device_last_counter": int(store.meta_get(connection, "device_counter_on_main") or 0),
            "changes": changes}
