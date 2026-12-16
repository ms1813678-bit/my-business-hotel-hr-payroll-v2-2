from datetime import date, datetime, time, timezone
from zoneinfo import ZoneInfo
from decimal import Decimal

from sqlalchemy import text, BigInteger, Boolean, CheckConstraint, Date, DateTime, ForeignKey, ForeignKeyConstraint, Index, Integer, LargeBinary, Numeric, String, Text, Time, UniqueConstraint, event
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base
from app.payment_methods import METHOD_CHECK_SQL
from app.sync_uid_mixin import SyncUidMixin, sync_uid_constraints

# Single hotel deployment: all business timestamps are interpreted in Cairo
# local time (winter UTC+2, summer UTC+3), stored as absolute UTC instants.
CAIRO_TZ = ZoneInfo("Africa/Cairo")


def utcnow() -> datetime:
    """Current UTC instant, timezone-aware, safe for DateTime(timezone=True) columns."""
    return datetime.now(timezone.utc)


class Department(SyncUidMixin, Base):
    __tablename__ = "departments"
    __table_args__ = sync_uid_constraints("departments")
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    name_en: Mapped[str | None] = mapped_column(String(100))
    name_zh: Mapped[str | None] = mapped_column(String(100))
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    employees: Mapped[list["Employee"]] = relationship(back_populates="department")


class Branch(Base):
    __tablename__ = "branches"
    id: Mapped[int] = mapped_column(primary_key=True)
    department_id: Mapped[int] = mapped_column(ForeignKey("departments.id"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    name_en: Mapped[str | None] = mapped_column(String(100))
    name_zh: Mapped[str | None] = mapped_column(String(100))
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    department: Mapped[Department] = relationship()
    __table_args__ = (UniqueConstraint("department_id", "name"),)


class Employee(SyncUidMixin, Base):
    __tablename__ = "employees"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(20), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(200), index=True)
    national_id: Mapped[str | None] = mapped_column(String(20), unique=True)
    nationality: Mapped[str | None] = mapped_column(String(10), default="egyptian")
    passport_number: Mapped[str | None] = mapped_column(String(20), unique=True)
    phone: Mapped[str | None] = mapped_column(String(30))
    address: Mapped[str | None] = mapped_column(Text)
    photo_path: Mapped[str | None] = mapped_column(String(255))
    fingerprint_id: Mapped[str | None] = mapped_column(String(50), unique=True)
    department_id: Mapped[int] = mapped_column(ForeignKey("departments.id"))
    branch_id: Mapped[int | None] = mapped_column(ForeignKey("branches.id"))
    full_name_latin: Mapped[str | None] = mapped_column(String(200))
    position: Mapped[str] = mapped_column(String(120))
    position_en: Mapped[str | None] = mapped_column(String(120))
    position_zh: Mapped[str | None] = mapped_column(String(120))
    hire_date: Mapped[date] = mapped_column(Date)
    # Leave foundation: unknown values stay NULL, never inferred from identifiers.
    birth_date: Mapped[date | None] = mapped_column(Date)
    prior_insurance_years: Mapped[Decimal | None] = mapped_column(Numeric(8, 4))
    # Date HR entered the whole insurance years above; the years then grow by one per completed year (Mo, 30 Nov 2026 12:45:45 AM).
    insurance_years_entered_on: Mapped[date | None] = mapped_column(Date)
    # Service completed outside the hotel before hiring, as HR records it. Whole years plus the
    # date they were recorded; NULL means none recorded and changes no calculation. Since the 9 Dec 2026 decision
    # it does NOT count towards the ten years that qualify for the 30-day tier: those are the hotel's own completed
    # years only, and service elsewhere enters through prior_insurance_years and nothing else.
    previous_service_years: Mapped[int | None] = mapped_column(Integer)
    # Documentation only, on purpose: the years above are the whole number HR enters, and the hotel's own service
    # counter grows by itself from the hire date. This date is never added to that counter, counted from, or used to
    # grow the previous years, so a reader must not treat it as a missing calculation.
    previous_service_as_of: Mapped[date | None] = mapped_column(Date)
    # Recorded facts only, and no longer part of any calculation: the 45 days for the disability
    # category and the seven days for hazardous or remote work are removed from this version. The columns stay so
    # nothing recorded on the file is lost, and the employee form no longer asks for them.
    disability_category: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    hazardous_work: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    __table_args__ = (
        CheckConstraint("prior_insurance_years IS NULL OR prior_insurance_years >= 0",
                        name="ck_employee_prior_insurance_nonnegative"),
        CheckConstraint("previous_service_years IS NULL OR previous_service_years >= 0",
                        name="ck_employee_previous_service_nonnegative"),
        # A basic salary below zero is not a record of anything: it makes every rate built on it negative
        # (MOD-1, review 9 Dec 2026). The form and the import already refuse it; the table now refuses it too.
        CheckConstraint("basic_salary >= 0", name="ck_employee_basic"),
        *sync_uid_constraints("employees"),
    )
    probation_start_date: Mapped[date | None] = mapped_column(Date)
    probation_end_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), default="active")
    basic_salary: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    daily_hours: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    department: Mapped[Department] = relationship(back_populates="employees")

  
