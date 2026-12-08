"""Alembic chain 0080 -> 0081 -> 0082 -> 0083: single head, full downgrade to 0080 and back up, columns checked at every step."""
import os, subprocess, sys
from pathlib import Path
from uuid import uuid4
from sqlalchemy import create_engine, text
from app.db import engine
from tests.migration_head import HEAD

ROOT = Path(__file__).resolve().parents[1]


def alembic(env, *a):
    return subprocess.run([sys.executable, '-m', 'alembic', *a], cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)


def cols(c):
    return {r[0] for r in c.execute(text("SELECT column_name FROM information_schema.columns WHERE table_name='payroll_items'"))}


def table(c):
    return c.execute(text("SELECT count(*) FROM information_schema.tables WHERE table_name='leave_month_corrections'")).scalar_one()


def version(c):
    return c.execute(text('SELECT version_num FROM alembic_version')).scalar_one()


def test_chain_single_head_and_roundtrip_0083_0082_0081_0080():
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    scripts = ScriptDirectory.from_config(Config(str(ROOT / 'alembic.ini')))
    assert scripts.get_heads() == [HEAD]
    assert scripts.get_revision('0129_review_seen_entries').down_revision == '0128_review_figures'
    assert scripts.get_revision('0128_review_figures').down_revision == '0127_absence_days_manual'
    assert scripts.get_revision('0127_absence_days_manual').down_revision == '0126_backup_deleted_status'
    assert scripts.get_revision('0126_backup_deleted_status').down_revision == '0125_item_overtime_divisor'
    assert scripts.get_revision('0125_item_overtime_divisor').down_revision == '0124_overtime_divisor_depts'
    assert scripts.get_revision('0124_overtime_divisor_depts').down_revision == '0123_advance_exception_100'
    assert scripts.get_revision('0123_advance_exception_100').down_revision == '0122_schedule_weeks'
    assert scripts.get_revision('0122_schedule_weeks').down_revision == '0121_payroll_deduction_decisions'
    assert scripts.get_revision('0121_payroll_deduction_decisions').down_revision == '0120_payroll_lateness_manual'
    assert scripts.get_revision('0100_insurance_entries').down_revision == '0099_debt_repayment_plan'
    assert scripts.get_revision('0099_debt_repayment_plan').down_revision == '0098_sync_refused_pushes'
    assert scripts.get_revision('0098_sync_refused_pushes').down_revision == '0097_insurance_entered_on'
    assert scripts.get_revision('0097_insurance_entered_on').down_revision == '0096_leave_policy_year_2026'
    assert scripts.get_revision('0096_leave_policy_year_2026').down_revision == '0095_job_applications'
    assert scripts.get_revision('0095_job_applications').down_revision == '0094_leave_policy_effective_year'
    assert scripts.get_revision('0094_leave_policy_effective_year').down_revision == '0093_payment_methods_four'
    assert scripts.get_revision('0093_payment_methods_four').down_revision == '0092_employee_debts'
    assert scripts.get_revision('0092_employee_debts').down_revision == '0091_advance_cap_exception'
    assert scripts.get_revision('0091_advance_cap_exception').down_revision == '0090_sync_conflict_unique_reason'
    assert scripts.get_revision('0090_sync_conflict_unique_reason').down_revision == '0089_sync_incomplete_employees'
    assert scripts.get_revision('0089_sync_incomplete_employees').down_revision == '0088_sync_device_credentials'
    assert scripts.get_revision('0086_sync_executor_state').down_revision == '0085_late_entry_months'
    assert scripts.get_revision('0085_late_entry_months').down_revision == '0084_sync_change_log'
    assert scripts.get_revision('0084_sync_change_log').down_revision == '0083_leave_month_correction'
    chain = ['0083_leave_month_correction', '0082_payroll_carry_deduction', '0081_payroll_leave_cash_line', '0080_restore_epoch_rebind']
    for child, parent in zip(chain, chain[1:]):
        assert scripts.get_revision(child).down_revision == parent
    name = 'test_chain_' + uuid4().hex[:10]
    admin = create_engine(engine.url.set(database='postgres'), isolation_level='AUTOCOMMIT')
    try:
        with admin.connect() as c:
            c.execute(text(f'CREATE DATABASE "{name}"'))
        url = engine.url.set(database=name)
        env = {**os.environ, 'DATABASE_URL': url.render_as_string(hide_password=False)}
        eng = create_engine(url)

        def step(cmd, rev, ver, leave_cash, carry, corr):
            r = alembic(env, cmd, rev); assert r.returncode == 0, r.stdout + r.stderr
            with eng.connect() as c:
                got = cols(c)
                assert version(c) == ver
                assert ('leave_cash_amount' in got) is leave_cash
                assert ({'carried_in_deduction', 'carried_out_amount'} <= got) is carry
                assert bool(table(c)) is corr
        step('upgrade', 'head', HEAD, True, True, True)
        step('downgrade', chain[1], chain[1], True, True, False)
        step('downgrade', chain[2], chain[2], True, False, False)
        step('downgrade', chain[3], chain[3], False, False, False)
        step('upgrade', 'head', HEAD, True, True, True)
        eng.dispose()
    finally:
        with admin.connect() as c:
            c.execute(text('SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname=:n AND pid<>pg_backend_pid()'), dict(n=name))
            c.execute(text(f'DROP DATABASE IF EXISTS "{name}"'))
        admin.dispose()
