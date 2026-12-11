"""A backup file really opens, and a restore really brings the hotel's rows back.

Until now the backup cycle was not measured: `run_pg_acceptance.sh` never mentioned pg_dump or pg_restore, the only
round trip in the suite covered insurance entries, and the workflow and route tests wrote the bytes
`b"synthetic pg_dump archive"` where the archive goes, so their green said nothing about a file that opens
(Claude/ChatGPT review, 11 Dec 2026). The hotel's whole safety rests on this one cycle.

Runs on a disposable database, which `scripts/prepush_pg_run.py` and `scripts/run_pg_acceptance.sh` both provide. No
skip on a client-tool version: the tools are either the server's or the failure is loud.
"""
import hashlib
from calendar import monthrange
from datetime import date
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.backup_crypto import load_data_key, set_passphrase
from app.db import SessionLocal
from app.models import (
    AttendanceDailyRecord,
    AttendanceImportBatch,
    AttendanceMonth,
    AttendancePunch,
    Department,
    Employee,
    PayrollItem,
    PayrollRun,
)

PASSPHRASE = "synthetic-roundtrip-passphrase"
TABLES = ("employees", "payroll_runs", "payroll_items", "leave_records", "leave_balance_transactions",
          "attendance_months", "attendance_daily_records", "attendance_punches")


def _counts(db):
    return {table: db.scalar(text(f"select count(*) from {table}")) for table in TABLES}


def _payroll_total(db):
    return str(db.scalar(text("select coalesce(sum(net_pay), 0) from payroll_items")))


@pytest.fixture()
def populated(tmp_path, monkeypatch):
    from app import backup_workflow

    root = tmp_path / "backups"
    monkeypatch.setattr(backup_workflow, "default_backup_root", lambda: root)
    with SessionLocal() as db:
        # A previous run of this file may have left a passphrase behind: reuse it instead of failing on it.
        from app.backup_crypto import has_passphrase
        if not has_passphrase(db):
            set_passphrase(db, PASSPHRASE, actor="synthetic")
        else:
            set_passphrase(db, PASSPHRASE, actor="synthetic", current_passphrase=PASSPHRASE)
        # A restore in an earlier run can leave rows behind, so the fixture names its own rows.
        suffix = uuid4().hex[:8]
        department = Department(name=f"Synthetic roundtrip {suffix}", active=True)
        db.add(department)
        db.flush()
        # One run per period, so three employees share the month the way the hotel's payroll does.
        # A month of its own: a restore in an earlier run leaves its payroll run behind, and one run per period is the
        # database's own rule.
        month_start = date(2030 + int(suffix[:2], 16) % 5, int(suffix[2:4], 16) % 12 + 1, 1)
        month_end = date(month_start.year, month_start.month, monthrange(month_start.year, month_start.month)[1])
        run = PayrollRun(period_start=month_start, period_end=month_end,
                         pay_date=month_end, status="draft", created_by="synthetic")
        db.add(run)
        db.flush()
        batch = AttendanceImportBatch(source_type="program_report", period_start=month_start, period_end=month_end,
                                      original_filename="synthetic.xlsx", file_sha256=hashlib.sha256(str(month_start).encode()).hexdigest(),
                                      uploaded_by="synthetic")
        db.add(batch)
        db.flush()
        db.add(AttendanceMonth(period_start=month_start, period_end=month_end, status="imported",
                               program_import_batch_id=batch.id, fingerprint_import_batch_id=batch.id,
                               created_by="synthetic"))
        db.flush()
        for number in range(3):
            employee = Employee(code=f"SYN-RT-{suffix}-{number}", full_name=f"Synthetic {number}",
                                department_id=department.id, position="Synthetic", hire_date=date(2026, 1, 1),
                                status="active", basic_salary=Decimal(5000), daily_hours=Decimal(8))
            db.add(employee)
            db.flush()
            # Attendance is one of the three sources and the largest set of rows the hotel keeps, so the round trip
            # has to carry it too (Main, 11 Dec 2026).
            db.add(AttendanceDailyRecord(employee_id=employee.id, work_date=month_start, status="approved"))
            db.add(AttendancePunch(employee_id=employee.id, raw_timestamp=f"{month_start.isoformat()} 08:00",
                                   event_type="in", source_sheet="Synthetic", source_row=number + 1,
                                   event_index=0, import_batch_id=batch.id))
            db.add(PayrollItem(payroll_run_id=run.id, employee_id=employee.id,
                               employee_code_snapshot=employee.code, employee_name_snapshot=employee.full_name,
                               department_name_snapshot=department.name, position_snapshot="Synthetic",
                               salary_basis=Decimal(5000), base_salary=Decimal(5000), daily_hours=Decimal(8),
                               net_pay=Decimal(5000)))
        from app.backup_workflow import save_backup_root
        save_backup_root(db, str(root), actor="synthetic")
        db.commit()
    yield tmp_path