class ShiftPattern(Base):
    __tablename__ = "shift_patterns"
    __table_args__ = (
        UniqueConstraint("department_id", "code", name="uq_shift_patterns_department_code"),
        CheckConstraint(
            "match_window_minutes IS NULL OR match_window_minutes >= 0",
            name="ck_shift_patterns_match_window_nonnegative",
        ),
        CheckConstraint(
            "match_before_minutes BETWEEN 0 AND 120",
            name="ck_shift_patterns_match_before_range",
        ),
        CheckConstraint(
            "match_after_minutes BETWEEN 0 AND 120",
            name="ck_shift_patterns_match_after_range",
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    department_id: Mapped[int] = mapped_column(ForeignKey("departments.id"), index=True)
    code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(100))
    start_time: Mapped[time] = mapped_column(Time)
    end_time: Mapped[time] = mapped_column(Time)
    # Legacy symmetric margin retained for migration compatibility; new matching uses the separate bounds.
    match_window_minutes: Mapped[int | None] = mapped_column(Integer)
    match_before_minutes: Mapped[int | None] = mapped_column(Integer)
    match_after_minutes: Mapped[int | None] = mapped_column(Integer)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class SecurityShiftAssignment(Base):
    __tablename__ = "security_shift_assignments"
    __table_args__ = (
        UniqueConstraint("employee_id", "work_date", name="uq_security_shift_employee_date"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    work_date: Mapped[date] = mapped_column(Date, index=True)
    shift_pattern_id: Mapped[int] = mapped_column(ForeignKey("shift_patterns.id"))
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class EmployeeCodeCounter(Base):
    __tablename__ = "employee_code_counters"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_employee_code_counter_singleton"),
        CheckConstraint("last_number >= 0", name="ck_employee_code_counter_nonnegative"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    last_number: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class EmployeeServicePeriod(Base):
    __tablename__ = "employee_service_periods"
    __table_args__ = (
        CheckConstraint(
            "end_date IS NULL OR end_date >= start_date",
            name="ck_employee_service_period_dates",
        ),
        Index(
            "uq_employee_one_open_service_period", "employee_id", unique=True,
            postgresql_where=(__import__("sqlalchemy").text("end_date IS NULL")),
            sqlite_where=(__import__("sqlalchemy").text("end_date IS NULL")),
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date | None] = mapped_column(Date)
    start_reason: Mapped[str] = mapped_column(Text, default="Initial employment")
    end_reason: Mapped[str | None] = mapped_column(Text)


class EmployeeChange(Base):
    __tablename__ = "employee_changes"
    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    field_name: Mapped[str] = mapped_column(String(80))
    old_value: Mapped[str | None] = mapped_column(Text)
    new_value: Mapped[str | None] = mapped_column(Text)
    effective_date: Mapped[date] = mapped_column(Date)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    reason: Mapped[str] = mapped_column(Text)


class SalaryChangeNotice(SyncUidMixin, Base):
    """One salary edit and the notice for the other manager (Mo, 30 Nov 2026, option 1; migration 0103).

    The HR manager or the finance manager edits a salary and it applies at once; this row is the notice for the other one.
    A finance DEVICE creates it with status 'pending' (the salary on main changes only when main applies the record, then
    main answers with status 'applied', old_salary and the stamped actor). Seen marks are local to each database."""

    __tablename__ = "salary_change_notices"
    __table_args__ = (
        CheckConstraint("new_salary >= 0", name="ck_salary_change_notices_new_salary"),
        CheckConstraint("actor_role IN ('system_admin','finance')", name="ck_salary_change_notices_actor_role"),
        CheckConstraint("status IN ('pending','applied')", name="ck_salary_change_notices_status"),
        CheckConstraint("length(trim(reason)) > 0", name="ck_salary_change_notices_reason"),
        *sync_uid_constraints("salary_change_notices"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id", ondelete="RESTRICT"), nullable=False, index=True)
    old_salary: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    new_salary: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    effective_date: Mapped[date] = mapped_column(Date, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    actor_role: Mapped[str] = mapped_column(String(30), default="system_admin", nullable=False)
    actor_label: Mapped[str | None] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(10), default="applied", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    hr_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    hr_seen_by: Mapped[str | None] = mapped_column(String(80))
    finance_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finance_seen_by: Mapped[str | None] = mapped_column(String(80))


class EmployeeDataChangeRequest(Base):
    __tablename__ = "employee_data_change_requests"
    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    field_name: Mapped[str] = mapped_column(String(40))
    requested_value: Mapped[str] = mapped_column(Text)
    request_reason: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False)
    decision_reason: Mapped[str | None] = mapped_column(Text)
    effective_date: Mapped[date | None] = mapped_column(Date)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reviewed_by: Mapped[str | None] = mapped_column(String(80))


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    actor: Mapped[str] = mapped_column(String(80), default="system_admin")
    action: Mapped[str] = mapped_column(String(100), index=True)
    entity_type: Mapped[str] = mapped_column(String(80))
    entity_id: Mapped[str] = mapped_column(String(80))
    old_value: Mapped[str | None] = mapped_column(Text)
    new_value: Mapped[str | None] = mapped_column(Text)
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

class SyncChangeLog(Base):
    """Append-only field-level change log for sync (migration 0084). Written by app/sync_change_log.py only."""

    __tablename__ = "sync_change_log"
    __table_args__ = (
        UniqueConstraint("origin_device_id", "origin_counter", name="uq_sync_change_log_device_counter"),
        UniqueConstraint("main_seq", name="uq_sync_change_log_main_seq"),
        UniqueConstraint("row_hash", name="uq_sync_change_log_row_hash"),
        CheckConstraint("origin_counter >= 1", name="ck_sync_change_log_counter"),
        CheckConstraint("main_seq IS NULL OR main_seq >= 1", name="ck_sync_change_log_main_seq"),
        CheckConstraint("op IN ('set','create','delete')", name="ck_sync_change_log_op"),
        CheckConstraint("uid ~ '^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$'", name="ck_sync_change_log_uid_v4").ddl_if(dialect="postgresql"),
        CheckConstraint("(op = 'set') = (field <> '*')", name="ck_sync_change_log_marker_field"),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    origin_device_id: Mapped[str] = mapped_column(String(64))
    origin_counter: Mapped[int] = mapped_column(BigInteger)
    main_seq: Mapped[int | None] = mapped_column(BigInteger)
    restore_epoch: Mapped[str | None] = mapped_column(String(128))
    op: Mapped[str] = mapped_column(String(10))
    entity: Mapped[str] = mapped_column(String(40))
    uid: Mapped[str] = mapped_column(String(36))
    field: Mapped[str] = mapped_column(String(80))
    old_value: Mapped[str | None] = mapped_column(Text)
    new_value: Mapped[str | None] = mapped_column(Text)
    local_time: Mapped[str] = mapped_column(String(27))
    prev_hash: Mapped[str] = mapped_column(String(64))
    row_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SyncDeviceState(Base):
    """Instinct-device record of one paired sync device (sync item 6, part 1).

    One row per device. ``status`` is the revocation switch checked by the
    executor at session open and again before commit. Counters are the
    idempotency anchor: a retry never applies a counter twice.
    """

    __tablename__ = "sync_device_states"
    __table_args__ = (
        CheckConstraint("role IN ('system_admin', 'finance', 'assistant_manager')",
                        name="ck_sync_device_states_role"),
        CheckConstraint("status IN ('active', 'revoked')", name="ck_sync_device_states_status"),
        CheckConstraint("last_counter_received >= 0 AND last_main_seq_sent >= 0",
                        name="ck_sync_device_states_counters"),
    )
    device_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="active", nullable=False)
    paired_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_by: Mapped[str | None] = mapped_column(String(80))
    last_counter_received: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    # The highest main_seq the device has ACKNOWLEDGED: it asks for "since=N" only after applying N. (Python name changed
    # in stage 4a v2 from last_main_seq_sent; the database column keeps its old name, so there is no migration.)
    last_main_seq_acked: Mapped[int] = mapped_column("last_main_seq_sent", BigInteger, default=0, nullable=False)
    last_received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Stage 3 (writer default): sha256 hex of the device token. The token itself is shown once at pairing, never stored.
    credential_hash: Mapped[str | None] = mapped_column(String(64))
    credential_issued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SyncConflict(Base):
    """One administrator-decision conflict (rules 3 and 4). Main device only.

    Both values are kept because this list exists to show them to the main
    administrator only; this table must never be exported to a device.
    UNIQUE(device_id, origin_counter) makes a decision applicable once.
    """

    __tablename__ = "sync_conflicts"
    __table_args__ = (
        UniqueConstraint("device_id", "origin_counter", name="uq_sync_conflicts_device_counter"),
        CheckConstraint(
            "reason IN ('same_field_changed', 'delete_against_edit', 'edit_on_deleted', 'create_on_deleted',"
            " 'unique_collision')",
            name="ck_sync_conflicts_reason"),
        CheckConstraint("status IN ('pending', 'accepted', 'rejected')", name="ck_sync_conflicts_status"),
        CheckConstraint("origin_counter >= 1", name="ck_sync_conflicts_counter"),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    device_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    origin_counter: Mapped[int] = mapped_column(BigInteger, nullable=False)
    entity: Mapped[str] = mapped_column(String(40), nullable=False)
    uid: Mapped[str] = mapped_column(String(36), nullable=False)
    field: Mapped[str] = mapped_column(String(80), nullable=False)
    reason: Mapped[str] = mapped_column(String(40), nullable=False)
    device_old_value: Mapped[str | None] = mapped_column(Text)
    device_new_value: Mapped[str | None] = mapped_column(Text)
    main_value: Mapped[str | None] = mapped_column(Text)
    # The device's full copy of the record, as JSON of encoded values, sent with the session. It is what an accepted
    # undelete rebuilds the record from: main deleted the row, so main has no values of its own to build it with
    # (decision (ج)). NULL means the device sent no snapshot, and the accept button stays closed.
    record_snapshot: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    decided_by: Mapped[str | None] = mapped_column(String(80))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SyncReturnedSession(Base):
    """A session returned by the planner (rule 6 as written in SYNC_DESIGN). Names only:
    the warning JSON must never contain a field value (plan v3, E5)."""

    __tablename__ = "sync_returned_sessions"
    __table_args__ = (
        UniqueConstraint("session_digest", name="uq_sync_returned_sessions_digest"),
        CheckConstraint("status IN ('returned', 'cleared', 'discarded')",
                        name="ck_sync_returned_sessions_status"),
        CheckConstraint("row_count >= 1", name="ck_sync_returned_sessions_rows"),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    device_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    session_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    row_count: Mapped[int] = mapped_column(Integer, nullable=False)
    warning_json: Mapped[str] = mapped_column(Text, nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="returned", nullable=False)
    cleared_by: Mapped[str | None] = mapped_column(String(80))
    cleared_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SyncIncompleteEmployee(Base):
    """An employee created on a device and not yet completed by the administrator on main (stage 4c, migration 0089).
    The row is the alert: open while completed_at is NULL."""

    __tablename__ = "sync_incomplete_employees"
    __table_args__ = (
        UniqueConstraint("employee_uid", name="uq_sync_incomplete_employees_uid"),
        CheckConstraint("(completed_at IS NULL) = (completed_by IS NULL)", name="ck_sync_incomplete_employees_done"),
        Index("ix_sync_incomplete_employees_open", "completed_at"),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    employee_uid: Mapped[str] = mapped_column(String(36), nullable=False)
    device_id: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_by: Mapped[str | None] = mapped_column(String(80))


class SyncPairingSlot(Base):
    """Stored pairing record for one pairing slot (item 6, pairing storage).

    Holds ONLY the sync_pairing.PairingRecord fields (salted scrypt hash,
    expiry, used flag, failure count, cost) serialized as JSON -- never the
    code itself. ``version`` is an optimistic-concurrency counter; the store
    additionally locks the row FOR UPDATE, as app/sync_pairing.py's
    CONCURRENCY duty requires. One row per slot; issuing a new code replaces
    the record, which invalidates every older code of the slot.
    """

    __tablename__ = "sync_pairing_slots"
    __table_args__ = (
        CheckConstraint("version >= 1", name="ck_sync_pairing_slots_version"),
        CheckConstraint("intended_role IN ('system_admin', 'finance', 'assistant_manager')",
                        name="ck_sync_pairing_slots_role"),
    )
    slot: Mapped[str] = mapped_column(String(64), primary_key=True)
    intended_role: Mapped[str] = mapped_column(String(20), nullable=False)
    record_json: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class AdminSession(Base):
    """Server-side record of one signed-in session so open sessions can be
    listed and individually terminated. The signed cookie carries this id;
    deleting the row ends the session. user_agent/ip_address are informational
    metadata from the request, not verified device identity."""

    __tablename__ = "admin_sessions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    admin_account_id: Mapped[int] = mapped_column(ForeignKey("admin_accounts.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    user_agent: Mapped[str | None] = mapped_column(String(300))
    ip_address: Mapped[str | None] = mapped_column(String(45))


class RecoveryCode(Base):
    """One-use forgotten-password recovery code for the system administrator.

    Only the Argon2 hash is stored; the readable code is shown to the owner
    exactly once at generation. Used or regenerated codes can never recover
    the account again."""

    __tablename__ = "recovery_codes"
    id: Mapped[int] = mapped_column(primary_key=True)
    admin_account_id: Mapped[int] = mapped_column(ForeignKey("admin_accounts.id"), nullable=False)
    code_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    # Keyed HMAC of the normalized code for O(1) lookup: recovery finds the
    # one candidate row without verifying every hash, keeping failure timing
    # identical for unknown users and wrong codes (one verify either way).
    code_lookup: Mapped[str | None] = mapped_column(String(64), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


@event.listens_for(AuditLog, "before_update")
def prevent_audit_log_update(mapper, connection, target):
    raise ValueError("Audit log records are immutable.")


@event.listens_for(AuditLog, "before_delete")
def prevent_audit_log_deletion(mapper, connection, target):
    raise ValueError("Audit log records cannot be deleted.")


ACCOUNT_ROLES = ("system_admin", "finance", "assistant_manager")


class AdminAccount(Base):
    """A named login account. Exactly one historical row existed (the HR
    manager / system administrator); named assistant-manager and finance
    accounts were added later. Accounts are never deleted (audit history
    depends on the actor name); they are deactivated instead, and at least
    one active system administrator must always remain."""

    __tablename__ = "admin_accounts"
    __table_args__ = (
        CheckConstraint(
            "role IN ('system_admin', 'finance', 'assistant_manager')",
            name="ck_admin_accounts_role",
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    singleton_key: Mapped[int] = mapped_column(Integer, default=1, server_default="1", nullable=False)
    username: Mapped[str] = mapped_column(String(80), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    # Person's real name shown in audit and account lists (accounts are named
    # after their people per the owner's account policy).
    display_name: Mapped[str | None] = mapped_column(String(120))
    role: Mapped[str] = mapped_column(String(20), default="system_admin", server_default="system_admin", nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    session_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    # Set when a backup restore resurrects this account from archive time
    # (deleted after the backup, or absent from a fresh install's snapshot):
    # the account stays inactive until the system administrator issues a NEW
    # password through the audited reset flow, which also clears this flag.
    # Plain re-activation is refused so the archive-time password can never
    # authenticate again (owner-approved 2026-11-23).
    pending_credential_reset: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)


@event.listens_for(AdminAccount, "before_delete")
def prevent_admin_deletion(mapper, connection, target):
    raise ValueError("Accounts cannot be deleted; deactivate them instead.")


class AttendanceImportBatch(Base):
    """Immutable source-file receipt and processing state for monthly attendance imports."""
    __tablename__ = "attendance_import_batches"
    __table_args__ = (
        CheckConstraint(
            "source_type IN ('program_report', 'fingerprint')",
            name="ck_attendance_import_source_type",
        ),
        CheckConstraint(
            "status IN ('uploaded', 'parsed', 'needs_review', 'approved', 'rejected')",
            name="ck_attendance_import_status",
        ),
        CheckConstraint("period_end >= period_start", name="ck_attendance_import_period"),
        CheckConstraint("row_count >= 0 AND issue_count >= 0", name="ck_attendance_import_counts"),
        UniqueConstraint("source_type", "file_sha256", name="uq_attendance_import_source_hash"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    source_type: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    period_start: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    period_end: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    original_file_bytes: Mapped[bytes | None] = mapped_column(LargeBinary)
    uploaded_by: Mapped[str] = mapped_column(String(80), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="uploaded", nullable=False)
    row_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    issue_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    reviewed_by: Mapped[str | None] = mapped_column(String(80))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AttendancePunch(Base):
    """Parsed fingerprint event; raw source identity and cell text are retained for traceability."""
    __tablename__ = "attendance_punches"
    __table_args__ = (
        UniqueConstraint(
            "import_batch_id", "source_sheet", "source_row", "event_index",
            name="uq_attendance_punch_source_position",
        ),
        CheckConstraint("event_index >= 0", name="ck_attendance_punch_event_index"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    import_batch_id: Mapped[int] = mapped_column(
        ForeignKey("attendance_import_batches.id", ondelete="RESTRICT"), index=True
    )
    employee_id: Mapped[int | None] = mapped_column(
        ForeignKey("employees.id", ondelete="RESTRICT"), index=True
    )
    raw_employee_code: Mapped[str | None] = mapped_column(String(80))
    raw_employee_name: Mapped[str | None] = mapped_column(String(200))
    punch_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), index=True)
    raw_timestamp: Mapped[str] = mapped_column(String(120), nullable=False)
    event_type: Mapped[str | None] = mapped_column(String(40))
    source_sheet: Mapped[str] = mapped_column(String(120), nullable=False)
    source_row: Mapped[int] = mapped_column(Integer, nullable=False)
    event_index: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AttendanceMonth(Base):
    """Monthly attendance lifecycle; daily approvals alone never close a period."""
    __tablename__ = "attendance_months"
    __table_args__ = (
        CheckConstraint("period_end >= period_start", name="ck_attendance_month_period"),
        CheckConstraint(
            "status IN ('imported', 'under_review', 'approved')",
            name="ck_attendance_month_status",
        ),
        UniqueConstraint("period_start", "period_end", name="uq_attendance_month_period"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    period_start: Mapped[date] = mapped_column(Date, nullable=False)
    period_end: Mapped[date] = mapped_column(Date, nullable=False)
    program_import_batch_id: Mapped[int | None] = mapped_column(
        ForeignKey("attendance_import_batches.id", ondelete="RESTRICT")
    )
    fingerprint_import_batch_id: Mapped[int | None] = mapped_column(
        ForeignKey("attendance_import_batches.id", ondelete="RESTRICT")
    )
    status: Mapped[str] = mapped_column(String(24), default="imported", nullable=False)
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    reviewed_by: Mapped[str | None] = mapped_column(String(80))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_by: Mapped[str | None] = mapped_column(String(80))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approval_reason: Mapped[str | None] = mapped_column(Text)


class AttendanceDailyRecord(Base):
    """One employee/work-date reconciliation result, pending HR approval by default."""
    __tablename__ = "attendance_daily_records"
    __table_args__ = (
        UniqueConstraint("employee_id", "work_date", name="uq_attendance_daily_employee_date"),
        CheckConstraint(
            "status IN ('needs_review', 'ready_for_review', 'approved', 'rejected')",
            name="ck_attendance_daily_status",
        ),
        CheckConstraint(
            "scheduled_end_at IS NULL OR scheduled_start_at IS NULL "
            "OR scheduled_end_at > scheduled_start_at",
            name="ck_attendance_daily_schedule_order",
        ),
        CheckConstraint("worked_minutes IS NULL OR worked_minutes >= 0", name="ck_attendance_daily_worked_minutes"),
        CheckConstraint(
            "schedule_source IS NULL OR schedule_source IN ('schedule', 'inferred', 'schedule_off_conflict')",
            name="ck_attendance_daily_schedule_source",
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(
        ForeignKey("employees.id", ondelete="RESTRICT"), index=True
    )
    work_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    shift_pattern_id: Mapped[int | None] = mapped_column(ForeignKey("shift_patterns.id"))
    security_shift_assignment_id: Mapped[int | None] = mapped_column(
        ForeignKey("security_shift_assignments.id", ondelete="RESTRICT")
    )
    program_import_batch_id: Mapped[int | None] = mapped_column(
        ForeignKey("attendance_import_batches.id", ondelete="RESTRICT")
    )
    fingerprint_import_batch_id: Mapped[int | None] = mapped_column(
        ForeignKey("attendance_import_batches.id", ondelete="RESTRICT")
    )
    scheduled_start_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=False))
    scheduled_end_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=False))
    # Where that window came from. "schedule" is a shift a schedule assigned; "inferred" is a shift the punch
    # itself suggested; "schedule_off_conflict" is a day the schedule calls rest or leave that carries punches.
    # Payroll charges lateness only against "schedule" (Instinct, 10 Dec 2026). NULL on rows written before the
    # column existed, which keep the behaviour they were paid on.
    schedule_source: Mapped[str | None] = mapped_column(String(24))
    program_clock_in: Mapped[datetime | None] = mapped_column(DateTime(timezone=False))
    program_clock_out: Mapped[datetime | None] = mapped_column(DateTime(timezone=False))
    approved_clock_in: Mapped[datetime | None] = mapped_column(DateTime(timezone=False))
    approved_clock_out: Mapped[datetime | None] = mapped_column(DateTime(timezone=False))
    first_clock_in: Mapped[datetime | None] = mapped_column(DateTime(timezone=False))
    last_clock_out: Mapped[datetime | None] = mapped_column(DateTime(timezone=False))
    manual_clock_in: Mapped[datetime | None] = mapped_column(DateTime(timezone=False))
    manual_clock_out: Mapped[datetime | None] = mapped_column(DateTime(timezone=False))
    manual_entry_reason: Mapped[str | None] = mapped_column(Text)
    manual_entered_by: Mapped[str | None] = mapped_column(String(80))
    manual_entered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    worked_minutes: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(24), default="needs_review", nullable=False)
    review_notes: Mapped[str | None] = mapped_column(Text)
    approved_by: Mapped[str | None] = mapped_column(String(80))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AttendanceImportIssue(Base):
    """A source-row parsing or identity problem retained for explicit HR review."""
    __tablename__ = "attendance_import_issues"
    __table_args__ = (
        CheckConstraint("source_row >= 0", name="ck_attendance_import_issue_source_row"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    import_batch_id: Mapped[int] = mapped_column(
        ForeignKey("attendance_import_batches.id", ondelete="RESTRICT"), index=True
    )
    source_sheet: Mapped[str | None] = mapped_column(String(120))
    source_row: Mapped[int | None] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(String(100), nullable=False)
    raw_value: Mapped[str | None] = mapped_column(Text)
    details: Mapped[str | None] = mapped_column(Text)
    resolved_employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"))
    resolved_by: Mapped[str | None] = mapped_column(String(80))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)



class LeaveType(SyncUidMixin, Base):
    __tablename__ = "leave_types"
    __table_args__ = (
        UniqueConstraint("code", name="uq_leave_types_code"),
        CheckConstraint("length(trim(code)) > 0", name="ck_leave_types_code_nonempty"),
        *sync_uid_constraints("leave_types"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(40), nullable=False)
    name_ar: Mapped[str] = mapped_column(String(100), nullable=False)
    name_en: Mapped[str] = mapped_column(String(100), nullable=False)
    name_zh: Mapped[str | None] = mapped_column(String(100))
    is_paid: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    tracks_balance: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class LeaveRecord(SyncUidMixin, Base):
    __tablename__ = "leave_records"
    __table_args__ = (
        CheckConstraint("end_date >= start_date", name="ck_leave_records_date_range"),
        CheckConstraint("calendar_days >= 1", name="ck_leave_records_calendar_days"),
        CheckConstraint("charged_days > 0", name="ck_leave_records_charged_days"),
        CheckConstraint(
            "status IN ('draft', 'confirmed', 'cancelled')",
            name="ck_leave_records_status",
        ),
        *sync_uid_constraints("leave_records"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(
        ForeignKey("employees.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    leave_type_id: Mapped[int] = mapped_column(
        ForeignKey("leave_types.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    start_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    end_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    calendar_days: Mapped[int] = mapped_column(Integer, nullable=False)
    charged_days: Mapped[Decimal] = mapped_column(Numeric(), nullable=False)
    # An entry about a month whose payroll is closed moves to the current open month and says here which month it was
    # really about - the same column the advances and staff actions already carry. A field, not a phrase in the reason,
    # so it can be filtered and shown (Mo's rule: such an entry is never refused or lost, 27 Nov 2026).
    retroactive_for_month: Mapped[date | None] = mapped_column(Date)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    # NULL is unknown for legacy records; false is a deliberate declaration.
    certificate_attached: Mapped[bool | None] = mapped_column(Boolean)
    status: Mapped[str] = mapped_column(String(20), default="draft", nullable=False)
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    confirmed_by: Mapped[str | None] = mapped_column(String(80))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_by: Mapped[str | None] = mapped_column(String(80))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancellation_reason: Mapped[str | None] = mapped_column(Text)


class LeaveHoliday(Base):
    """HR-entered calendar facts; credits are posted separately and idempotently."""
    __tablename__ = "leave_holidays"
    __table_args__ = (CheckConstraint("length(trim(name)) > 0", name="ck_leave_holiday_name"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    holiday_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class LeaveRegisterEntry(Base):
    """Evidence-preserving day register. NULL is unknown, empty is explicit present.

    No attendance inference is made by this table. A write service must enforce
    service dates, precedence, operator authorization, month close and audit.
    """
    __tablename__ = "leave_register_entries"
    __table_args__ = (
        UniqueConstraint("employee_id", "work_date", name="uq_leave_register_employee_day"),
        CheckConstraint("code IS NULL OR code IN ('', 'U', 'A', 'S', 'H', 'W', '—')",
                        name="ck_leave_register_code"),
        CheckConstraint("length(trim(source)) > 0", name="ck_leave_register_source"),
        CheckConstraint("revision >= 1", name="ck_leave_register_revision"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id", ondelete="RESTRICT"), nullable=False, index=True)
    work_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    code: Mapped[str | None] = mapped_column(String(1))
    certificate_attached: Mapped[bool | None] = mapped_column(Boolean)
    notes: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(80), nullable=False)
    leave_record_id: Mapped[int | None] = mapped_column(ForeignKey("leave_records.id", ondelete="RESTRICT"))
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    recorded_by: Mapped[str] = mapped_column(String(80), nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class LeaveMonthNote(Base):
    __tablename__ = "leave_month_notes"
    __table_args__ = (
        UniqueConstraint("employee_id", "year", "month", name="uq_leave_month_note_employee_period"),
        CheckConstraint("month BETWEEN 1 AND 12", name="ck_leave_month_note_month"),
        CheckConstraint("year BETWEEN 1 AND 9999", name="ck_leave_month_note_year"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id", ondelete="RESTRICT"), nullable=False)
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    month: Mapped[int] = mapped_column(Integer, nullable=False)
    notes: Mapped[str] = mapped_column(Text, nullable=False)
    recorded_by: Mapped[str] = mapped_column(String(80), nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class EmployeeUnpaidAccrual(Base):
    """A recorded leave amount owed to an employee and not paid yet: information, never a calculation.

    queue item 5 (8 Dec 2026): it is a fact for the owner to decide on, shown in the year review as a
    «مستحق غير مصروف» line. Nothing pays it, nothing deducts it, and no balance, payroll run or clearance reads it
    as money: the row is written by hand and read as a note with numbers.
    """
    __tablename__ = "employee_unpaid_accruals"
    __table_args__ = (
        CheckConstraint("leave_year BETWEEN 1 AND 9999", name="ck_unpaid_accrual_year"),
        CheckConstraint("days_numerator > 0 AND days_denominator > 0", name="ck_unpaid_accrual_days_positive"),
        CheckConstraint("amount >= 0", name="ck_unpaid_accrual_amount_nonnegative"),
        CheckConstraint("length(trim(reason)) > 0", name="ck_unpaid_accrual_reason"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id", ondelete="RESTRICT"), nullable=False, index=True)
    leave_year: Mapped[int] = mapped_column(Integer, nullable=False)
    days_numerator: Mapped[int] = mapped_column(BigInteger, nullable=False)
    days_denominator: Mapped[int] = mapped_column(BigInteger, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    recorded_by: Mapped[str] = mapped_column(String(80), nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class LeaveMonthClose(Base):
    """Closure fact, never set merely because a calendar date arrived.

    Write workflow must verify the referenced host backup, authorize the actual
    operator, audit and serialize changes. No workflow is enabled by this model.
    """
    __tablename__ = "leave_month_close"
    __table_args__ = (
        UniqueConstraint("year", "month", name="uq_leave_close_period"),
        CheckConstraint("month BETWEEN 1 AND 12", name="ck_leave_close_month"),
        CheckConstraint("year BETWEEN 1 AND 9999", name="ck_leave_close_year"),
        CheckConstraint("length(trim(closed_by)) > 0", name="ck_leave_close_actor"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    month: Mapped[int] = mapped_column(Integer, nullable=False)
    backup_run_id: Mapped[int] = mapped_column(ForeignKey("backup_runs.id", ondelete="RESTRICT"), nullable=False)
    closed_by: Mapped[str] = mapped_column(String(80), nullable=False)
    closed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # Explicit policy snapshot/version for later previewed recalculation.
    policy_snapshot_json: Mapped[str] = mapped_column(Text, nullable=False)


def _manual_opening_identity_check():
    # Portable equivalent of migration 0068's anchored lowercase-hex regex.
    # SQLite metadata fixtures must retain the same strict identity shape.
    def is_hex(expression):
        remainder = expression
        for character in "0123456789abcdef":
            remainder = f"replace({remainder}, '{character}', '')"
        return f"length({expression}) = 64 AND {remainder} = ''"
    return (
        "transaction_type = 'opening' AND length(source_operation_key) = 81 "
        "AND substr(source_operation_key, 1, 15) = 'manual_opening:' "
        "AND substr(source_operation_key, 80, 1) = ':' "
        "AND substr(source_operation_key, 81, 1) IN ('A','W','H') AND "
        + is_hex("substr(source_operation_key, 16, 64)") + " AND "
        + is_hex("source_digest")
        + " AND earning_year IS NULL AND released_on IS NULL"
    )


class LeaveBalanceTransaction(Base):
    __tablename__ = "leave_balance_transactions"
    __table_args__ = (
        UniqueConstraint("source_operation_key", name="uq_leave_ledger_source_operation"),
        CheckConstraint(
            # A day of leave belongs to an earning year, so a request that crosses the year boundary writes one row per
            # year. Those two types carry an earning year with no source identity, because they are the hotel's own
            # money movement, not an imported row. Every other type keeps the full identity requirement below, so the
            # provenance guarantee on imported and carried rows is unchanged.
            "((transaction_type IN ('leave_use', 'leave_reversal')) "
            "AND source_operation_key IS NULL AND source_digest IS NULL AND released_on IS NULL "
            "AND (earning_year IS NULL OR earning_year BETWEEN 1 AND 9999)) OR "
            "(source_operation_key IS NULL AND source_digest IS NULL AND earning_year IS NULL AND released_on IS NULL) OR "
            "(source_operation_key IS NOT NULL AND length(trim(source_operation_key)) > 0 "
            "AND source_digest IS NOT NULL AND length(source_digest) = 64 "
            "AND earning_year IS NOT NULL AND earning_year BETWEEN 1 AND 9999 AND released_on IS NOT NULL) OR "
            "COALESCE((" + _manual_opening_identity_check() + "), false)",
            name="ck_leave_ledger_source_identity"),
        CheckConstraint(
            "transaction_type IN ('opening', 'adjustment', 'leave_use', 'leave_reversal')",
            name="ck_leave_balance_transaction_type",
        ),
        CheckConstraint("days_delta <> 0", name="ck_leave_balance_transaction_nonzero"),
        CheckConstraint(
            "(days_delta IS NOT NULL AND exact_numerator IS NULL AND exact_denominator IS NULL) OR "
            "(days_delta IS NULL AND exact_numerator IS NOT NULL AND exact_denominator IS NOT NULL "
            "AND exact_numerator <> 0 AND exact_denominator > 1 "
            "AND exact_numerator = trunc(exact_numerator) AND exact_denominator = trunc(exact_denominator) "
            "AND length(exact_numerator::text) <= 32 AND length(exact_denominator::text) <= 32 "
            "AND exact_numerator::text NOT IN ('NaN','Infinity','-Infinity') "
            "AND exact_denominator::text NOT IN ('NaN','Infinity','-Infinity') "
            "AND gcd(exact_numerator, exact_denominator) = 1)",
            name="ck_leave_ledger_exact_amount").ddl_if(dialect="postgresql"),
        # One row per request per type per earning year. A request that crosses the year boundary writes a row for
        # each year, and a row with no earning year (every imported, carried or opening row) keeps its own key through
        # coalesce, exactly as the plain two-column unique did. Postgres only: SQLite never showed
        # the old constraint blocking the second row, which is why the first version of this fix passed its tests.
        Index(
            "uq_leave_balance_transaction_record_year",
            "leave_record_id", "transaction_type", text("coalesce(earning_year, 0)"),
            unique=True,
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(
        ForeignKey("employees.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    leave_type_id: Mapped[int] = mapped_column(
        ForeignKey("leave_types.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    leave_record_id: Mapped[int | None] = mapped_column(
        ForeignKey("leave_records.id", ondelete="RESTRICT"), index=True
    )
    transaction_type: Mapped[str] = mapped_column(String(24), nullable=False)
    days_delta: Mapped[Decimal | None] = mapped_column(Numeric(), nullable=True)
    exact_numerator: Mapped[Decimal | None] = mapped_column(Numeric(), nullable=True)
    exact_denominator: Mapped[Decimal | None] = mapped_column(Numeric(), nullable=True)

    @property
    def exact_days(self):
        from app.leave_exact_amount import ledger_amount
        return ledger_amount(self)

    @property
    def display_days(self):
        from app.leave_exact_amount import display_days
        return display_days(self.exact_days)

    source_operation_key: Mapped[str | None] = mapped_column(String(160))
    source_digest: Mapped[str | None] = mapped_column(String(64))
    earning_year: Mapped[int | None] = mapped_column(Integer)
    released_on: Mapped[date | None] = mapped_column(Date)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AdvancePolicyChange(Base):
    __tablename__ = 'advance_policy_changes'
    __table_args__ = (
        CheckConstraint('ordinary_percent > 0 AND ordinary_percent <= exceptional_percent AND exceptional_percent <= 100', name='ck_advance_policy_percent'),
        CheckConstraint('length(trim(reason)) > 0', name='ck_advance_policy_reason'),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    ordinary_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    exceptional_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    previous_ordinary: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    previous_exceptional: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    changed_by: Mapped[str] = mapped_column(String(80), nullable=False)
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)


class AdvanceRequest(Base):
    __tablename__ = "advance_requests"
    __table_args__ = (
        CheckConstraint("advance_type IN ('regular', 'installment')", name="ck_advance_requests_type"),
        CheckConstraint("amount > 0", name="ck_advance_requests_amount_positive"),
        CheckConstraint("ordinary_percent_snapshot > 0 AND ordinary_percent_snapshot <= exceptional_percent_snapshot AND exceptional_percent_snapshot <= 100", name="ck_advance_request_policy_percent"),
        CheckConstraint("salary_basis > 0", name="ck_advance_requests_salary_positive"),
        CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'paid', 'deducted')",
            name="ck_advance_requests_status",
        ),
        CheckConstraint(
            "cap_exception = false OR (cap_exception_reason IS NOT NULL AND length(trim(cap_exception_reason)) >= 3 "
            "AND cap_exception_by IS NOT NULL AND cap_exception_at IS NOT NULL AND cap_exception_over IS NOT NULL "
            "AND cap_exception_over > 0 AND advance_type = 'regular')",
            name="ck_advance_requests_cap_exception",
        ),
        CheckConstraint(
            "window_exception = false OR (window_exception_reason IS NOT NULL AND length(trim(window_exception_reason)) >= 3 "
            "AND window_exception_by IS NOT NULL AND window_exception_at IS NOT NULL)",
            name="ck_advance_requests_window_exception",
        ),
        Index("ix_advance_requests_payroll_run_id", "payroll_run_id"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(
        ForeignKey("employees.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    request_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    payroll_month: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    advance_type: Mapped[str] = mapped_column(String(20), default="regular", nullable=False)
    salary_basis: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False)
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    approved_by: Mapped[str | None] = mapped_column(String(80))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rejected_by: Mapped[str | None] = mapped_column(String(80))
    rejected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rejection_reason: Mapped[str | None] = mapped_column(Text)
    paid_by: Mapped[str | None] = mapped_column(String(80))
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    paid_date: Mapped[date | None] = mapped_column(Date)
    retroactive_for_month: Mapped[date | None] = mapped_column(Date)
    late_payment_reason: Mapped[str | None] = mapped_column(Text)
    deducted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    payroll_run_id: Mapped[int | None] = mapped_column(ForeignKey("payroll_runs.id", ondelete="RESTRICT"))
    ordinary_percent_snapshot: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False, default=25, server_default='25')
    exceptional_percent_snapshot: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False, default=100, server_default='100')
    # Cap exception (upper limit 100% of the cap basis is Mo's decision, 5 Dec 2026, raised from 50%; WRITER DEFAULTS, still open for Mo: covers this one advance only, no second approver, the part above
    # the cap is kept for reports. The reason is mandatory and only the HR manager and finance manager may set it.
    cap_exception: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    cap_exception_reason: Mapped[str | None] = mapped_column(Text)
    cap_exception_by: Mapped[str | None] = mapped_column(String(80))
    cap_exception_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cap_exception_over: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    # Window exception (item 4, letter j): Mo's request of 28 Nov 2026 20:11:44 ("اضيف للسلفة لو هعمل استثناء للقاعدة اللي هي من 15 لـ22",
    # read in meaning): the 15-22 request window stays the rule, and an exception to it exists. The mandatory written
    # reason mirrors the cap-exception decision (29 Nov 2026 00:44:47); the roles that may grant it are an OPEN QUESTION to Mo (sent
    # 30 Nov 2026 16:58), so the set is parameterised in advance_workflow.WINDOW_EXCEPTION_ROLES.
    window_exception: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    window_exception_reason: Mapped[str | None] = mapped_column(Text)
    window_exception_by: Mapped[str | None] = mapped_column(String(80))
    window_exception_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

class AdvanceInstallment(Base):
    """Immutable repayment schedule entry consumed by exactly one payroll run at a time."""
    __tablename__ = "advance_installments"
    __table_args__ = (
        UniqueConstraint("advance_request_id", "installment_number", name="uq_advance_installments_number"),
        UniqueConstraint("advance_request_id", "payroll_month", name="uq_advance_installments_payroll_month"),
        CheckConstraint("installment_number >= 1", name="ck_advance_installments_number"),
        CheckConstraint("amount > 0", name="ck_advance_installments_amount"),
        CheckConstraint("status IN ('scheduled', 'applied', 'reversed', 'cancelled')", name="ck_advance_installments_status"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    advance_request_id: Mapped[int] = mapped_column(ForeignKey("advance_requests.id", ondelete="RESTRICT"), nullable=False, index=True)
    installment_number: Mapped[int] = mapped_column(Integer, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    payroll_month: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    scheduled_payment_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="scheduled", nullable=False)
    applied_payroll_run_id: Mapped[int | None] = mapped_column(ForeignKey("payroll_runs.id", ondelete="RESTRICT"), index=True)
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reversal_reference: Mapped[str | None] = mapped_column(String(200))
    reversed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True,))

class StaffAction(Base):
    __tablename__ = "staff_actions"
    __table_args__ = (
        CheckConstraint("kind IN ('sanction', 'reward')", name="ck_staff_actions_kind"),
        CheckConstraint("amount IS NULL OR amount > 0", name="ck_staff_actions_amount_positive"),
        CheckConstraint(
            "status IN ('draft', 'approved', 'cancelled')",
            name="ck_staff_actions_status",
        ),
        CheckConstraint(
            "acknowledgement_status IN ('pending', 'viewed', 'declined')",
            name="ck_staff_actions_ack_status",
        ),
        CheckConstraint(
            "retroactive_for_month IS NULL OR is_financial = TRUE",
            name="ck_staff_actions_retroactive_month",
        ),
        CheckConstraint(
            "(is_financial = TRUE AND amount IS NOT NULL AND payroll_month IS NOT NULL) "
            "OR (is_financial = FALSE AND amount IS NULL AND payroll_month IS NULL)",
            name="ck_staff_actions_financial_fields",
        ),
        Index("ix_staff_actions_payroll_run_id", "payroll_run_id"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(
        ForeignKey("employees.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(40), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    is_financial: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    payroll_month: Mapped[date | None] = mapped_column(Date, index=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="draft", nullable=False)
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    approved_by: Mapped[str | None] = mapped_column(String(80))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_by: Mapped[str | None] = mapped_column(String(80))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancellation_reason: Mapped[str | None] = mapped_column(Text)
    acknowledgement_status: Mapped[str] = mapped_column(
        String(20), default="pending", nullable=False
    )
    acknowledgement_recorded_by: Mapped[str | None] = mapped_column(String(80))
    acknowledgement_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    acknowledgement_note: Mapped[str | None] = mapped_column(Text)
    payroll_applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    payroll_run_id: Mapped[int | None] = mapped_column(ForeignKey("payroll_runs.id", ondelete="RESTRICT"))
    retroactive_for_month: Mapped[date | None] = mapped_column(Date)
    # An entry whose money moved into a recorded debt is settled by that debt, not deducted from a pay: the ledger
    # says so here and names the debt, so it never reads as an entry that simply vanished (review D10, 9 Dec 2026).
    settled_by_debt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # How much of this entry's amount a debt holds. A debt can cover part of an entry; that part is money the
    # employee no longer owes on the entry, and it is recorded here instead of being rounded away (review D11,
    # 9 Dec 2026). The entry counts as settled only when this equals its amount.
    settled_by_debt_amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    debt_id: Mapped[int | None] = mapped_column(ForeignKey("employee_debts.id", ondelete="RESTRICT"))


class AttendanceExcelOnly(Base):
    """Employee whose attendance comes from the department Excel only (HR choice, 2 Dec 2026 18:14 and 18:17).

    Fingerprint input is not used for this person: no lateness, early-leave or fingerprint deduction, a P day in the
    department file needs no punch, and a day with no Excel entry goes to HR review. Set by the HR manager or the
    assistant manager (app/attendance_excel_only.py).
    """
    __tablename__ = "attendance_excel_only"
    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id", ondelete="RESTRICT"), unique=True)
    set_by: Mapped[str] = mapped_column(String(80), nullable=False)
    set_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    reason: Mapped[str | None] = mapped_column(Text)
    # The day the flag took effect and the day it was cleared (ATT-1, 9 Dec 2026): a month reads the flag in force in
    # it, so a flag set now cannot rewrite how an earlier month priced, and clearing keeps the history instead of
    # deleting it. Migration 0137 adds both and backfills the effective day from set_at.
    effective_from: Mapped[date | None] = mapped_column(Date)
    cleared_on: Mapped[date | None] = mapped_column(Date)


class LatenessWaiver(Base):
    """HR cancels the lateness and early-leave deduction of one day, or of a whole month (Mo, 2 Dec 2026 18:39).

    A waived day (or every day of a waived month) costs no money, but still counts toward the 9 counter, the
    warnings and the tolerated slots (money only). Reason required.
    """
    __tablename__ = "lateness_waivers"
    __table_args__ = (
        CheckConstraint("scope IN ('day', 'month')", name="ck_lateness_waiver_scope"),
        CheckConstraint("(scope = 'day' AND work_date IS NOT NULL) OR (scope = 'month' AND work_date IS NULL)",
                        name="ck_lateness_waiver_shape"),
        CheckConstraint("length(trim(reason)) > 0", name="ck_lateness_waiver_reason"),
        Index("uq_lateness_waiver_day", "employee_id", "work_date", unique=True,
              postgresql_where=text("scope = 'day'"), sqlite_where=text("scope = 'day'")),
        Index("uq_lateness_waiver_month", "employee_id", "month_start", unique=True,
              postgresql_where=text("scope = 'month'"), sqlite_where=text("scope = 'month'")),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id", ondelete="RESTRICT"), index=True)
    scope: Mapped[str] = mapped_column(String(10), nullable=False)
    work_date: Mapped[date | None] = mapped_column(Date)
    month_start: Mapped[date] = mapped_column(Date, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    waived_by: Mapped[str] = mapped_column(String(80), nullable=False)
    waived_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class LatenessPermission(Base):
    """HR-assigned lateness permission (P15 or P120) covering one late arrival or early leave.

    Assigned by the HR manager or the assistant manager (2 Dec 2026). One P15 and one P120 per employee and
    calendar month, never on the same day; enforced in app/lateness_permission_service.py.
    """
    __tablename__ = "lateness_permissions"
    __table_args__ = (
        UniqueConstraint("employee_id", "work_date", "kind", name="uq_lateness_permission_day_kind"),
        UniqueConstraint("employee_id", "work_date", name="uq_lateness_permission_one_per_day"),
        UniqueConstraint("employee_id", "month_start", "code", name="uq_lateness_permission_month_code"),
        CheckConstraint("kind IN ('late', 'early')", name="ck_lateness_permission_kind"),
        CheckConstraint("code IN ('P15', 'P120')", name="ck_lateness_permission_code"),
        CheckConstraint("code <> 'P15' OR kind = 'late'", name="ck_lateness_permission_p15_arrival"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id", ondelete="RESTRICT"), index=True)
    work_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    month_start: Mapped[date] = mapped_column(Date, nullable=False)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    code: Mapped[str] = mapped_column(String(10), nullable=False)
    assigned_by: Mapped[str] = mapped_column(String(80), nullable=False)
    assigned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    reason: Mapped[str | None] = mapped_column(Text)


class RefundedAbsenceDay(Base):
    """An absence day already paid back by a refund by date. One row per employee and day, so a day cannot be refunded twice."""
    __tablename__ = "refunded_absence_days"
    __table_args__ = (UniqueConstraint("employee_id", "work_date", name="uq_refunded_absence_day"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id", ondelete="RESTRICT"), index=True)
    work_date: Mapped[date] = mapped_column(Date, nullable=False)
    staff_action_id: Mapped[int] = mapped_column(ForeignKey("staff_actions.id", ondelete="RESTRICT"), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AbsenceDayWeight(Base):
    """Deduction weight of one absence day (U in the day register): 1 by default, 2 when HR raises it.

    Absence itself always comes from fingerprint and attendance files (the U register entry); a row here only
    changes the weight of a day that is already a recorded absence. Set by the HR manager or assistant manager.
    """
    __tablename__ = "absence_day_weights"
    __table_args__ = (
        UniqueConstraint("employee_id", "work_date", name="uq_absence_day_weight_day"),
        CheckConstraint("weight = 2", name="ck_absence_day_weight_value"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id", ondelete="RESTRICT"), index=True)
    work_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    weight: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    set_by: Mapped[str] = mapped_column(String(80), nullable=False)
    set_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    reason: Mapped[str | None] = mapped_column(Text)


class PayrollRun(Base):
    __tablename__ = "payroll_runs"
    __table_args__ = (
        # A cancelled run must not hold its month: the unique constraint alone made a cancelled November impossible to
        # rebuild, which is the whole reason cancelling exists (10 Dec 2026).
        Index("uq_payroll_runs_period_start", "period_start", unique=True,
              postgresql_where=text("status != 'cancelled'"), sqlite_where=text("status != 'cancelled'")),
        CheckConstraint("period_end >= period_start", name="ck_payroll_runs_period"),
        CheckConstraint(
            "status IN ('draft', 'approved', 'closed', 'reopened', 'cancelled')",
            name="ck_payroll_runs_status",
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    period_start: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    period_end: Mapped[date] = mapped_column(Date, nullable=False)
    pay_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="draft", nullable=False)
    overtime_daily_required: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    approved_by: Mapped[str | None] = mapped_column(String(80))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_by: Mapped[str | None] = mapped_column(String(80))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reopened_by: Mapped[str | None] = mapped_column(String(80))
    reopened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reopen_reason: Mapped[str | None] = mapped_column(Text)
    # HR tells Finance the register is ready to print (Mo, voice note 1 Dec 2026 00:07).
    finance_ready_by: Mapped[str | None] = mapped_column(String(80))
    finance_ready_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The finance manager marks the signed register as approved/disbursed; payslip printing opens only then.
    register_approved_by: Mapped[str | None] = mapped_column(String(80))
    register_approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PayrollItem(Base):
    __tablename__ = "payroll_items"
    __table_args__ = (
        UniqueConstraint("payroll_run_id", "employee_id", name="uq_payroll_items_run_employee"),
        CheckConstraint("salary_basis >= 0", name="ck_payroll_items_salary_basis"),
        CheckConstraint("base_salary >= 0", name="ck_payroll_items_base_salary"),
        CheckConstraint("daily_hours > 0", name="ck_payroll_items_daily_hours"),
        CheckConstraint("overtime_hours >= 0", name="ck_payroll_items_overtime_hours"),
        CheckConstraint("absence_days >= 0", name="ck_payroll_items_absence_days"),
        CheckConstraint("late_minutes >= 0 AND early_minutes >= 0", name="ck_payroll_items_minutes"),
        CheckConstraint(
            "attendance_bonus >= 0 AND performance_bonus >= 0 AND occupancy_bonus >= 0 "
            "AND overtime_amount >= 0 AND other_bonus >= 0 AND absence_deduction >= 0 "
            "AND lateness_deduction >= 0 AND insurance_share >= 0 AND taxes >= 0 "
            "AND other_deductions >= 0 AND advance_deduction >= 0 "
            "AND staff_reward_amount >= 0 AND staff_sanction_amount >= 0 AND net_pay >= 0",
            name="ck_payroll_items_nonnegative_amounts",
        ),
        CheckConstraint("carried_in_deduction >= 0 AND carried_out_amount >= 0", name="ck_payroll_items_carry_nonnegative"),
        CheckConstraint(
            "overtime_divisor_hours IS NULL OR overtime_divisor_hours IN (8, 9)",
            name="ck_payroll_items_overtime_divisor",
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    payroll_run_id: Mapped[int] = mapped_column(
        ForeignKey("payroll_runs.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    employee_id: Mapped[int] = mapped_column(
        ForeignKey("employees.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    employee_code_snapshot: Mapped[str] = mapped_column(String(20), nullable=False)
    employee_name_snapshot: Mapped[str] = mapped_column(String(200), nullable=False)
    employee_name_latin_snapshot: Mapped[str | None] = mapped_column(String(200))
    department_name_snapshot: Mapped[str] = mapped_column(String(100), nullable=False)
    position_snapshot: Mapped[str] = mapped_column(String(120), nullable=False)
    department_name_en_snapshot: Mapped[str | None] = mapped_column(String(100))
    department_name_zh_snapshot: Mapped[str | None] = mapped_column(String(100))
    position_en_snapshot: Mapped[str | None] = mapped_column(String(120))
    position_zh_snapshot: Mapped[str | None] = mapped_column(String(120))
    salary_basis: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    base_salary: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    daily_hours: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False)
    attendance_bonus: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, nullable=False)
    performance_bonus: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, nullable=False)
    occupancy_bonus: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, nullable=False)
    overtime_hours: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=0, nullable=False)
    overtime_approved: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    overtime_approved_by: Mapped[str | None] = mapped_column(String(80))
    overtime_approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    overtime_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, nullable=False)
    overtime_daily_digest: Mapped[str | None] = mapped_column(String(64))
    overtime_daily_hours: Mapped[str | None] = mapped_column(Text)
    # The overtime divisor this item was priced with, taken from the department on the 1st when the item was
    # created. Payroll must not silently use a later-effective department for an earlier month (the rule
    # _employee_snapshot_on_date states): before this column, a mid-month transfer priced the whole month by
    # today's department while the payslip printed the department on the 1st. Null on items created before
    # this column existed; those fall back to the live department, which is what they were priced with.
    overtime_divisor_hours: Mapped[int | None] = mapped_column(Integer)
    other_bonus: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, nullable=False)
    absence_days: Mapped[Decimal] = mapped_column(Numeric(6, 2), default=0, nullable=False)
    # True once HR typed the absence days on this item: the weights in the day register never overwrite a typed
    # figure, exactly as lateness_manual protects a typed lateness deduction.
    absence_days_manual: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    absence_deduction: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, nullable=False)
    late_minutes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    early_minutes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    lateness_deduction: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, nullable=False)
    # True once HR typed the lateness deduction on this item: the lateness rules never overwrite a typed figure.
    lateness_manual: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    # HR's per-line decision on the deductions HR can change (Mo, 4 Dec 2026, mockup 1): a JSON map of
    # kind -> {status, reason, by, at}. A cancelled line keeps its amount here and leaves the total and net.
    deduction_decisions: Mapped[str | None] = mapped_column(Text)
    insurance_share: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, nullable=False)
    taxes: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, nullable=False)
    other_deductions: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, nullable=False)
    advance_deduction: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, nullable=False)
    staff_reward_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, nullable=False)
    staff_sanction_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, nullable=False)
    leave_cash_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, server_default='0', nullable=False)
    carried_in_deduction: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, server_default="0", nullable=False)
    carried_out_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, server_default="0", nullable=False)
    net_pay: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, nullable=False)
    absence_leave_reviewed: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    absence_leave_review_fingerprint: Mapped[str | None] = mapped_column(String(64))
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )

    allowances: Mapped[list['PayrollItemAllowance']] = relationship(back_populates='item', order_by='PayrollItemAllowance.id', lazy='selectin')


class PayrollItemDayRate(Base):
    """The rate in force on one day payroll charged the employee for, and how much of that day.

    A basic salary that changes inside the month has two daily prices, so a single stored salary_basis cannot
    reproduce the printed figure after a later raise. One row per charged day keeps the arithmetic reproducible
    and lets the employee be shown the day and its price.
    """

    __tablename__ = "payroll_item_day_rates"
    payroll_item_id: Mapped[int] = mapped_column(
        ForeignKey("payroll_items.id", ondelete="CASCADE"), primary_key=True
    )
    work_date: Mapped[date] = mapped_column(Date, primary_key=True)
    kind: Mapped[str] = mapped_column(String(20), primary_key=True)
    rate: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(10, 4), nullable=False)


class PayrollItemAllowance(Base):
    __tablename__ = "payroll_item_allowances"
    __table_args__ = (
        UniqueConstraint('payroll_item_id', 'kind', name='uq_payroll_allowance_kind'),
        CheckConstraint("kind IN ('housing','transport','meal','communication','job_nature','supervisory','cost_of_living','shift','uniform','other')", name='ck_payroll_allowance_kind'),
        CheckConstraint('amount >= 0 AND amount <= 9999999999.99', name='ck_payroll_allowance_amount'),
        CheckConstraint("kind <> 'other' OR length(trim(note)) > 0", name='ck_payroll_allowance_other_note'),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    payroll_item_id: Mapped[int] = mapped_column(ForeignKey('payroll_items.id', ondelete='RESTRICT'), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(30), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    note: Mapped[str] = mapped_column(String(200), nullable=False, default='')
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_by: Mapped[str] = mapped_column(String(80), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)
    item: Mapped['PayrollItem'] = relationship(back_populates='allowances')


class PayrollReviewFigure(Base):
    """The money figures the reviewer actually saw on the run screen, one row per item.

    Decision 11 refuses an approval that would change figures the reviewer looked at, so the comparison needs what was
    on the screen, not what can be inferred at approval time. Every recompute that saves figures for the reviewer also
    records them here; approval compares against the last recorded set (reviewer3 M4, and the rule of 8 Dec 2026
    that inference at approval is what got this wrong in the first place).
    """
    __tablename__ = "payroll_review_figures"
    __table_args__ = (
        UniqueConstraint('payroll_run_id', 'item_id', name='uq_payroll_review_figures_item'),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    payroll_run_id: Mapped[int] = mapped_column(ForeignKey('payroll_runs.id', ondelete='CASCADE'), nullable=False, index=True)
    item_id: Mapped[int] = mapped_column(ForeignKey('payroll_items.id', ondelete='CASCADE'), nullable=False, index=True)
    figures: Mapped[str] = mapped_column(Text, nullable=False)
    # The entries that already existed when the screen was recorded, as `sa:<id>` and `ai:<id>`. An approval refuses a
    # change caused by an entry that is not in this set, which is the rule of 8 Dec 2026 without comparing clocks:
    # the two sides of a clock comparison come from different columns and different drivers.
    seen_entries: Mapped[str] = mapped_column(Text, nullable=False, default='[]')
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class PayrollPayment(Base):
    __tablename__ = "payroll_payments"
    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_payroll_payments_amount_positive"),
        CheckConstraint(
            METHOD_CHECK_SQL,
            name="ck_payroll_payments_method",
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    payroll_item_id: Mapped[int] = mapped_column(
        ForeignKey("payroll_items.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    paid_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    method: Mapped[str] = mapped_column(String(20), nullable=False)
    reference: Mapped[str | None] = mapped_column(String(200))
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    superseded_by_payment_id: Mapped[int | None] = mapped_column(
        ForeignKey("payroll_payments.id", ondelete="RESTRICT")
    )
    correction_of_id: Mapped[int | None] = mapped_column(
        ForeignKey("payroll_payments.id", ondelete="RESTRICT")
    )
    correction_reason: Mapped[str | None] = mapped_column(String(300))

class SystemSetting(Base):
    __tablename__ = "system_settings"
    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    updated_by: Mapped[str] = mapped_column(String(80), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class BackupRun(Base):
    __tablename__ = "backup_runs"
    __table_args__ = (
        CheckConstraint(
            "backup_type IN ('daily', 'weekly', 'quarterly', 'manual', 'pre_restore')",
            name="ck_backup_runs_type",
        ),
        CheckConstraint(
            # 'deleted' is an archive the user confirmed removing: the run keeps its history and stops counting as a
            # restorable copy (Mo, 7 Dec 2026; nothing is deleted automatically).
            "status IN ('success', 'failed', 'deleted')",
            name="ck_backup_runs_status",
        ),
        CheckConstraint("size_bytes >= 0", name="ck_backup_runs_size"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    backup_type: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    archive_path: Mapped[str | None] = mapped_column(Text)
    sha256: Mapped[str | None] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    initiated_by: Mapped[str] = mapped_column(String(80), nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text)


class AICommandApproval(Base):
    __tablename__ = "ai_command_approvals"
    __table_args__ = (
        Index("ix_ai_command_approvals_status_expires_at", "status", "expires_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    actor: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    plan_json: Mapped[str] = mapped_column(Text, nullable=False)
    plan_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rejected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failure_reason: Mapped[str | None] = mapped_column(Text)


class AIConversationMessage(Base):
    __tablename__ = "ai_conversation_messages"
    __table_args__ = (
        Index("ix_ai_conversation_messages_actor_id", "actor", "id"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    actor: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    # Language the entry was generated in. Rows that predate this column are
    # "unknown": their origin language was never recorded, so nothing may
    # claim it. New writes pass the real UI language explicitly.
    language: Mapped[str] = mapped_column(String(8), nullable=False, server_default="unknown", default="unknown")
    # Who wrote an assistant answer: "system" (calculated by the database engines) or "model" (local model text).
    # NULL on user rows and on rows that predate this column: nothing may claim an origin for them.
    origin: Mapped[str | None] = mapped_column(String(10), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class ReportPreset(Base):
    """A saved report configuration (type, period, scope, selected fields)."""

    __tablename__ = "report_presets"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    config: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class LeaveRegisterReviewReceipt(Base):
    """Server-side short-lived reviewed preparation, consumed atomically with edit."""
    __tablename__ = "leave_register_review_receipts"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey("admin_accounts.id"), nullable=False)
    session_id: Mapped[str] = mapped_column(String(64), nullable=False)
    session_version: Mapped[int] = mapped_column(Integer, nullable=False)
    proposal_json: Mapped[str] = mapped_column(Text, nullable=False)
    snapshot_json: Mapped[str] = mapped_column(Text, nullable=False)
    source_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DepartmentWorkbookExport(Base):
    """Server-held identity/snapshot. Not a transferable authorization grant."""
    __tablename__ = 'department_workbook_exports'
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey('admin_accounts.id'), nullable=False)
    manifest_json: Mapped[str] = mapped_column(Text, nullable=False)
    manifest_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    source_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    restore_epoch: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    invalidated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DepartmentWorkbookPreparation(Base):
    """Clean returned evidence receipt only. No accepted/posting state implied."""
    __tablename__ = 'department_workbook_preparations'
    __table_args__ = (UniqueConstraint('export_id', 'return_sha256', name='uq_dept_workbook_preparation'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    export_id: Mapped[str] = mapped_column(ForeignKey('department_workbook_exports.id'), nullable=False)
    return_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    actor_id: Mapped[int] = mapped_column(ForeignKey('admin_accounts.id'), nullable=False)
    evidence_json: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_sha256: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class LeaveHistoricalEvidencePreparation(Base):
    """HR historical source proposal only. Never an accepted opening or grant."""
    __tablename__ = 'leave_historical_evidence_preparations'
    # Same exact source bytes may be re-prepared once per restore epoch; old epoch rows stay immutable.
    __table_args__ = (Index('uq_leave_historical_proposal_epoch', 'proposal_sha256', __import__('sqlalchemy').text("coalesce(restore_epoch, '')"), unique=True),)
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey('admin_accounts.id'), nullable=False)
    source_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    proposal_json: Mapped[str] = mapped_column(Text, nullable=False)
    proposal_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    restore_epoch: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class LeaveManualOpeningGroup(Base):
    """Explicit pending A/W/H selection, not accepted balances or a grant."""
    __tablename__ = 'leave_manual_opening_groups'
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey('admin_accounts.id'), nullable=False)
    annual_id: Mapped[str] = mapped_column(ForeignKey('leave_historical_evidence_preparations.id'), nullable=False)
    weekly_id: Mapped[str] = mapped_column(ForeignKey('leave_historical_evidence_preparations.id'), nullable=False)
    holiday_id: Mapped[str] = mapped_column(ForeignKey('leave_historical_evidence_preparations.id'), nullable=False)
    selection_sha256: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    restore_epoch: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class LeavePolicyVersion(Base):
    """Explicit immutable policy snapshot, never an automatic recalculation."""
    __tablename__ = 'leave_policy_versions'
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey('admin_accounts.id'), nullable=False)
    policy_json: Mapped[str] = mapped_column(Text, nullable=False)
    policy_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    restore_epoch: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # Tier changes apply from this leave year (Mo 28 Nov 18:32:42); NULL = no effective year. Migration 0094.
    effective_from_year: Mapped[int | None] = mapped_column(Integer)


class LeaveOpeningSelection(Base):
    """Audited confirmed source selection, not a ledger opening or cash grant."""
    __tablename__ = 'leave_opening_selections'
    __table_args__ = (UniqueConstraint('employee_id','revision',name='uq_leave_opening_selection_revision'),)
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey('employees.id'), nullable=False)
    group_id: Mapped[str] = mapped_column(ForeignKey('leave_manual_opening_groups.id'), nullable=False)
    policy_id: Mapped[str] = mapped_column(ForeignKey('leave_policy_versions.id'), nullable=False)
    previous_id: Mapped[str | None] = mapped_column(ForeignKey('leave_opening_selections.id'))
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    actor_id: Mapped[int] = mapped_column(ForeignKey('admin_accounts.id'), nullable=False)
    source_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    restore_epoch: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class DepartmentPreparationContract(Base):
    """Persist explicit confirmed export source inputs, not browser freshness."""
    __tablename__ = 'department_preparation_contracts'
    export_id: Mapped[str] = mapped_column(ForeignKey('department_workbook_exports.id'),primary_key=True)
    selection_json: Mapped[str] = mapped_column(Text,nullable=False)
    selection_sha256: Mapped[str] = mapped_column(String(64),nullable=False)


class DepartmentFingerprintPreparation(Base):
    """Original raw fingerprint and bounded comparison evidence, never registration."""
    __tablename__ = 'department_fingerprint_preparations'
    id: Mapped[str] = mapped_column(String(64),primary_key=True)
    return_id: Mapped[int] = mapped_column(ForeignKey('department_workbook_preparations.id'),nullable=False)
    actor_id: Mapped[int] = mapped_column(ForeignKey('admin_accounts.id'),nullable=False)
    fingerprint_bytes: Mapped[bytes] = mapped_column(LargeBinary,nullable=False)
    fingerprint_sha256: Mapped[str] = mapped_column(String(64),nullable=False)
    review_json: Mapped[str] = mapped_column(Text,nullable=False)
    review_sha256: Mapped[str] = mapped_column(String(64),nullable=False)
    restore_epoch: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),nullable=False)


class LeavePolicyEditDraft(Base):
    """Explicit server-held settings preview, not active policy/recalculation."""
    __tablename__='leave_policy_edit_drafts'
    id: Mapped[str]=mapped_column(String(64),primary_key=True)
    actor_id: Mapped[int]=mapped_column(ForeignKey('admin_accounts.id'),nullable=False)
    base_policy_id: Mapped[str]=mapped_column(ForeignKey('leave_policy_versions.id'),nullable=False)
    base_sha256: Mapped[str]=mapped_column(String(64),nullable=False)
    policy_json: Mapped[str]=mapped_column(Text,nullable=False)
    reason: Mapped[str]=mapped_column(Text,nullable=False)
    restore_epoch: Mapped[str | None]=mapped_column(Text)
    review_sha256: Mapped[str]=mapped_column(String(64),nullable=False)
    created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False)
    saved_policy_id: Mapped[str | None]=mapped_column(ForeignKey('leave_policy_versions.id'))
    effective_from_year: Mapped[int | None]=mapped_column(Integer)


class AttendanceEvidenceReviewReceipt(Base):
    """Pending source-bound review intent, not attendance/leave approval."""
    __tablename__='attendance_evidence_review_receipts'
    id: Mapped[str]=mapped_column(String(64),primary_key=True)
    actor_id: Mapped[int]=mapped_column(ForeignKey('admin_accounts.id'),nullable=False)
    session_id: Mapped[str]=mapped_column(String(128),nullable=False)
    session_version: Mapped[int]=mapped_column(Integer,nullable=False)
    restore_epoch: Mapped[str | None]=mapped_column(Text)
    comparison_id: Mapped[str]=mapped_column(ForeignKey('department_fingerprint_preparations.id'),nullable=False)
    employee_id: Mapped[int]=mapped_column(ForeignKey('employees.id'),nullable=False)
    work_date: Mapped[date]=mapped_column(Date,nullable=False)
    proposal_json: Mapped[str]=mapped_column(Text,nullable=False)
    evidence_json: Mapped[str]=mapped_column(Text,nullable=False)
    source_digest: Mapped[str]=mapped_column(String(64),nullable=False)
    request_digest: Mapped[str]=mapped_column(String(64),nullable=False)
    created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False)


class AttendanceEvidenceConsumption(Base):
    """Immutable receipt consumption link; attendance remains pending review."""
    __tablename__='attendance_evidence_consumptions'
    receipt_id: Mapped[str]=mapped_column(ForeignKey('attendance_evidence_review_receipts.id'),primary_key=True)
    attendance_id: Mapped[int]=mapped_column(ForeignKey('attendance_daily_records.id'),nullable=False,unique=True)
    attendance_digest: Mapped[str]=mapped_column(String(64),nullable=False)
    created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False)


class AttendanceEvidenceOccurrenceClaim(Base):
    """One original-byte occurrence cannot back two attendance registrations."""
    __tablename__='attendance_evidence_occurrence_claims'
    fingerprint_sha256: Mapped[str]=mapped_column(String(64),primary_key=True)
    ordinal: Mapped[int]=mapped_column(Integer,primary_key=True)
    receipt_id: Mapped[str]=mapped_column(ForeignKey('attendance_evidence_review_receipts.id'),nullable=False)


class LeaveSyntheticTransition(Base):
    """Local synthetic-only transition result, never a production authorization."""
    __tablename__ = 'leave_synthetic_transitions'
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    scope_key: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey('admin_accounts.id'), nullable=False)
    session_id: Mapped[str] = mapped_column(String(128), nullable=False)
    session_version: Mapped[int] = mapped_column(Integer, nullable=False)
    restore_epoch: Mapped[str | None] = mapped_column(Text)
    request_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    result_json: Mapped[str] = mapped_column(Text, nullable=False)
    post_reconciliation_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class LeaveSyntheticTransitionEntry(Base):
    __tablename__ = 'leave_synthetic_transition_entries'
    operation_id: Mapped[str] = mapped_column(ForeignKey('leave_synthetic_transitions.id'), primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey('employees.id'), primary_key=True)
    code: Mapped[str] = mapped_column(String(1), primary_key=True)
    ledger_id: Mapped[int | None] = mapped_column(ForeignKey('leave_balance_transactions.id'), unique=True)
    ledger_digest: Mapped[str | None] = mapped_column(String(64))


class LeaveSyntheticRegisterConsumption(Base):
    __tablename__='leave_synthetic_register_consumptions'
    id: Mapped[str]=mapped_column(String(64),primary_key=True)
    comparison_id: Mapped[str]=mapped_column(ForeignKey('department_fingerprint_preparations.id'),nullable=False)
    employee_id: Mapped[int]=mapped_column(ForeignKey('employees.id'),nullable=False)
    actor_id: Mapped[int]=mapped_column(ForeignKey('admin_accounts.id'),nullable=False)
    session_id: Mapped[str]=mapped_column(String(128),nullable=False)
    session_version: Mapped[int]=mapped_column(Integer,nullable=False)
    restore_epoch: Mapped[str | None]=mapped_column(Text)
    source_digest: Mapped[str]=mapped_column(String(64),nullable=False)
    result_json: Mapped[str]=mapped_column(Text,nullable=False)
    __table_args__=(UniqueConstraint('comparison_id','employee_id',name='uq_synthetic_register_comparison_employee'),)


class LeaveRegisterConsumption(Base):
    __tablename__='leave_register_consumptions'
    id: Mapped[str]=mapped_column(String(64),primary_key=True)
    comparison_id: Mapped[str]=mapped_column(ForeignKey('department_fingerprint_preparations.id'),nullable=False)
    employee_id: Mapped[int]=mapped_column(ForeignKey('employees.id'),nullable=False)
    actor_id: Mapped[int]=mapped_column(ForeignKey('admin_accounts.id'),nullable=False)
    session_id: Mapped[str]=mapped_column(String(128),nullable=False)
    session_version: Mapped[int]=mapped_column(Integer,nullable=False)
    restore_epoch: Mapped[str | None]=mapped_column(Text)
    source_digest: Mapped[str]=mapped_column(String(64),nullable=False)
    result_json: Mapped[str]=mapped_column(Text,nullable=False)
    __table_args__=(UniqueConstraint('comparison_id','employee_id',name='uq_register_comparison_employee'),)


class LeaveReconciliationReviewReceipt(Base):
    """Recorded operator assertions only; never verified facts or approval."""
    __tablename__='leave_reconciliation_review_receipts'
    id: Mapped[str]=mapped_column(String(64),primary_key=True)
    comparison_id: Mapped[str]=mapped_column(ForeignKey('department_fingerprint_preparations.id'),nullable=False)
    employee_id: Mapped[int]=mapped_column(ForeignKey('employees.id'),nullable=False)
    actor_id: Mapped[int]=mapped_column(ForeignKey('admin_accounts.id'),nullable=False)
    session_id: Mapped[str]=mapped_column(String(128),nullable=False)
    session_version: Mapped[int]=mapped_column(Integer,nullable=False)
    restore_epoch: Mapped[str | None]=mapped_column(Text)
    source_digest: Mapped[str]=mapped_column(String(64),nullable=False)
    decision_digest: Mapped[str]=mapped_column(String(64),nullable=False)
    assertions_json: Mapped[str]=mapped_column(Text,nullable=False)
    reason: Mapped[str]=mapped_column(Text,nullable=False)
    integrity_digest: Mapped[str]=mapped_column(String(64),nullable=False)
    created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False)


class LeaveReconciliationApproval(Base):
    """Immutable HR decision only, never a ledger or money instruction."""
    __tablename__='leave_reconciliation_approvals'
    id: Mapped[str]=mapped_column(String(64),primary_key=True)
    receipt_id: Mapped[str]=mapped_column(ForeignKey('leave_reconciliation_review_receipts.id'),nullable=False,unique=True)
    predecessor_id: Mapped[str | None]=mapped_column(ForeignKey('leave_reconciliation_approvals.id'),unique=True)
    scope_key: Mapped[str]=mapped_column(String(64),nullable=False,index=True)
    employee_id: Mapped[int]=mapped_column(ForeignKey('employees.id'),nullable=False)
    actor_id: Mapped[int]=mapped_column(ForeignKey('admin_accounts.id'),nullable=False)
    session_id: Mapped[str]=mapped_column(String(128),nullable=False)
    session_version: Mapped[int]=mapped_column(Integer,nullable=False)
    restore_epoch: Mapped[str | None]=mapped_column(Text)
    source_digest: Mapped[str]=mapped_column(String(64),nullable=False)
    decision_digest: Mapped[str]=mapped_column(String(64),nullable=False)
    comparison_digest: Mapped[str]=mapped_column(String(64),nullable=False)
    request_digest: Mapped[str]=mapped_column(String(64),nullable=False)
    reason: Mapped[str]=mapped_column(Text,nullable=False)
    integrity_digest: Mapped[str]=mapped_column(String(64),nullable=False)
    created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False)
    __table_args__=(Index('uq_reconciliation_approval_baseline','scope_key',unique=True,postgresql_where=__import__('sqlalchemy').text('predecessor_id IS NULL')),)


class OvertimeDayReviewReceipt(Base):
    """Source-bound manual day review, no monthly payroll approval by itself."""
    __tablename__ = 'overtime_day_review_receipts'
    __table_args__ = (UniqueConstraint('id','item_id','work_date',name='uq_ot_receipt_scope'),
        CheckConstraint('expires_at > created_at',name='ck_ot_receipt_expiry'))
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey('payroll_items.id'), nullable=False)
    work_date: Mapped[date] = mapped_column(Date, nullable=False)
    actor_id: Mapped[int] = mapped_column(ForeignKey('admin_accounts.id'), nullable=False)
    session_id: Mapped[str] = mapped_column(String(128), nullable=False)
    session_version: Mapped[int] = mapped_column(Integer, nullable=False)
    restore_epoch: Mapped[str | None] = mapped_column(Text)
    predecessor_id: Mapped[str | None] = mapped_column(ForeignKey('overtime_day_awards.receipt_id',use_alter=True,name='fk_ot_receipt_predecessor'))
    proposal_json: Mapped[str] = mapped_column(Text, nullable=False)
    source_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    integrity_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class OvertimeDayAward(Base):
    """Immutable confirmed daily award, not a paid or monthly-posted receipt."""
    __tablename__ = 'overtime_day_awards'
    __table_args__ = (UniqueConstraint('predecessor_id', name='uq_overtime_award_successor'),
        ForeignKeyConstraint(['receipt_id','item_id','work_date'],['overtime_day_review_receipts.id','overtime_day_review_receipts.item_id','overtime_day_review_receipts.work_date'],name='fk_ot_award_receipt_scope'),
        Index('uq_overtime_award_baseline', 'item_id', 'work_date', unique=True, postgresql_where=__import__('sqlalchemy').text('predecessor_id IS NULL')),
        CheckConstraint('manual_hours >= 0 AND (manual_hours > 0 OR predecessor_id IS NOT NULL) AND rate_divisor IN (8,9)', name='ck_overtime_award_values'))
    receipt_id: Mapped[str] = mapped_column(ForeignKey('overtime_day_review_receipts.id'), primary_key=True)
    predecessor_id: Mapped[str | None] = mapped_column(ForeignKey('overtime_day_awards.receipt_id'))
    item_id: Mapped[int] = mapped_column(ForeignKey('payroll_items.id'), nullable=False)
    work_date: Mapped[date] = mapped_column(Date, nullable=False)
    manual_hours: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False)
    rate_divisor: Mapped[int] = mapped_column(Integer, nullable=False)
    source_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    amount_unrounded: Mapped[str] = mapped_column(Text, nullable=False)
    confirmed_by: Mapped[int] = mapped_column(ForeignKey('admin_accounts.id'), nullable=False)
    confirmed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class EmployeeInsuranceEntry(Base):
    """Append-only HR snapshot of whole insurance years, the date entered and the birth date (main-only, never synced).

    kind 'baseline' copies the employee columns as they were before this history existed (no effective month); kind
    'entry' takes effect from `effective_month`, the first month with no earning receipt."""
    __tablename__ = 'employee_insurance_entries'
    __table_args__ = (
        CheckConstraint("kind IN ('baseline','entry')", name='ck_insurance_entry_kind'),
        CheckConstraint('whole_years IS NULL OR whole_years >= 0', name='ck_insurance_entry_years_nonnegative'),
        CheckConstraint("(kind = 'baseline' AND effective_month IS NULL) OR "
                        "(kind = 'entry' AND effective_month IS NOT NULL AND EXTRACT(DAY FROM effective_month) = 1)",
                        name='ck_insurance_entry_effective_month').ddl_if(dialect='postgresql'),
        CheckConstraint("kind = 'baseline' OR ((whole_years IS NULL) = (entered_on IS NULL) AND "
                        "(whole_years IS NULL OR whole_years = trunc(whole_years)))",
                        name='ck_insurance_entry_pair_and_whole').ddl_if(dialect='postgresql'),
        CheckConstraint("kind = 'baseline' OR btrim(reason) <> ''", name='ck_insurance_entry_reason').ddl_if(dialect='postgresql'),
        Index('ix_insurance_entries_employee', 'employee_id', 'effective_month', 'id'),
        Index('uq_insurance_entry_one_baseline', 'employee_id', unique=True, postgresql_where=text("kind = 'baseline'")),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey('employees.id', ondelete='RESTRICT'), nullable=False)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    whole_years: Mapped[Decimal | None] = mapped_column(Numeric(8, 4))
    entered_on: Mapped[date | None] = mapped_column(Date)
    birth_date: Mapped[date | None] = mapped_column(Date)
    effective_month: Mapped[date | None] = mapped_column(Date)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    recorded_by: Mapped[int | None] = mapped_column(ForeignKey('admin_accounts.id', ondelete='RESTRICT'))
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class LeaveMonthEarning(Base):
    __tablename__ = 'leave_month_earnings'
    __table_args__ = (
        UniqueConstraint('employee_id','month_start',name='uq_leave_month_earning_scope'),
        CheckConstraint("strftime('%d',month_start) = '01'",name='ck_leave_month_earning_first').ddl_if(dialect='sqlite'),
        CheckConstraint('EXTRACT(DAY FROM month_start) = 1',name='ck_leave_month_earning_first').ddl_if(dialect='postgresql'),
    )
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey('employees.id',ondelete='RESTRICT'),nullable=False)
    selection_id: Mapped[str] = mapped_column(ForeignKey('leave_opening_selections.id',ondelete='RESTRICT'),nullable=False)
    month_start: Mapped[date] = mapped_column(Date,nullable=False)
    actor_id: Mapped[int] = mapped_column(ForeignKey('admin_accounts.id',ondelete='RESTRICT'),nullable=False)
    session_id: Mapped[str] = mapped_column(String(128),nullable=False)
    session_version: Mapped[int] = mapped_column(Integer,nullable=False)
    restore_epoch: Mapped[str | None] = mapped_column(String(128))
    source_digest: Mapped[str] = mapped_column(String(64),nullable=False)
    request_digest: Mapped[str] = mapped_column(String(64),nullable=False)
    source_json: Mapped[str] = mapped_column(Text,nullable=False)
    result_json: Mapped[str] = mapped_column(Text,nullable=False)
    result_digest: Mapped[str] = mapped_column(String(64),nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=utcnow,nullable=False)


class LeaveCarryAllocation(Base):
    """Exact source-year allocation, no new credit for an existing carry."""
    __tablename__='leave_carry_allocations'
    __table_args__=(UniqueConstraint('employee_id','leave_type_id','source_year','sequence',name='uq_leave_carry_source_year_seq'),
        CheckConstraint('source_year BETWEEN 1 AND 9998',name='ck_leave_carry_scope'))
    id: Mapped[str]=mapped_column(String(64),primary_key=True)
    employee_id: Mapped[int]=mapped_column(ForeignKey('employees.id',ondelete='RESTRICT'),nullable=False)
    leave_type_id: Mapped[int]=mapped_column(ForeignKey('leave_types.id',ondelete='RESTRICT'),nullable=False)
    source_year: Mapped[int]=mapped_column(Integer,nullable=False)
    sequence: Mapped[int]=mapped_column(Integer,nullable=False,default=1,server_default='1')
    request_digest: Mapped[str]=mapped_column(String(64),nullable=False)
    source_digest: Mapped[str]=mapped_column(String(64),nullable=False)
    result_digest: Mapped[str]=mapped_column(String(64),nullable=False)
    request_json: Mapped[str]=mapped_column(Text,nullable=False)
    result_json: Mapped[str]=mapped_column(Text,nullable=False)
    created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),default=utcnow,nullable=False)


class LeaveYearAttribution(Base):
    __tablename__ = 'leave_year_attributions'
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    ledger_id: Mapped[int] = mapped_column(ForeignKey('leave_balance_transactions.id', ondelete='RESTRICT'), nullable=False, unique=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey('admin_accounts.id', ondelete='RESTRICT'), nullable=False)
    session_id: Mapped[str] = mapped_column(String(128), nullable=False)
    session_version: Mapped[int] = mapped_column(Integer, nullable=False)
    restore_epoch: Mapped[str | None] = mapped_column(String(128))
    source_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    request_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    result_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    request_json: Mapped[str] = mapped_column(Text, nullable=False)
    result_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)



class LeaveCashOut(Base):
    """Immutable explicit manual cash-out receipt: reviewed liability/record
    plus exactly one exact ledger debit. Never a payment; no paid state."""
    __tablename__ = 'leave_cash_outs'
    __table_args__ = (
        UniqueConstraint('ledger_id', name='uq_leave_cash_out_ledger'),
        CheckConstraint('cash_egp > 0', name='ck_leave_cash_out_amount_positive'),
        CheckConstraint('basic_salary >= 0 AND performance_bonus >= 0', name='ck_leave_cash_out_basis_nonnegative'),
    )
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey('employees.id', ondelete='RESTRICT'), nullable=False)
    leave_type_id: Mapped[int] = mapped_column(ForeignKey('leave_types.id', ondelete='RESTRICT'), nullable=False)
    payroll_item_id: Mapped[int] = mapped_column(ForeignKey('payroll_items.id', ondelete='RESTRICT'), nullable=False)
    payroll_run_id: Mapped[int] = mapped_column(ForeignKey('payroll_runs.id', ondelete='RESTRICT'), nullable=False)
    evaluated_on: Mapped[date] = mapped_column(Date, nullable=False)
    days_canonical: Mapped[str] = mapped_column(Text, nullable=False)
    daily_rate_canonical: Mapped[str] = mapped_column(Text, nullable=False)
    cash_exact_canonical: Mapped[str] = mapped_column(Text, nullable=False)
    cash_egp: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    basic_salary: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    performance_bonus: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    ledger_id: Mapped[int] = mapped_column(ForeignKey('leave_balance_transactions.id', ondelete='RESTRICT'), nullable=False)
    actor_id: Mapped[int] = mapped_column(ForeignKey('admin_accounts.id', ondelete='RESTRICT'), nullable=False)
    session_id: Mapped[str] = mapped_column(String(128), nullable=False)
    session_version: Mapped[int] = mapped_column(Integer, nullable=False)
    restore_epoch: Mapped[str | None] = mapped_column(String(128))
    source_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    request_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    source_json: Mapped[str] = mapped_column(Text, nullable=False)
    result_json: Mapped[str] = mapped_column(Text, nullable=False)
    result_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    # A cash-out that was recorded by mistake is reversed, never deleted: a counter credit puts the days back, and the
    # receipt keeps saying what it was and who cancelled it (10 Dec 2026). The receipt is immutable except for
    # these four columns, and the reversal row is the money.
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_by: Mapped[str | None] = mapped_column(String(80))
    cancellation_reason: Mapped[str | None] = mapped_column(Text)
    reversal_ledger_id: Mapped[int | None] = mapped_column(
        ForeignKey('leave_balance_transactions.id', ondelete='RESTRICT'))


class LeaveAnnualSettlement(Base):
    __tablename__ = 'leave_annual_settlements'
    __table_args__ = (UniqueConstraint('employee_id', 'leave_type_id', 'source_year', name='uq_annual_settlement_year'),)
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey('employees.id', ondelete='RESTRICT'), nullable=False)
    leave_type_id: Mapped[int] = mapped_column(ForeignKey('leave_types.id', ondelete='RESTRICT'), nullable=False)
    source_year: Mapped[int] = mapped_column(Integer, nullable=False)
    cash_out_id: Mapped[str | None] = mapped_column(ForeignKey('leave_cash_outs.id', ondelete='RESTRICT'))
    source_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    request_json: Mapped[str] = mapped_column(Text, nullable=False)
    request_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    result_json: Mapped[str] = mapped_column(Text, nullable=False)
    result_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class LeaveYearTransition(Base):
    __tablename__ = 'leave_year_transitions'
    __table_args__ = (UniqueConstraint('employee_id', 'source_year', name='uq_leave_year_transition_year'), CheckConstraint('target_year = source_year + 1 AND source_year >= 1 AND source_year <= 9998', name='ck_leave_year_transition_adjacent'))
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey('employees.id', ondelete='RESTRICT'), nullable=False)
    source_year: Mapped[int] = mapped_column(Integer, nullable=False)
    target_year: Mapped[int] = mapped_column(Integer, nullable=False)
    source_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    request_json: Mapped[str] = mapped_column(Text, nullable=False)
    request_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    result_json: Mapped[str] = mapped_column(Text, nullable=False)
    result_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class LeaveCarryConsumption(Base):
    __tablename__ = 'leave_carry_consumptions'
    __table_args__ = (CheckConstraint("grant_kind IN ('carry','annual')", name='ck_carry_consumption_kind'),)
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey('employees.id', ondelete='RESTRICT'), nullable=False)
    leave_type_id: Mapped[int] = mapped_column(ForeignKey('leave_types.id', ondelete='RESTRICT'), nullable=False)
    grant_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    grant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    usage_ledger_id: Mapped[int] = mapped_column(ForeignKey('leave_balance_transactions.id', ondelete='RESTRICT'), nullable=False)
    work_date: Mapped[date] = mapped_column(Date, nullable=False)
    quantity_canonical: Mapped[str] = mapped_column(Text, nullable=False)
    source_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    request_json: Mapped[str] = mapped_column(Text, nullable=False)
    request_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    result_json: Mapped[str] = mapped_column(Text, nullable=False)
    result_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class LeaveCarryExpiry(Base):
    __tablename__ = 'leave_carry_expiries'
    __table_args__ = (UniqueConstraint('grant_kind','grant_id',name='uq_carry_expiry_grant'),
        CheckConstraint("grant_kind IN ('carry','annual')",name='ck_carry_expiry_kind'))
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey('employees.id',ondelete='RESTRICT'),nullable=False)
    leave_type_id: Mapped[int] = mapped_column(ForeignKey('leave_types.id',ondelete='RESTRICT'),nullable=False)
    grant_kind: Mapped[str] = mapped_column(String(16),nullable=False)
    grant_id: Mapped[str] = mapped_column(String(64),nullable=False)
    ledger_id: Mapped[int] = mapped_column(ForeignKey('leave_balance_transactions.id',ondelete='RESTRICT'),nullable=False,unique=True)
    excluded_canonical: Mapped[str] = mapped_column(Text,nullable=False)
    source_digest: Mapped[str] = mapped_column(String(64),nullable=False)
    request_json: Mapped[str] = mapped_column(Text,nullable=False)
    request_digest: Mapped[str] = mapped_column(String(64),nullable=False)
    result_json: Mapped[str] = mapped_column(Text,nullable=False)
    result_digest: Mapped[str] = mapped_column(String(64),nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=utcnow,nullable=False)


class LeaveZeroDecision(Base):
    """HR chose zero (no carry, no cash) for a completed-year weekly-rest/holiday leftover.

    One immutable receipt per employee/type/source year, bound to the exact
    exclusion debit in the ledger. Never a netting, FIFO or expiry decision.
    """
    __tablename__ = 'leave_zero_decisions'
    __table_args__ = (UniqueConstraint('employee_id', 'leave_type_id', 'source_year', 'sequence', name='uq_leave_zero_source_year_seq'),
        CheckConstraint('source_year BETWEEN 1 AND 9998', name='ck_leave_zero_scope'))
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey('employees.id', ondelete='RESTRICT'), nullable=False)
    leave_type_id: Mapped[int] = mapped_column(ForeignKey('leave_types.id', ondelete='RESTRICT'), nullable=False)
    source_year: Mapped[int] = mapped_column(Integer, nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default='1')
    ledger_id: Mapped[int] = mapped_column(ForeignKey('leave_balance_transactions.id', ondelete='RESTRICT'), nullable=False, unique=True)
    request_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    source_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    result_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    request_json: Mapped[str] = mapped_column(Text, nullable=False)
    result_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class LeaveConsumptionReversal(Base):
    """Audited reversal of a posted carry or zero election (append-only; the original receipt stays)."""
    __tablename__ = 'leave_consumption_reversals'
    __table_args__ = (UniqueConstraint('kind', 'receipt_id', name='uq_leave_reversal_receipt'),
        CheckConstraint("kind IN ('carry','zero')", name='ck_leave_reversal_kind'))
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    receipt_id: Mapped[str] = mapped_column(String(64), nullable=False)
    employee_id: Mapped[int] = mapped_column(ForeignKey('employees.id', ondelete='RESTRICT'), nullable=False)
    leave_type_id: Mapped[int] = mapped_column(ForeignKey('leave_types.id', ondelete='RESTRICT'), nullable=False)
    source_year: Mapped[int] = mapped_column(Integer, nullable=False)
    amount_canonical: Mapped[str] = mapped_column(Text, nullable=False)
    reversal_ledger_id: Mapped[int | None] = mapped_column(ForeignKey('leave_balance_transactions.id', ondelete='RESTRICT'), unique=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    request_json: Mapped[str] = mapped_column(Text, nullable=False)
    request_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    result_json: Mapped[str] = mapped_column(Text, nullable=False)
    result_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    actor: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class LeaveMonthCorrection(Base):
    """Immutable receipt of one reviewed correction of a posted leave month: reversal rows plus
    replacement rows in the ledger; the original month receipt and its ledger rows are never edited."""
    __tablename__ = 'leave_month_corrections'
    __table_args__ = (UniqueConstraint('original_receipt_id', 'sequence', name='uq_leave_month_correction_seq'),
        CheckConstraint('sequence >= 1', name='ck_leave_month_correction_seq'))
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey('employees.id', ondelete='RESTRICT'), nullable=False)
    month_start: Mapped[date] = mapped_column(Date, nullable=False)
    original_receipt_id: Mapped[str] = mapped_column(String(64), nullable=False)  # no FK: keeps the receipt table's own TRUNCATE guard message
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    actor_id: Mapped[int] = mapped_column(ForeignKey('admin_accounts.id', ondelete='RESTRICT'), nullable=False)
    session_id: Mapped[str] = mapped_column(String(128), nullable=False)
    session_version: Mapped[int] = mapped_column(Integer, nullable=False)
    restore_epoch: Mapped[str | None] = mapped_column(String(128))
    source_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    request_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    plan_json: Mapped[str] = mapped_column(Text, nullable=False)
    result_json: Mapped[str] = mapped_column(Text, nullable=False)
    result_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class LeaveRecalcBatch(Base):
    """Immutable review batch of recomputed 2026 leave months (id = digest of its content). No balance effect by itself."""
    __tablename__ = 'leave_recalc_batches'
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    source_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey('admin_accounts.id', ondelete='RESTRICT'), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class LeaveRecalcItem(Base):
    """One employee-month of a review batch: the recorded value, the recomputed value and the tier change behind it."""
    __tablename__ = 'leave_recalc_items'
    __table_args__ = (UniqueConstraint('batch_id', 'employee_id', 'month_start', name='uq_leave_recalc_item'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    batch_id: Mapped[str] = mapped_column(ForeignKey('leave_recalc_batches.id', ondelete='RESTRICT'), nullable=False)
    employee_id: Mapped[int] = mapped_column(ForeignKey('employees.id', ondelete='RESTRICT'), nullable=False)
    month_start: Mapped[date] = mapped_column(Date, nullable=False)
    state: Mapped[str] = mapped_column(String(12), nullable=False)
    old_amount: Mapped[str | None] = mapped_column(String(64))
    new_amount: Mapped[str | None] = mapped_column(String(64))
    delta: Mapped[str | None] = mapped_column(String(64))
    switch_day: Mapped[int | None] = mapped_column(Integer)
    tier_from: Mapped[int | None] = mapped_column(Integer)
    tier_to: Mapped[int | None] = mapped_column(Integer)
    blocked_reason: Mapped[str | None] = mapped_column(String(40))
    item_digest: Mapped[str] = mapped_column(String(64), nullable=False)


class LeaveRecalcDecision(Base):
    """The HR manager's one decision on one item. Accepted items are applied through the month correction path."""
    __tablename__ = 'leave_recalc_decisions'
    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey('leave_recalc_items.id', ondelete='RESTRICT'), nullable=False, unique=True)
    decision: Mapped[str] = mapped_column(String(10), nullable=False)
    outcome: Mapped[str] = mapped_column(String(10), nullable=False)
    decided_by: Mapped[int] = mapped_column(ForeignKey('admin_accounts.id', ondelete='RESTRICT'), nullable=False)
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    operation_id: Mapped[str | None] = mapped_column(String(64))
    result_digest: Mapped[str | None] = mapped_column(String(64))
    error_code: Mapped[str | None] = mapped_column(String(40))


class EmployeeDebt(Base):
    """What a leaver still owes after all unpaid advance parts were deducted from his last payroll item (item 4).

    One debt per payroll item. The settlement of the employee stays open while status is 'open'. WRITER DEFAULT: no write-off."""
    __tablename__ = "employee_debts"
    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_employee_debts_amount"),
        CheckConstraint("status IN ('open', 'paid')", name="ck_employee_debts_status"),
        CheckConstraint("repayment_plan IS NULL OR repayment_plan IN ('cash_office', 'bank_transfer', 'deduct_later', 'other')",
                        name="ck_employee_debts_repayment_plan"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id", ondelete="RESTRICT"), nullable=False, index=True)
    payroll_item_id: Mapped[int] = mapped_column(ForeignKey("payroll_items.id", ondelete="RESTRICT"), nullable=False, unique=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    status: Mapped[str] = mapped_column(String(10), default="open", nullable=False)
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # How HR decided the employee will repay (Mo, 30 Nov 10:36 and 10:50). A plan, not a payment: it never changes the amount or status.
    repayment_plan: Mapped[str | None] = mapped_column(String(20))
    repayment_note: Mapped[str | None] = mapped_column(String(200))
    repayment_plan_by: Mapped[str | None] = mapped_column(String(80))
    repayment_plan_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class EmployeeDebtPayment(Base):
    __tablename__ = "employee_debt_payments"
    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_employee_debt_payments_amount"),
        CheckConstraint(METHOD_CHECK_SQL, name="ck_employee_debt_payments_method"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    debt_id: Mapped[int] = mapped_column(ForeignKey("employee_debts.id", ondelete="RESTRICT"), nullable=False, index=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    method: Mapped[str] = mapped_column(String(20), nullable=False)
    reference: Mapped[str | None] = mapped_column(String(200))
    recorded_by: Mapped[str] = mapped_column(String(80), nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    # A payment recorded by mistake is reversed, never deleted: the row keeps its amount and method, says who reversed
    # it and why, and stops counting towards what the debt has taken (10 Dec 2026).
    reversed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reversed_by: Mapped[str | None] = mapped_column(String(80))
    reversal_reason: Mapped[str | None] = mapped_column(String(300))


class SyncRefusedPush(Base):
    """A push refused after a restore (migration 0098). NAMES ONLY: there is no value column, so none can be stored."""

    __tablename__ = "sync_refused_pushes"
    __table_args__ = (
        UniqueConstraint("device_id", "reason", "device_epoch", "max_origin_counter", name="uq_sync_refused_pushes_retry"),
        # Migration 0149 widened this to any non-empty reason: a push refused for a rule the session broke has a reason
        # of its own, and the narrow list refused to store it (review, 16 Dec 2026).
        CheckConstraint("length(btrim(reason)) > 0", name="ck_sync_refused_pushes_reason"),
        CheckConstraint("status IN ('open', 'reviewed')", name="ck_sync_refused_pushes_status"),
        CheckConstraint("(status = 'open') = (reviewed_by IS NULL AND reviewed_at IS NULL)", name="ck_sync_refused_pushes_reviewed"),
        Index("ix_sync_refused_pushes_open", "status", "refused_at"),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    device_id: Mapped[str] = mapped_column(String(64), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    reason: Mapped[str] = mapped_column(String(64), nullable=False)
    device_epoch: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    main_epoch: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    max_origin_counter: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    row_count: Mapped[int] = mapped_column(Integer, nullable=False)
    refused_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="open")
    reviewed_by: Mapped[str | None] = mapped_column(String(80))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SyncRefusedPushRow(Base):
    __tablename__ = "sync_refused_push_rows"
    __table_args__ = (
        CheckConstraint("op IN ('set', 'create', 'delete')", name="ck_sync_refused_push_rows_op"),
        Index("ix_sync_refused_push_rows_push", "push_id"),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    push_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("sync_refused_pushes.id", ondelete="CASCADE"), nullable=False)
    origin_counter: Mapped[int] = mapped_column(BigInteger, nullable=False)
    entity: Mapped[str] = mapped_column(String(40), nullable=False)
    uid: Mapped[str] = mapped_column(String(36), nullable=False)
    field: Mapped[str] = mapped_column(String(80), nullable=False)
    op: Mapped[str] = mapped_column(String(10), nullable=False)


class ScheduleWeek(Base):
    __tablename__ = "schedule_weeks"
    __table_args__ = (
        UniqueConstraint("department_id", "week_start", name="uq_schedule_weeks_department_week"),
        # One export number, one week (SCH-1, 9 Dec 2026). The register hands the number out from a locked counter; this
        # constraint is the database's own refusal to let two weeks leave carrying the same number.
        UniqueConstraint("export_id", name="uq_schedule_weeks_export_id"),
        # The Saturday-only rule is enforced by migration 0122 (a CHECK there, since a create_all database is not
        # trusted anyway: see docs/TESTING.md). Keeping it out of the model keeps the metadata portable for the tests
        # that build it on SQLite, where extract(dow from ...) does not exist.
        CheckConstraint("status IN ('draft','returned','approved')", name="ck_schedule_weeks_status"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    department_id: Mapped[int] = mapped_column(ForeignKey("departments.id"), index=True)
    week_start: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), default="draft", nullable=False)
    export_id: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    created_by: Mapped[str | None] = mapped_column(String(80))


class ScheduleExportCounter(Base):
    """The register's export-number counter: one row, locked while a number is handed out (SCH-1, 9 Dec 2026).

    The number used to be `max(export_id) + 1` read with no lock, so two exports opened at the same moment could take
    the same number; a returned file then resolved to whichever row the database returned first, and a valid file was
    refused as another week's. The counter row is taken with SELECT ... FOR UPDATE, so the second export waits for the
    first to commit and takes the next number. Migration 0135 creates the table, seeds it from the register and adds the
    unique constraint on schedule_weeks.export_id.
    """

    __tablename__ = "schedule_export_counters"

    id: Mapped[int] = mapped_column(primary_key=True)
    last_export_id: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class ScheduleExportIssue(Base):
    """One row per export number a week was issued, so every printed workbook keeps naming its week (SCH-3 a).

    `schedule_weeks.export_id` carries one number per week and a re-export overwrote it, so a file printed before the
    re-export named a number nothing carried any more and the valid returned file was refused as `foreign_workbook`.
    A returned file resolves through this table; the register column stays as the last number issued, for display.
    Migration 0136 creates the table and seeds it from the register.
    """

    __tablename__ = "schedule_export_issues"
    __table_args__ = (
        UniqueConstraint("week_id", "export_id", name="uq_schedule_export_issues_week_export"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    week_id: Mapped[int] = mapped_column(ForeignKey("schedule_weeks.id", ondelete="CASCADE"), index=True)
    export_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class ScheduleCell(Base):
    __tablename__ = "schedule_cells"
    __table_args__ = (
        UniqueConstraint("week_id", "employee_id", "work_date", name="uq_schedule_cells_week_employee_date"),
        CheckConstraint("kind IN ('shift','off','leave')", name="ck_schedule_cells_kind"),
        CheckConstraint(
            "(kind = 'shift' AND shift_start IS NOT NULL AND leave_name IS NULL)"
            " OR (kind = 'leave' AND leave_name IS NOT NULL AND shift_start IS NULL)"
            " OR (kind = 'off' AND shift_start IS NULL AND leave_name IS NULL)",
            name="ck_schedule_cells_kind_fields",
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    week_id: Mapped[int] = mapped_column(ForeignKey("schedule_weeks.id", ondelete="CASCADE"), index=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    work_date: Mapped[date] = mapped_column(Date, index=True)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    shift_start: Mapped[time | None] = mapped_column(Time)
    leave_name: Mapped[str | None] = mapped_column(Text)


class OvertimeDivisorSetting(Base):
    """HR's list of the departments whose overtime rate divides by 9 hours (Mo, 5 Dec 2026).

    Mo's rule is one divisor for every case: 8 hours, and 9 for the maintenance department only. No row
    means HR has not chosen yet, and the departments whose name holds "صيانة" or "Maintenance" count.
    A saved row wins, even when its list is empty.
    """

    __tablename__ = "overtime_divisor_settings"

    id: Mapped[int] = mapped_column(primary_key=True)
    department_ids: Mapped[str] = mapped_column(Text, nullable=False, default="")
    saved_by: Mapped[str] = mapped_column(String(80), nullable=False)
    saved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    reason: Mapped[str | None] = mapped_column(Text)


class SystemPrincipal(Base):
    """A named, non-human identity a scheduled system action writes as.

    Days that have expired stop being balance when their window closes, so the exclusion is posted by
    the system rather than by whoever opens a screen. That write still needs an actor
    the audit can name. It is deliberately NOT an AdminAccount: admin_accounts carries a single-
    administrator constraint from the first migration, and a system action must never become a second
    full administrator or a way to sign in.

    The purpose is the single operation this identity may perform; it is not a role.
    """
    __tablename__ = 'system_principals'
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)
    purpose: Mapped[str] = mapped_column(String(80), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default='true')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc), nullable=False)


class LeaveCarryExpiryDue(Base):
    """A grant the automatic pass proved due for exclusion, waiting for HR's reviewed exclusion.

    the decision (9 Dec 2026): the automatic pass shows, it does not record. The carry window is HR's own decision
    for each employee, so the pass marks the grant and the day it became due, and the reviewed manual screen records
    the exclusion once. `due_on` is the first day after the grant's window closed.
    """
    __tablename__ = 'leave_carry_expiry_due'
    __table_args__ = (UniqueConstraint('grant_kind','grant_id',name='uq_carry_expiry_due_grant'),
        CheckConstraint("grant_kind IN ('carry','annual')",name='ck_carry_expiry_due_kind'))
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey('employees.id',ondelete='RESTRICT'),nullable=False)
    leave_type_id: Mapped[int] = mapped_column(ForeignKey('leave_types.id',ondelete='RESTRICT'),nullable=False)
    grant_kind: Mapped[str] = mapped_column(String(16),nullable=False)
    grant_id: Mapped[str] = mapped_column(String(64),nullable=False)
    due_on: Mapped[date] = mapped_column(Date,nullable=False)
    marked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=utcnow,nullable=False)


class SyncDeviceTombstone(Base):
    """A record main deleted, remembered on this device so a later row cannot bring it back.

    A delete travels as a marker row (`op='delete'`, `field='*'`) and the device removes the record. Without this table
    the record would come back the next time any device sent a field for it, because the apply side builds a record it
    does not hold from the rows it receives. The row is the device's memory of main's decision, not a business record.
    """
    __tablename__ = "sync_device_tombstones"
    __table_args__ = (UniqueConstraint("entity", "uid", name="uq_sync_device_tombstones_record"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    entity: Mapped[str] = mapped_column(String(40), nullable=False)
    uid: Mapped[str] = mapped_column(String(64), nullable=False)
    deleted_main_seq: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class PayrollCarryIn(Base):
    """An excess deduction carried from one month's item into the next, as its own record.

    The figure on the later item used to be a bare number with no origin, so cancelling the month it came from left it
    standing on the later month and nothing could tell an applied carry from one that had been released. Each carry now
    names the item it came from and the item it lands on, and keeps a state: a released carry never applies again
    (10 Dec 2026).
    """
    __tablename__ = "payroll_carry_ins"
    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_payroll_carry_ins_amount"),
        CheckConstraint("state IN ('applied', 'released')", name="ck_payroll_carry_ins_state"),
        UniqueConstraint("target_item_id", name="uq_payroll_carry_ins_target"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), nullable=False)
    source_item_id: Mapped[int] = mapped_column(ForeignKey("payroll_items.id"), nullable=False)
    target_item_id: Mapped[int] = mapped_column(ForeignKey("payroll_items.id"), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    state: Mapped[str] = mapped_column(String(16), default="applied", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    released_by: Mapped[str | None] = mapped_column(String(80))
    release_reason: Mapped[str | None] = mapped_column(Text)
