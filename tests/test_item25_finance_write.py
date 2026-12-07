"""Item 25: finance has the HR write set on the business screens; account management
(accounts, telegram credentials, backup passphrase/root, restore) and device pairing/enrollment
stay system-admin only (Main, 3 Dec 2026 20:08).
Headings say 'HR والحسابات / HR and Finance only / 仅限人力资源和财务' from one template constant."""
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.dependencies import require_staff_write, require_system_admin, require_payroll_access

ROOT = Path(__file__).resolve().parents[1]
ADMIN_ONLY_URLS = re.compile(r"/settings/accounts|/settings/telegram|/ai|/settings/backup|"
                             r"/sync/devices|/sync/pairing")  # pairing/enrollment is infrastructure, not a business screen


def _role(name):
    return SimpleNamespace(role=name)


def test_staff_write_bundle_accepts_hr_and_finance_only():
    dep = require_staff_write
    assert dep(_role("system_admin")).role == "system_admin"
    assert dep(_role("finance")).role == "finance"
    with pytest.raises(HTTPException):
        dep(_role("assistant_manager"))
    # old payroll name still resolves to the same bundle
    assert require_payroll_access is require_staff_write


def test_system_admin_bundle_refuses_finance():
    with pytest.raises(HTTPException):
        require_system_admin(_role("finance"))


def test_every_converted_gate_is_staff_write_and_keep_list_stays_admin_only():
    keep, converted = [], []
    for path in sorted((ROOT / "app").glob("*.py")):
        lines = path.read_text(encoding="utf-8").splitlines()
        for i, line in enumerate(lines):
            for gate, bucket in (("require_system_admin", keep), ("require_staff_write", converted)):
                if gate in line and "import" not in line and "Depends" in line:
                    url = ""
                    for j in range(i, -1, -1):
                        # Both quote styles: routes written with single quotes are read the same way, so a
                        # guard is never silently recorded as an empty URL.
                        m = re.search(r'''@\w+\.(?:get|post|put|delete|patch)\((["'])(.+?)\1''', lines[j])
                        if m:
                            url = m.group(2)
                            break
                    bucket.append(url)
    assert converted, "no converted gates found"
    assert all(not ADMIN_ONLY_URLS.search(u) for u in converted)
    # The three-source review stays HR only: the department file carries leave balances (Mo, 23 Nov 2026).
    # The department file's export, return and compare carry leave balances and stay with HR alone: the standing
    # decision register, docs/PROJECT_DECISIONS_NOTEBOOK_AR.md B6 (23 Nov 2026 11:52 PM), "department Excel files
    # that carry leave balances: the HR manager only"; the gate is app/write_guards.hr_write_guard, and
    # app/department_workbook_store._guard refuses finance there whatever the route dependency says.
    HR_ONLY_DEPARTMENT_FILES = ("/leave/departments/export", "/leave/departments/return",
                                "/leave/departments/compare")
    assert keep and all(ADMIN_ONLY_URLS.search(u) or u.startswith("/attendance/threeway-review")
                        or u.startswith(HR_ONLY_DEPARTMENT_FILES) for u in keep)
    # account management routes really are in the keep list
    assert any(u.startswith("/settings/accounts") for u in keep)


def test_headings_use_single_approved_suffix_and_no_hr_only_text_remains():
    for name, prefix in (("advances.html", "سلف الرواتب"), ("payroll.html", "إدارة الرواتب"), ("staff_actions.html", "الجزاءات والمكافآت")):
        t = (ROOT / "app/templates" / name).read_text(encoding="utf-8")
        assert "مسؤول الموارد البشرية فقط" not in t, name
        for frag in ("HR والحسابات", "HR and Finance only", "仅限人力资源和财务"):
            assert frag in t, (name, frag)
        assert t.count("request.state.language == 'en'") >= 1
    # the suffix comes from one conditional per heading, so each language page stays pure
    leave = (ROOT / "app/templates" / "leave.html").read_text(encoding="utf-8")
    assert "اطلاع فقط" not in leave
    # the finance role option no longer claims attendance is read-only
    accounts = (ROOT / "app/templates" / "accounts.html").read_text(encoding="utf-8")
    assert "الحضور قراءة فقط" not in accounts
    # help text for the role field matches the new split
    help_src = (ROOT / "app" / "help_texts.py").read_text(encoding="utf-8")
    assert "الحضور قراءة فقط" not in help_src
    assert "نفس صلاحيات مسؤول الموارد البشرية" in help_src