def test_the_archive_opens_and_the_restore_brings_every_row_back(populated):
    from app.backup_workflow import create_backup, restore_backup, verify_backup_archive

    with SessionLocal() as db:
        before = _counts(db)
        before_total = _payroll_total(db)
        assert before["payroll_items"] - 3 >= 0, before
        # The three attendance tables hold real rows before the backup, so the comparison below can fail.
        assert before["attendance_months"] >= 1 and before["attendance_daily_records"] >= 3, before
        assert before["attendance_punches"] >= 3, before
        run = create_backup(db, "manual", "synthetic")
        assert run.status == "success", run.error_message
        archive = Path(run.archive_path)
        digest = run.sha256
        data_key = load_data_key(db)
    assert archive.is_file() and archive.stat().st_size > 0

    # The file is a real archive this install can open, not bytes that merely exist.
    manifest = verify_backup_archive(archive, digest, data_key)
    assert manifest.get("format_version") == 1

    # Clear the attendance rows first: the counts below can then only match if the archive itself carried them, which
    # is what a restore of a lost month depends on.
    with SessionLocal() as db:
        db.execute(text("truncate attendance_punches, attendance_daily_records, attendance_months cascade"))
        db.commit()
        assert _counts(db)["attendance_punches"] == 0

    restore_backup(archive, digest, actor="synthetic", reason="synthetic round trip", passphrase=PASSPHRASE)

    with SessionLocal() as db:
        assert _counts(db) == before, "a table did not come back with the row count it was backed up with"
        assert _payroll_total(db) == before_total, "the payroll total changed across the round trip"


def test_a_corrupt_archive_is_refused_in_its_own_words(populated):
    from app.backup_workflow import create_backup, verify_backup_archive

    with SessionLocal() as db:
        run = create_backup(db, "manual", "synthetic")
        archive = Path(run.archive_path)
        digest = run.sha256
        data_key = load_data_key(db)
    # The same file opens before anything is done to it, so the refusals below are about the damage and the hash.
    assert verify_backup_archive(archive, digest, data_key).get("format_version") == 1
    broken = archive.with_name("broken.zip")
    broken.write_bytes(archive.read_bytes()[: 200])
    # The refusal says what happened and what to do, in words - not a bare library message and not only its type.
    with pytest.raises(ValueError) as damaged:
        verify_backup_archive(broken, None, data_key)
    assert str(damaged.value) == (
        "The selected backup file is damaged and cannot be opened; choose another backup and try again."
    ), str(damaged.value)
    with pytest.raises(ValueError) as mismatched:
        verify_backup_archive(archive, "0" * 64, data_key)
    assert str(mismatched.value) == "The backup archive hash does not match its saved record.", str(mismatched.value)
    with pytest.raises(FileNotFoundError) as missing:
        verify_backup_archive(archive.with_name("absent.zip"), None, data_key)
    assert str(missing.value) == "The selected backup file does not exist.", str(missing.value)
