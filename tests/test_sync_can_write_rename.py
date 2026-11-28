"""Rename can_write -> can_read: behaviour-neutral, old name gone.

The matrix below passes unchanged on the code before the rename (can_write) and after it (can_read).
"""
import importlib

import pytest

from app import sync_device_export as x
from app import sync_visibility as v


def test_old_name_is_gone_from_the_module_and_from_sync_apply():
    assert not hasattr(x, "can_write")
    assert not hasattr(importlib.import_module("app.sync_apply"), "can_write")


@pytest.mark.parametrize("role,entity,field,ok", [
    (v.ROLE_ASSISTANT, "employees", "basic_salary", False),
    (v.ROLE_ASSISTANT, "employees", "full_name", True),
    (v.ROLE_ASSISTANT, "employees", "branch_name", False),
    (v.ROLE_ASSISTANT, "employees", "branch_id", False),
    (v.ROLE_ASSISTANT, "employees", "department_uid", True),
    (v.ROLE_FINANCE, "employees", "basic_salary", True),
    (v.ROLE_FINANCE, "employees", "branch_name", False),
    ("bogus", "employees", "full_name", False),
    (v.ROLE_FINANCE, "employees", "id", False),
    (v.ROLE_FINANCE, 5, "name", False),
])
def test_can_read_matches_the_old_can_write_matrix(role, entity, field, ok):
    assert x.can_read(role, entity, field) is ok
    assert x.validate(role, entity, field) is ok


def test_filter_rows_output_is_unchanged_for_all_roles():
    rows = [{"entity": "employees", "uid": "u1", "field": f, "value": "v",
             "main_seq": i, "origin_device_id": "d1", "origin_counter": i,
             "restore_epoch": 0}
            for i, f in enumerate(["full_name", "basic_salary", "branch_id", "photo_path"], start=1)]
    assert [r["field"] for r in x.filter_rows(rows, v.ROLE_ASSISTANT)] == ["full_name"]
    assert [r["field"] for r in x.filter_rows(rows, v.ROLE_FINANCE)] == ["full_name", "basic_salary"]
    assert [r["field"] for r in x.filter_rows(rows, v.ROLE_ADMIN)] == ["full_name", "basic_salary"]
    assert x.filter_rows(rows, "bogus") == []


def test_sync_apply_still_detects_hidden_fields_after_the_rename():
    # Same scenario as test_sync_apply.py's hidden-field test at 948e70e.
    from tests.test_sync_apply import EMP, mk, plan
    from app.sync_apply import RETURNED
    rows = mk([("set", "employees", EMP, "full_name", "A", "B"),
               ("set", "employees", EMP, "basic_salary", "1", "2")])
    p = plan(rows, role="assistant_manager",
             values={("employees", EMP, "full_name"): "A"})
    assert p.status == RETURNED and p.warning["reason"] == "hidden_field"
