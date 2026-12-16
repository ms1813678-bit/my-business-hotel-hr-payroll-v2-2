import os
from app.pay_basis_routes import pay_basis_router
from app.payroll_math import money
from app.audit_values import audit_change_text, audit_value
from app.attendance_reasons import REASONS, attendance_reason, is_reason_text, issue_reason, reason_for, reason_text
from app.employee_identifier_guard import fingerprint_clash
from app.attendance_aliases import StrongAliasClash, build_aliases
from app.leave_balance_explanation_routes import balance_explanation_router
from app.leave_policy_routes import policy_editor_router
from app.leave_policy_impact_routes import policy_impact_router
from app.department_workflow_routes import department_workflow_router
from app.leave_manual_opening_routes import manual_opening_router
from app.overtime_review_routes import overtime_preparation_router
from app.leave_workbench_routes import leave_workbench_router
import asyncio
import logging
import functools
import time
import hashlib
import hmac
import math
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from urllib.parse import urlencode, urlsplit
from uuid import uuid4
import re
import zlib
import secrets
import time as time_module

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
import jinja2
from fastapi.templating import Jinja2Templates
from app.print_layout import band_logo_url, print_logo_url
from sqlalchemy import case, delete, func, or_, select, update
from sqlalchemy.orm import Session
from sqlalchemy.exc import SQLAlchemyError
from PIL import Image, ImageOps, UnidentifiedImageError
from starlette.middleware.sessions import SessionMiddleware

from app.auth import authenticate, change_admin_password
from app.config import settings
from app.csrf import csrf_protect, get_csrf_token
from app.bilingual_reports import PREVIEW as BILINGUAL_PREVIEW, build_bilingual, pair_from
from app.digits import western_digits
from app.ar_translit import latin_name
from app.name_rules import arabic_name_ok, english_text_ok, latin_name_ok
from app.translate_suggest import fill_latin
from app.db import SessionLocal, engine, get_db  # noqa: F401  engine stays importable here: tests patch app.main.engine
from app.dependencies import (
    ROLE_ASSISTANT,
    ROLE_FINANCE,
    ROLE_LABELS,
    ROLE_SYSTEM_ADMIN,
    get_current_admin,
    require_attendance_read,
    require_attendance_write,
    require_leave_read,
    require_employee_read,
    require_payroll_access,
    require_staff_write,
    require_system_admin,
)
from app.login_security import (
    FAILED_ATTEMPTS_LIMIT,
    clear_attempts,
    clear_recovery_attempts,
    record_failed_recovery,
    reauth_lockout_remaining,
    record_failed_reauth,
    clear_reauth_attempts,
    recovery_lockout_remaining,
    is_real_account,
    record_failed_attempt,
    ip_delay_seconds,
    record_failed_login_ip,
    send_login_alert_async as send_login_alert,
)
from app.restore_lock import take_exclusive_credential_gate, takes_exclusive_credential_gate
from app.telegram_alerts import (
    bind_chat_from_nonce as bind_telegram_chat_from_nonce,
    bind_deep_link as telegram_bind_deep_link,
    generate_bind_nonce as generate_telegram_bind_nonce,
    get_config as telegram_get_config,
    save_config as telegram_save_config,
    send_login_event_async as send_telegram_login_event,
    send_test_message as send_telegram_test_message,
    verify_token as verify_telegram_token,
)
from app.security import _MIN_PASSWORD_LENGTH, hash_password, verify_password
from app.employee_codes import allocate_employee_code
from app.employee_limits import basic_salary_out_of_range
from app.leave_workflow import add_balance_entry, cancel_leave, confirm_leave
from app import forms_receipt
from app.open_month import SALARY_CHANGE_CLOSED_MONTH_MESSAGE, salary_change_blocked, today_cairo
from app.payment_methods import PAYMENT_METHODS, method_label
from app.advance_workflow import CAP_EXCEPTION_ROLES, WINDOW_EXCEPTION_ROLES, CapExceptionError, WindowExceptionError, advance_cap_basis, payroll_month_for_advance, approve_advance, create_advance, mark_advance_paid, reject_advance
from app.models import AdvanceInstallment, CAIRO_TZ
from app.ai_error_display import known_reason, safe_failure_message
from app.ai_errors import LocalizedValueError
from app.national_id import ERROR_MESSAGE as NATIONAL_ID_ERROR, is_valid_egyptian_national_id
from app.staff_actions_workflow import (
    CATEGORY_LABELS_AR,
    approve_staff_action,
    cancel_staff_action,
    basic_salary_timeline,
    create_attendance_adjustment,
    create_staff_action,
    record_employee_acknowledgement,
)
from app.reports import build_hr_pdf, build_hr_workbook
from app.report_builder import (
    ATTENDANCE_FIELD_DEFS,
    EMPLOYEE_FIELD_DEFS,
    FIELD_GROUP_DEFS,
    FIELD_GROUPS_BY_TYPE,
    PAYROLL_BREAKDOWN_DEFS,
    PAYROLL_FIELD_DEFS,
    payroll_draft_warning,
    payroll_has_drafts,
    REPORT_TYPE_ADVANCES,
    REPORT_TYPE_ATTENDANCE,
    MONTHLY_OPTION_TYPE,
    REPORT_TYPE_COMPREHENSIVE,
    REPORT_TYPE_LABELS,
    REPORT_TYPE_LEAVE,
    REPORT_TYPE_PAYROLL,
    REPORT_TYPE_STAFF_ACTIONS,
    REPORT_TYPES,
    ReportSelection,
    _parse_date,
    MONTHLY_OPTION_LABELS,
    MONTHLY_ALL_OPTIONS,
    build_custom_pdf,
    report_paper_content,
    build_custom_workbook,
    build_monthly_pdf,
    monthly_date_bounds,
    build_report,
    monthly_options_for_types,
    list_presets,
    load_preset,
    month_label,
    preset_config,
    preset_config_from_params,
    resolve_period,
    save_preset,
    delete_preset,
    selection_from_params,
)
from app.backup_crypto import (
    MIN_PASSPHRASE_LENGTH,
    PassphraseRequiredError,
    WrongPassphraseError,
    WrongPassphraseOrArchiveError,
    has_passphrase as backup_has_passphrase,
    set_passphrase as set_backup_passphrase,
)
from app.backup_workflow import (
    KEY_FILE_NAME,
    backup_usage,
    create_backup,
    database_outside_hotel_folder,
    default_backup_root,
    default_backup_root_fell_back,
    delete_backup_archive,
    effective_backup_root,
    export_backup_folder,
    export_key_file,
    free_space_bytes,
    get_backup_root,
    is_low_space,
    read_restore_failure_note,
    read_restore_marker,
    restore_backup,
    save_backup_root,
)
from app.backup_alert import days_since_success, is_stale, notify_if_stale
from app.department_file_requirement import MissingDepartmentFilesError, missing_department_files
from app.payroll_blockers import PayrollBlocked, refusal_message
from app.overtime_day_award import MonthlyOvertimeReasonRequired
from app.payroll_lateness_visibility import visibility as lateness_visibility
from app import payroll_printed_mismatch
from app import report_breakdown_refusal
from app.report_builder import ReportBreakdownDoesNotAddUp
from app.payroll_workflow import PayrollReviewRecordMissingError
from app.payroll_register import PayrollRegisterNotReadable
from app.payroll_carry_in import release_carry_in
from app.payroll_workflow import (
    AbsenceLeaveConflictError,
    PayrollFiguresChangedError,
    PayrollPaymentNotWholePoundsError,
    PayrollMonthNotEndedError,
    absence_leave_conflicts,
    add_payroll_payment,
    correct_payroll_payment,
    approve_payroll_run,
    cancel_payroll_run,
    PayrollRunCancelRefused,
    AdvanceDeductionsChangedError,
    close_payroll_run,
    create_payroll_run,
    approve_overtime,
    payment_totals,
    review_absence_leave_conflict,
    decide_deduction_line,
    update_payroll_item,
)
from app.session_maintenance import prune_sessions
from app.models import AdvanceRequest, BackupRun, SystemSetting, StaffAction, PayrollRun, PayrollItem, PayrollPayment, AdminAccount, AttendanceDailyRecord, AttendanceImportBatch, AttendanceImportIssue, AttendanceMonth, AuditLog, Branch, RecoveryCode, AdminSession, Department, Employee, EmployeeChange, EmployeeDataChangeRequest, EmployeeServicePeriod, LeaveBalanceTransaction, LeaveHoliday, LeaveRecord, LeaveType, SecurityShiftAssignment, ShiftPattern
from app.security_roster_import import parse_security_roster_xlsx
from app.attendance_import import canonical_id, parse_attendance_workbook
from app.attendance_month_grid_import import build_grid_view, month_grid_shape
from app.upload_limits import megabytes_text, upload_limit_parts
from app.hire_date_rule import HireDateInFuture, check_hire_date
from app.attendance_workflow import persist_attendance_import, prepare_and_persist_monthly_reconciliation, approve_attendance_day, approve_attendance_month, approve_all_matching_attendance, bulk_approval_scope, bulk_month_choices, resolve_bulk_month, BulkScopeMismatch, suggested_clock_pair, add_manual_attendance, resolve_unknown_attendance_employee, summarize_attendance_month_coverage
from app.security_roster_workflow import prepare_security_roster, confirm_security_roster_day
from app.ai_assistant import ask_local_model_labeled, local_fallback_answer, local_model_status, local_model_state
from app.ai_agent import is_command_request
from app.ai_smart_scan import build_smart_scan
from app.ai_hr_queries import is_structured_hr_query, answer_structured_hr_query, answer_for_intent
from app import ai_intent_router
from app.ai_gateway import review_command, verify_review_receipt, prepare_command, approve_command, reject_command, recent_memory, record_exchange

SECURITY_ROSTER_MAX_BYTES = 5 * 1024 * 1024
# Attendance uploads have their own limit; they used to be read with the security roster's constant.
ATTENDANCE_UPLOAD_MAX_BYTES = 5 * 1024 * 1024
SECURITY_ROSTER_STAGING_DIR = Path("var") / "security_roster_staging"
SECURITY_ROSTER_STAGING_TTL_SECONDS = 60 * 60
SECURITY_ROSTER_CLEANUP_INTERVAL_SECONDS = 5 * 60
REPORTS_DIR = Path("var") / "reports"


def _save_report_copy(content: bytes, extension: str, start_date: date, end_date: date, employee_id: int | None = None, kind: str = "custom") -> Path:
    """Save a user-requested report locally without replacing an earlier export.
    kind is real save-time metadata (custom builder vs monthly ready report)
    recorded in the filename so the library's latest-files list can label it."""
    if extension not in {"xlsx", "pdf"} or not isinstance(content, bytes) or not content or kind not in {"custom", "monthly"}:
        raise ValueError("invalid_report_export")
    destination = None
    try:
        REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        try:
            REPORTS_DIR.chmod(0o700)
        except OSError as exc:
            # The report files are payroll copies. A directory other users can read is a real exposure, so it is said
            # out loud instead of passing (11 Dec 2026).
            logging.getLogger(__name__).warning("reports directory could not be restricted to its owner: %s", exc)
        employee_part = f"employee-{employee_id}" if employee_id is not None else "all-employees"
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        filename = f"MY_HR_Report_{start_date.isoformat()}_{end_date.isoformat()}_{employee_part}_{stamp}_{kind}_{uuid4().hex[:8]}.{extension}"
        destination = REPORTS_DIR / filename
        with destination.open("xb") as report_file:
            report_file.write(content)
        try:
            destination.chmod(0o600)
        except OSError as exc:
            logging.getLogger(__name__).warning("report file could not be restricted to its owner: %s", exc)
        return destination
    except OSError as exc:
        if destination is not None:
            try:
                destination.unlink(missing_ok=True)
            except OSError as exc:
                logging.getLogger(__name__).warning("a partial report was left behind: %s", exc)
        raise HTTPException(status_code=503, detail="تعذر حفظ نسخة التقرير محليًا. تحقق من صلاحيات ومساحة مجلد التقارير.") from exc


def _cleanup_expired_security_roster_files(now: float | None = None) -> int:
    """Delete expired staged workbooks independently of upload/preview actions."""
    if not SECURITY_ROSTER_STAGING_DIR.exists():
        return 0
    current_time = time_module.time() if now is None else now
    removed = 0
    for candidate in SECURITY_ROSTER_STAGING_DIR.glob("*.xlsx"):
        try:
            if current_time - candidate.stat().st_mtime > SECURITY_ROSTER_STAGING_TTL_SECONDS:
                candidate.unlink(missing_ok=True)
                removed += 1
        except FileNotFoundError:
            continue
        except OSError as exc:
            # A transient filesystem problem must not stop the cleanup loop, and one line per file would be noise on a
            # bad filesystem: debug, with the name, so the trail exists when someone looks (11 Dec 2026).
            logging.getLogger(__name__).debug("staged roster file could not be removed: %s (%s)", candidate, exc)
            continue
    return removed


async def _security_roster_cleanup_loop() -> None:
    while True:
        _cleanup_expired_security_roster_files()
        await asyncio.sleep(SECURITY_ROSTER_CLEANUP_INTERVAL_SECONDS)


from app.sync_auto import SyncRunner
SYNC_RUNNER = SyncRunner(settings, os.environ, SessionLocal)


def _startup_backup_alert() -> None:
    """Send the stale-backup Telegram notice at startup, when it is due. Never breaks startup.

    Mo's 3-day rule (29 Nov 2026 18:25, option 3) already reached the dashboard banner. On an install whose Windows
    scheduled task was never created, or was removed, that banner was the only sign, so the notice now also leaves
    through the same notify_if_stale path at every start. Its own 20-hour floor stops a restart loop from sending one
    message per start (7 Dec 2026 1:13 PM).
    """
    try:
        with SessionLocal() as db:
            notify_if_stale(db)
            db.commit()
    except Exception:  # alerting never breaks startup
        logging.getLogger(__name__).warning("startup backup alert check failed", exc_info=True)


@asynccontextmanager
def _startup_expiry_posting():
    """Post every proven expired-grant exclusion, once, in its own transaction. Never raises into boot."""
    try:
        from app.leave_carry_expiry_auto import run_due_marks
        result = run_due_marks()
    except Exception:  # noqa: BLE001 - a failed pass must not stop the application from starting
        logging.getLogger(__name__).exception("Automatic expired-grant exclusion pass failed; the ledger is unchanged.")
        return None
    if result and result.get("needs_review"):
        logging.getLogger(__name__).warning(
            "Expired-grant exclusion needs HR review for %d grant(s); nothing was deducted for them.",
            len(result["needs_review"]),
        )
    return result


async def _app_lifespan(application):
    # The program must never serve on a database older than this code: a stale schema answers some pages with 200 and
    # fails others, so it looks like a working install until the owner hits the broken screen.
    # The Windows launcher checks first and says one sentence; this is the same check for any other way of starting.
    from app.schema_version import applies_to as _schema_applies
    # A settings object without app_env (a test stub) keeps the check: the only way to switch it off is the value test.
    if _schema_applies(getattr(settings, "app_env", "production")):
        from app.db import engine as _engine
        from app.schema_version import check as _schema_check
        if _engine.dialect.name == "postgresql":
            with _engine.connect() as _connection:
                _state = _schema_check(_connection)
            if _state["problem"]:
                # The console and the log get the sentence only; the two revisions go to the file beside the program,
                # because whoever starts the program by hand must not be reading version numbers.
                from app.schema_version import _log_detail as _schema_detail
                _schema_detail(f"startup: database {_state['current']}, program {_state['head']}")
                logging.getLogger(__name__).critical(_state["problem"])
                raise RuntimeError(_state["problem"])
    # A restore that did not finish leaves a marker behind. An empty or half-restored database must never
    # look like a fresh install, so say so loudly at startup and keep the dashboard banner up.
    interrupted_restore = read_restore_marker()
    if interrupted_restore is not None:
        logging.getLogger(__name__).critical(
            "A restore did not finish (%s). The database may be incomplete; restore again from the backup page.",
            interrupted_restore,
        )
    from app.sync_journal_hook import install_if_enabled
    install_if_enabled(settings)  # registers nothing unless SYNC_ENABLED=true
    # Days stop being balance when their window closes, so the exclusion is posted at startup rather than
    # waiting for whoever opens a screen. Off the event loop: it must never hold boot.
    asyncio.create_task(asyncio.to_thread(_startup_expiry_posting))
    # The stale-backup notice runs off the event loop: a slow or unreachable Telegram must not hold startup.
    asyncio.create_task(asyncio.to_thread(_startup_backup_alert))
    cleanup_task = asyncio.create_task(_security_roster_cleanup_loop())
    from app.sync_auto import auto_loop, serves_auto_sync
    auto_task = asyncio.create_task(auto_loop(SYNC_RUNNER)) if serves_auto_sync(settings) else None
    try:
        yield
    finally:
        if auto_task is not None:
            auto_task.cancel()
            try:
                await auto_task
            except asyncio.CancelledError:
                pass
        cleanup_task.cancel()
        try:
            await cleanup_task
        except asyncio.CancelledError:
            pass
        # A stopped server never reaches an atexit handler: uvicorn closes cleanly, re-raises the signal and the
        # process ends with 143 (measured 15 Dec 2026). The line that counts the documents printed without the
        # bundled Arabic font is written here instead, and writing it twice is not possible.
        from app.reports import report_font_fallback
        report_font_fallback()


EMPLOYEE_PHOTO_DIR = Path("var") / "employee_photos"
EMPLOYEE_PHOTO_MAX_BYTES = 5 * 1024 * 1024
EMPLOYEE_PHOTO_FIELDS = {"full_name", "phone", "address", "position", "national_id"}


def _store_employee_photo(upload: UploadFile | None) -> str | None:
    if upload is None or not upload.filename:
        return None
    raw = upload.file.read(EMPLOYEE_PHOTO_MAX_BYTES + 1)
    if not raw:
        return None
    if len(raw) > EMPLOYEE_PHOTO_MAX_BYTES:
        raise HTTPException(status_code=413, detail="حجم الصورة أكبر من الحد المسموح. اختر صورة أصغر ثم أعد المحاولة.")
    try:
        import io
        import warnings

        # Pillow only warns above MAX_IMAGE_PIXELS and raises only above twice that. A warning here
        # would let an enormous image through to the decode below, so the warning is a refusal
        # (security review L7, 4 Dec 2026).
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw)) as image_file:
                image_file.verify()
                image_format = image_file.format
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise HTTPException(status_code=400, detail="ملف الصورة غير صالح.")
    extensions = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp"}
    extension = extensions.get(image_format)
    if extension is None:
        raise HTTPException(status_code=400, detail="الصورة يجب أن تكون JPG أو PNG أو WEBP.")
    # Phone cameras store orientation in EXIF instead of rotating pixels;
    # apply it so portraits never appear sideways or upside down.
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        with Image.open(io.BytesIO(raw)) as image_file:
            oriented = ImageOps.exif_transpose(image_file)
            buffer = io.BytesIO()
            oriented.save(buffer, format=image_format)
            raw = buffer.getvalue()
    EMPLOYEE_PHOTO_DIR.mkdir(parents=True, exist_ok=True)
    filename = f"{uuid4().hex}{extension}"
    (EMPLOYEE_PHOTO_DIR / filename).write_bytes(raw)
    return filename


app = FastAPI(
    title=settings.app_name,
    docs_url="/docs" if settings.app_expose_docs else None,
    openapi_url="/openapi.json" if settings.app_expose_docs else None,
    redoc_url=None,
    lifespan=_app_lifespan,
)
app.add_middleware(
    SessionMiddleware,
    secret_key=settings.session_secret,
    session_cookie="session",
    max_age=8 * 60 * 60,
    path="/",
    same_site="lax",
    https_only=settings.app_env.lower() == "production" and not settings.allow_insecure_local_cookies,
)

# Outermost middleware: every HTTP request holds the shared restore gate until
# its response finishes, so no request body can read the half-restored window
# (exempt: the restore route, credential-write routes, static/language paths).
from app.restore_lock import RestoreReadGateMiddleware

app.add_middleware(RestoreReadGateMiddleware, router=app.router)
app.mount("/static", StaticFiles(directory="app/static"), name="static")
templates = Jinja2Templates(directory="app/templates")


@jinja2.pass_context
def _person_name_filter(context, employee):
    """An employee's name in the page's own language.

    Mo, 1 Dec 2026 (10 Dec 2026): names are entered in Arabic and the Latin spelling appears in the English
    and Chinese pages; a name HR typed in Latin is never overwritten. One function decides the spelling
    (app/ar_translit.latin_name), so a template prints {{ e|person_name }} and never reaches for full_name itself.
    """
    if employee is None:
        return ""
    request = context.get("request")
    language = getattr(getattr(request, "state", None), "language", "ar") or "ar"
    if language in ("en", "zh"):
        from app.ar_translit import latin_name
        latin = latin_name(employee)
        if latin:
            return latin
    if isinstance(employee, dict):
        return employee.get("full_name") or ""
    return getattr(employee, "full_name", "") or ""


@jinja2.pass_context
def _doc_name_filter(context, name):
    """A frozen employee name string in the page's own language: Latin on an English or Chinese page.

    A payroll row freezes the name it was paid under, and the Latin snapshot is empty for anyone HR entered in
    Arabic only, so the English and Chinese pages printed an Arabic name.
    """
    text = (name or "").strip()
    request = context.get("request")
    language = getattr(getattr(request, "state", None), "language", "ar") or "ar"
    if language in ("en", "zh"):
        from app.ar_translit import transliterate
        return transliterate(text) or text
    return text


templates.env.filters["person_name"] = _person_name_filter
templates.env.filters["doc_name"] = _doc_name_filter


@jinja2.pass_context
def _reason_text_filter(context, value):
    request = context.get("request")
    language = getattr(getattr(request, "state", None), "language", "ar")
    if isinstance(value, dict):
        # A whole issue carries its code and the values that belong to it, so the page fills its own sentence whichever
        # route handed the list over. Reading only `issue.reason` drew `{date}` and `{employee}` on the approval screen
        # (16 Dec 2026).
        return issue_reason(value, language)
    return reason_text(value, language)


@jinja2.pass_context
def _month_label_filter(context, value):
    """A stored month as the page's own language writes it: «ديسمبر 2026» / "December 2026" / "2026年12月".

    The certificate's review page printed the ISO date raw until the route formatted it, and a name the template gate
    read as a date then failed the gate with nothing wrong on the screen. Formatting it in the filter keeps both
    honest: the value drawn is the stored date, and the formatter is visible where it is drawn.
    """
    request = context.get("request")
    language = getattr(getattr(request, "state", None), "language", "ar") or "ar"
    from app.month_labels import month_label
    return month_label(value, language)


templates.env.filters["month_label"] = _month_label_filter
templates.env.filters["reason_text"] = _reason_text_filter
templates.env.globals["bilingual_preview"] = BILINGUAL_PREVIEW

# The developer credit: the two names are Mo's sons and alternate BETWEEN PAGES (Mo, 21 Nov 2026 05:00-05:33; "keep as
# each page has it", 1 Dec 2026 19:41). The old counter advanced on every render, so one page changed its name on
# refresh. The page decides now, through a stable hash of its own path: a refresh keeps the name and
# two pages still differ. The year stays 2027 (1 Dec 2026 19:41-19:42).
_CREDIT_NAMES = ("Abu Younes", "Abu Dalida")


def _credit_name_for_path(path: str) -> str:
    return _CREDIT_NAMES[zlib.crc32((path or "/").encode("utf-8")) % len(_CREDIT_NAMES)]


def _credit_name(request):
    # The page decides, not the record: hashing the concrete URL gave one payslip the name "Abu Dalida" and the next
    # payslip "Abu Younes", because the ids are part of the path (11 Dec 2026). The route template is the page's
    # shape, so every payslip keeps one name and two different pages still differ. A request that matched no route
    # (an error page, a static file, a 404) has no template, so it falls back to its own path.
    name = getattr(request.state, "credit_name", None)
    if name is None:
        # A real Starlette request always carries `scope`, but tests and the odd error path build a request-like object
        # without one, and reading it unguarded raised AttributeError on twelve policy-refusal tests (CI on 41c131b0,
        # 11 Dec 2026). The template is still what the name comes from: only the lookup is defensive.
        scope = getattr(request, "scope", None)
        route = getattr(getattr(scope, "get", lambda *_: None)("route", None), "path", None)
        name = _credit_name_for_path(route or getattr(getattr(request, "url", None), "path", None) or "/")
        request.state.credit_name = name
    return name


templates.env.globals["credit_name"] = _credit_name

from app.report_builder import list_sep
from app.report_builder import _fmt_count as _report_fmt_count, _fmt_number as _report_fmt_number
from app.report_builder import PartialPayrollMonth

logger = logging.getLogger(__name__)

# Two filters, because the page prints two kinds of number: an amount keeps its thousands separators, a count
# does not (reviewer, 9 Dec 2026, REP-2).
templates.env.filters["fmtnum"] = _report_fmt_number
templates.env.filters["fmtcount"] = _report_fmt_count


def _fmt_printed_pounds(value):
    """The whole pound the page prints, for the figures the payslip prints that way."""
    from app.print_amounts import printed_pounds

    return f"{printed_pounds(value):,.0f}"


def _fmt_money(value):
    """Money on screen: thousands separators and always two decimals, rounded the way the ledger rounds.

    format() rounds half to even, so a stored 12.125 showed on screen as 12.12 while the payroll stores 12.13
    (DISP-1). Every screen showing money through this filter now agrees with the stored figure,
    including the advance ceiling card, which computes its own product in the template.
    """
    from app.payroll_math import money_text as _money_text
    return _money_text(value)


def _iso_input(value):
    """A stored date as the ISO text an input or a link needs: `type=date` fields and `min=` take nothing else.

    This filter is the only place a date is allowed to leave a template in ISO form, so the render-time guard
    can refuse every other date that reaches the page.
    """
    if value is None or value == "":
        return ""
    if hasattr(value, "strftime"):
        return value.strftime("%Y-%m-%d")
    return str(value)


templates.env.filters["iso_input"] = _iso_input
templates.env.filters["fmt_money"] = _fmt_money


def _printed_payslip_lines(items):
    """The payslip's printed figures per item, so the run screen adds up exactly like the printed page.

    An item whose rows cannot reach its net is left out instead of raising: the printed payslip refuses that item,
    and the screen keeps showing its stored figures rather than a page error (11 Dec 2026).
    """
    from app.payslip import PayslipDoesNotAddUpError, printed_payslip_lines

    lines = {}
    mismatched = []
    for item in items:
        try:
            lines[item.id] = printed_payslip_lines(item)
        except PayslipDoesNotAddUpError as exc:
            # The card falls back to the stored figures when no printed line exists, so without this line the screen
            # showed a payslip that does not add up as if it did (11 Dec 2026). The card says so too: the returned
            # list is what payroll_run.html marks.
            logging.getLogger(__name__).warning("printed payslip does not add up, item %s: %s", item.id, exc)
            mismatched.append(item)
            continue
    return lines, mismatched


templates.env.filters["printed_pounds"] = _fmt_printed_pounds



def _escape_like(term: str) -> str:
    # Escape LIKE wildcards so a literal % or _ typed in a search box is
    # matched as text, not as a pattern (pair with ilike(..., escape="\\")).
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _fmt_dt(value):
    """Display datetimes in Africa/Cairo wall time; naive values are already Cairo wall time."""
    if value is None:
        return "—"
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            value = value.astimezone(CAIRO_TZ)
        return value.strftime("%d/%m/%Y %H:%M")
    if isinstance(value, date):
        return value.strftime("%d/%m/%Y")
    if isinstance(value, str):
        # Stored ISO strings reach templates as text; format them too so no raw
        # ISO date is ever printed.
        try:
            parsed = datetime.fromisoformat(value.strip())
        except ValueError:
            return str(value)
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone(CAIRO_TZ)
        if parsed.hour or parsed.minute:
            return parsed.strftime("%d/%m/%Y %H:%M")
        return parsed.strftime("%d/%m/%Y")
    return str(value)


def _fmt_d(value):
    if value is None:
        return "—"
    if isinstance(value, (datetime, date)):
        return value.strftime("%d/%m/%Y")
    if isinstance(value, str):
        try:
            return date.fromisoformat(value.strip()).strftime("%d/%m/%Y")
        except ValueError:
            return str(value)
    return str(value)


def _fmt_month(value):
    """A stored month as the screen prints it: 12/2026, and never a figure that is not a month.

    The amount filter is `fmt_money`, one character away from the old name, so a money figure that reached this
    filter printed through `str()` as a bare number with no thousands separator and no rounding rule (full run of
    10 Dec 2026). This filter now accepts a stored month and nothing else: a date, or the ISO text a stored month
    travels as (2026-12-01, 2026-12-01T00:00:00, 2026-12).
    """
    if value is None or value == "":
        return "—"
    if isinstance(value, (datetime, date)):
        return value.strftime("%m/%Y")
    if isinstance(value, str):
        text = value.strip()
        try:
            return date.fromisoformat(text[:10]).strftime("%m/%Y")
        except ValueError:
            pass
        match = re.fullmatch(r"(\d{4})-(\d{1,2})", text)
        if match:
            return f"{int(match.group(2)):02d}/{match.group(1)}"
    raise ValueError(
        f"fmt_month prints a stored month and got a {type(value).__name__}: {value!r}. "
        "An amount goes through fmt_money."
    )


# System enum values rendered as Arabic labels; the translate_html middleware
# then localizes the Arabic label into EN/ZH from the catalogs.


_SALARY_SOURCE_AR = {
    "employee_file": "من ملف الموظف",
    "salary_history": "من سجل الرواتب",
    "last_closed_month": "من آخر شهر مقفول",
}


def _salary_source_label(value):
    """The stored code for where the certificate's basic salary came from, as a sentence the owner reads."""
    return _SALARY_SOURCE_AR.get(value, value)


def _status_label(value):
    # The five sync conflict reasons live in ACTION_LABELS, not in the status map: the conflicts screen printed them raw
    # in all three languages while the label sat one catalog away.
    from app.audit_display import ACTION_LABELS as _ACTION_LABELS
    return _STATUS_AR.get(value) or _ACTION_LABELS.get(value, value)


# Employee field keys rendered as Arabic labels; translate_html localizes them.
_FIELD_LABELS = {
    "full_name": "الاسم الكامل",
    "national_id": "الرقم القومي",
    "phone": "الهاتف",
    "address": "العنوان",
    "position": "الوظيفة",
    "balance_after": "الرصيد بعد التأكيد",
}


def _field_label(value):
    return _FIELD_LABELS.get(value, value)


# Stored attendance review_notes are "; "-joined system tokens (issue codes
# and fixed system sentences) plus free user text. Display maps each known
# token to an authored Arabic label that _translate_text localizes; unknown
# tokens and user text pass through byte-identical. Stored values never change.
_ATTENDANCE_NOTES_AR = {
    # The three issues the reconciliation writes on a day with a punch and no shift. They were missing from this map,
    # so the review screen printed the raw code to the reader in all three languages (11 Dec 2026).
    "fingerprint_shift_inference_missing": "مفيش وردية معروفة لليوم ده وفيه بصمة؛ راجع الجدول والبصمة",
    "fingerprint_shift_unmatched_or_ambiguous": "البصمة مش مطابقة لوردية معروفة أو مطابقة لأكتر من وردية؛ راجع اليوم",
    "security_roster_assignment_missing": "جدول الأمن مش حاطط وردية لليوم ده وفيه بصمة؛ راجع الجدول",
    "security_roster_shift_pattern_missing": "لا يوجد نمط وردية مطابق في جدول الأمن",
    "conflicting_first_punch_shift_proposals": "أول بصمة تطابق أكثر من وردية؛ راجع الوردية المقصودة",
    "multiple_program_clock_in_events": "أحداث حضور متعددة في جدول البرنامج",
    "multiple_program_clock_out_events": "أحداث انصراف متعددة في جدول البرنامج",
    "duplicate_program_events": "أحداث مكررة في جدول البرنامج",
    "duplicate_fingerprint_events": "بصمات مكررة في هذا اليوم",
    "only_one_fingerprint_event": "بصمة واحدة فقط في هذا اليوم",
    "odd_fingerprint_punch_count": "عدد البصمات فردي؛ قد تكون بصمة ناقصة",
    "short_day_over_two_hours": "اليوم أقصر من الوردية بأكثر من ساعتين",
    "missing_fingerprint_evidence": "لا توجد بصمة مثبتة لهذا اليوم",
    "program_fingerprint_clock_in_mismatch": "فرق بين وقت الحضور في البرنامج والبصمة",
    "program_fingerprint_clock_out_mismatch": "فرق بين وقت الانصراف في البرنامج والبصمة",
    "clock_out_not_after_clock_in": "وقت الانصراف ليس بعد وقت الحضور",
    "incomplete_attendance_endpoints": "أوقات الحضور أو الانصراف غير مكتملة",
    "dst_wall_clock_duration_uncertain": "المدة غير مؤكدة بسبب ساعة تغيير التوقيت الصيفي",
    "attendance_on_official_holiday": "بصمة في يوم عطلة رسمية مسجّلة",
    "source_import_has_unresolved_issues": "ملف الاستيراد فيه مشكلات لم تُحل بعد",
    "Manual HR attendance entered and awaiting approval.": "إدخال حضور يدوي من الموارد البشرية في انتظار الاعتماد.",
}


_CONFIRMED_LEAVE_CONFLICT_PREFIX = "attendance_conflicts_with_confirmed_leave:records="


def _attendance_notes_display(value, language):
    if not value:
        return value
    parts = []
    for part in str(value).split("; "):
        if part in _ATTENDANCE_NOTES_AR:
            parts.append(_translate_text(_ATTENDANCE_NOTES_AR[part], language))
        elif part.startswith(_CONFIRMED_LEAVE_CONFLICT_PREFIX):
            parts.append(_translate_text("بصمة في يوم إجازة أو راحة مؤكدة مسجّلة، رقم السجل:", language) + " " + part[len(_CONFIRMED_LEAVE_CONFLICT_PREFIX):])
        elif part.startswith("schedule_cell="):
            # The token the review decisions read. The screen prints what it means, never the token.
            cell = part[len("schedule_cell="):]
            if cell.strip().upper() == "OFF":
                parts.append(_translate_text("الجدول قال راحة في اليوم ده", language))
            elif cell.strip().upper() in {"W"}:
                parts.append(_translate_text("الجدول قال راحة أسبوعية في اليوم ده", language))
            else:
                parts.append(_translate_text("الجدول قال إجازة في اليوم ده", language) + " (" + cell + ")")
        elif part.startswith("HR decision: "):
            parts.append(_translate_text("قرار الموارد البشرية", language) + ": " + part[len("HR decision: "):])
        else:
            parts.append(part)
    return "; ".join(parts)


def _fmt_time(value):
    """A clock time as the owner reads it: 08:00, never 08:00:00."""
    if value is None:
        return "—"
    if hasattr(value, "strftime"):
        return value.strftime("%H:%M")
    text = str(value)
    match = re.fullmatch(r"(\d{1,2}):(\d{2})(?::\d{2}(\.\d+)?)?", text.strip())
    return f"{int(match.group(1)):02d}:{match.group(2)}" if match else text


templates.env.filters["fmt_time"] = _fmt_time
templates.env.filters["fmt_dt"] = _fmt_dt
templates.env.filters["method_label"] = method_label
templates.env.globals["PAYMENT_METHODS"] = PAYMENT_METHODS
templates.env.globals["print_logo_url"] = print_logo_url
templates.env.globals["band_logo_url"] = band_logo_url
from app.localized_names import department_name as _dept_label, employee_position as _pos_label
from app.localized_names import branch_name as _branch_label
templates.env.globals["branch_label"] = _branch_label
from app.localized_names import employee_name as _name_label
templates.env.globals["name_label"] = _name_label
templates.env.globals["dept_label"] = _dept_label
templates.env.globals["pos_label"] = _pos_label
from app.help_texts import field_hint as _field_hint, page_intro as _page_intro
templates.env.globals["field_hint"] = _field_hint
from app.print_texts import t as _print_text
templates.env.globals["print_text"] = _print_text
templates.env.globals["direct_print_enabled"] = settings.direct_print_enabled
templates.env.globals["page_intro"] = _page_intro


def _msg_format(context, source: str, **values) -> str:
    """A sentence with numbers inside it, translated as one sentence in each language.

    A sentence whose number is welded into the Arabic text never matches a catalog entry, so an English or Chinese
    screen showed the Arabic sentence (review, 10 Dec 2026). The catalog holds the sentence once with `%(name)s` where
    each number goes, and every language puts it in its own place.
    """
    from app.i18n import translate_text

    request = context.get("request")
    language = getattr(getattr(request, "state", None), "language", "ar") or "ar"
    try:
        return translate_text(source, language) % values
    except (KeyError, TypeError, ValueError):
        return source


templates.env.globals["msg_format"] = jinja2.pass_context(_msg_format)
templates.env.filters["fmt_d"] = _fmt_d
templates.env.filters["fmt_month"] = _fmt_month
templates.env.filters["status_label"] = _status_label
templates.env.filters["salary_source_label"] = _salary_source_label


# Link lines emitted by the structured answer formatters look like
# "label: /path". A rendered link must be a same-origin in-app GET page:
# exactly one leading slash, plain path segments only (no backslashes, no
# percent-encoding, no dots, no second slash that would make it a
# protocol-relative //host URL), and it must resolve to a real GET route.
_ANSWER_LINK_LINE = re.compile(
    r"^([^:\n]{1,80}):\s*(/[A-Za-z0-9_\-]+(?:/[A-Za-z0-9_\-]+)*)/?$"
)


def _get_route_paths():
    return {
        route.path
        for route in app.routes
        if getattr(route, "methods", None) and "GET" in route.methods
    }


def _answer_links(text):
    """Extract verified in-app record links from assistant answer lines."""
    routes = _get_route_paths()
    links = []
    for line in (text or "").splitlines():
        match = _ANSWER_LINK_LINE.match(line.strip())
        if match and match.group(2) in routes:
            links.append((match.group(1).strip(), match.group(2)))
    return links


def _answer_text_without_links(text):
    """The same answer text with link lines removed (they render as links)."""
    routes = _get_route_paths()
    kept = []
    for line in (text or "").splitlines():
        match = _ANSWER_LINK_LINE.match(line.strip())
        if match and match.group(2) in routes:
            continue
        kept.append(line)
    return "\n".join(kept)


templates.env.filters["answer_links"] = _answer_links
templates.env.filters["answer_text_without_links"] = _answer_text_without_links
templates.env.filters["field_label"] = _field_label

from app.security_department import is_security_name, remember_security_department
from app.audit_display import detail_label as _audit_detail_label, reason_label as _audit_reason_label, system_reason as _system_reason_label, STATUS_LABELS_AR as _STATUS_AR


def _leave_type_name(item, language: str) -> str:
    """Per-locale leave type name: AR/EN come from stored data; ZH translates
    known Arabic names and otherwise falls back to the stored English name,
    so Arabic never leaks into the EN/ZH UI."""
    if language == "ar":
        return item.name_ar
    if language == "en":
        return item.name_en or item.name_ar
    stored_zh = getattr(item, "name_zh", None)
    if stored_zh and stored_zh.strip():
        return stored_zh.strip()
    translated = _translate_text(item.name_ar, "zh")
    if translated != item.name_ar:
        return translated
    return item.name_en or item.name_ar


templates.env.globals["audit_detail"] = _audit_detail_label
templates.env.globals["audit_reason"] = _audit_reason_label
templates.env.globals["system_reason"] = _system_reason_label
templates.env.globals["leave_type_name"] = _leave_type_name
templates.env.globals["get_csrf_token"] = get_csrf_token

from app.i18n import translate_html, translate_text as _translate_text

SUPPORTED_LANGUAGES = {"ar", "en", "zh"}
NAMES_LATIN_REQUIRED = "أدخل الاسم بالعربية وبالحروف اللاتينية قبل الحفظ."
NAME_ARABIC_ONLY = "اسم الموظف بالعربية فقط: حروف عربية ومسافات."
NAME_ENGLISH_ONLY = "اسم القسم والمسمى الوظيفي بالإنجليزية فقط: حروف لاتينية وأرقام."
NAME_LATIN_FAILED = "تعذّر كتابة الاسم اللاتيني تلقائيًا. اكتبه بنفسك بحروف إنجليزية."
NAMES_3_LANG_REQUIRED = "أدخل الاسم بالعربية والإنجليزية والصينية قبل الحفظ."

# Every screen that shows a salary, an amount or a balance keeps out of caches. The page routes set the header
# themselves; this covers the ones that never did, so a money figure cannot come back from a shared cache.
MONEY_PAGE_PATHS = ("/payroll", "/advances", "/employee-debts", "/employees", "/staff-actions", "/audit-log",
                    "/reports", "/ai")


@app.middleware("http")
async def security_headers_middleware(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    if request.url.path == "/" or request.url.path.startswith(MONEY_PAGE_PATHS):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


# Screens whose digits stay exactly as they were: payroll vocabulary and the two forms Mo excluded.
DIGITS_UNCHANGED_PATHS = ("/forms/salary-certificate", "/forms/clearance")


@app.middleware("http")
async def language_middleware(request: Request, call_next):
    language = request.cookies.get("my_hr_language", "ar")
    if language not in SUPPORTED_LANGUAGES:
        language = "ar"
    request.state.language = language
    response = await call_next(request)
    content_type = response.headers.get("content-type", "")
    if content_type.lower().startswith("text/html"):
        if hasattr(response, "body"):
            body = response.body
        elif hasattr(response, "body_iterator"):
            chunks = []
            async for chunk in response.body_iterator:
                chunks.append(chunk.encode("utf-8") if isinstance(chunk, str) else chunk)
            body = b"".join(chunks)
        else:
            body = b""
        rendered = translate_html(body.decode("utf-8"), language)
        # The salary certificate and the clearance form keep the digits exactly as they were (Mo, 1 Dec 13:18).
        if not request.url.path.startswith(DIGITS_UNCHANGED_PATHS):
            rendered = western_digits(rendered)
        body = rendered.encode("utf-8")
        headers = dict(response.headers)
        headers.pop("content-length", None)
        headers["content-language"] = {"ar": "ar", "en": "en", "zh": "zh-CN"}[language]
        response = Response(
            content=body,
            status_code=response.status_code,
            headers=headers,
            media_type="text/html",
            background=response.background,
        )
    return response


@app.get("/language/{language}")
def set_language(language: str, request: Request):
    if language not in SUPPORTED_LANGUAGES:
        raise HTTPException(status_code=404, detail="Unsupported language")
    referer = request.headers.get("referer", "/")
    parsed = urlsplit(referer)
    if parsed.scheme in {"http", "https"} and parsed.hostname == request.url.hostname:
        destination = parsed.path or "/"
        if parsed.query:
            destination += "?" + parsed.query
    elif referer.startswith("/") and not referer.startswith("//"):
        destination = referer
    else:
        destination = "/"
    response = RedirectResponse(destination, status_code=303)
    response.set_cookie(
        "my_hr_language", language, max_age=60 * 60 * 24 * 365,
        httponly=True, secure=settings.app_env.lower() == "production" and not settings.allow_insecure_local_cookies,
        samesite="lax", path="/",
    )
    return response



def _wants_html(request: Request) -> bool:
    accept = request.headers.get("accept", "").lower()
    return "text/html" in accept and "application/json" not in accept


def _same_site_back_path(request: Request) -> str | None:
    """The page the user came from, only when it is on this site (never an outside link)."""
    from urllib.parse import urlsplit
    referer = request.headers.get("referer", "")
    if not referer:
        return None
    parts = urlsplit(referer)
    host = request.headers.get("host", "")
    if parts.netloc and parts.netloc != host:
        return None
    path = parts.path or "/"
    if not path.startswith("/") or path.startswith("//"):
        return None
    return path + (f"?{parts.query}" if parts.query else "")


def _allowance_gap_names(db, run, items):
    """Employees who had allowances last month and none this month: a warning on the run screen."""
    from app.payroll_allowances import employees_without_this_month_allowances
    return employees_without_this_month_allowances(db, run, items)


def _friendly_error_page(request: Request, status_code: int, heading: str, body: str,
                         details: str = "", action_path: str | None = None,
                         action_label: str | None = None) -> HTMLResponse:
    """Standalone trilingual error page. Strings are Arabic source, translated here."""
    import html as _html
    from app.i18n import translate_text
    language = getattr(request.state, "language", "ar")
    heading = _html.escape(translate_text(heading, language))
    body = _html.escape(translate_text(body, language))
    home = _html.escape(translate_text("العودة للرئيسية", language))
    back_path = _same_site_back_path(request) if status_code in {400, 409, 422} else None
    back_link = (
        "<a href=\"" + _html.escape(back_path, quote=True) + "\">" + _html.escape(translate_text("رجوع", language)) + "</a> "
        if back_path else ""
    )
    # The page names each language in the page's own language, like the header picker.
    # The names are translated like the heading and the body above: this page is returned as it is built, so nothing
    # translates it afterwards. Written raw, every English and Chinese error page carried an Arabic picker
    # (review, 11 Dec 2026).
    page_names = {code: translate_text(name, language)
                  for code, name in {"ar": "العربية", "en": "الإنجليزية", "zh": "الصينية"}.items()}
    # The icon sits in its own element so the name is a text node of its own and translates.
    picker = (
        "<div class=\"lang\"><span aria-hidden=\"true\">◎</span> "
        + "<span>" + _html.escape(page_names.get(language, "العربية")) + "</span> "
        + " ".join(f"<a href=\"/language/{code}\">{_html.escape(label)}</a>" for code, label in page_names.items())
        + "</div>"
    )
    # The document language and direction follow the language the page renders in (item U): an
    # English or Chinese error page was laid out right to left.
    page_language = language if language in ("ar", "en", "zh") else "ar"
    page_direction = "rtl" if page_language == "ar" else "ltr"
    html = (
        f"<!DOCTYPE html><html lang=\"{page_language}\" dir=\"{page_direction}\"><head>"
        "<meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        f"<title>{status_code} — {heading}</title>"
        "<style>body{font-family:sans-serif;background:#f4f6f8;color:#1f2933;"
        "display:flex;align-items:center;justify-content:center;min-height:100vh;margin:0;}"
        ".card{background:#fff;border-radius:12px;box-shadow:0 2px 12px rgba(0,0,0,.08);"
        "padding:32px;max-width:420px;text-align:center;}"
        ".code{font-size:48px;font-weight:700;color:#0d6efd;margin:0;}"
        "h1{font-size:20px;margin:8px 0;}"
        "p{color:#52606d;line-height:1.7;}"
        "a{display:inline-block;margin-top:16px;background:#0d6efd;color:#fff;"
        "padding:10px 20px;border-radius:8px;text-decoration:none;}"
        ".lang{font-size:13px;color:#52606d;margin-bottom:8px;}"
        ".lang a{display:inline-block;margin:0 0 0 8px;background:none;color:#0d6efd;padding:0;}"
        "</style></head><body>"
        f"<div class=\"card\">{picker}<p class=\"code\">{status_code}</p>"
        f"<h1>{heading}</h1><p>{body}</p>"
        # Names and codes are not interface text: they print as data, in the page's own direction.
        + (f"<p class=\"detail\" dir=\"auto\">{_html.escape(details)}</p>" if details else "")
        # The screen that fixes this refusal, when the refusal names one.
        + ("<a href=\"" + _html.escape(action_path, quote=True) + "\">"
           + _html.escape(translate_text(action_label, language)) + "</a> " if action_path and action_label else "")
        + back_link
        + "<a href=\"/\">" + home + "</a></div></body></html>"
    )
    return HTMLResponse(status_code=status_code, content=html)


from starlette.exceptions import HTTPException as StarletteHTTPException


@app.exception_handler(StarletteHTTPException)
@app.exception_handler(HTTPException)
async def authentication_exception_handler(request: Request, exc: HTTPException):
    """Redirect browser page requests to login while preserving API error responses."""
    wants_html = _wants_html(request)
    if exc.status_code == 401 and request.method in {"GET", "HEAD"} and wants_html:
        return RedirectResponse("/login", status_code=303)
    if wants_html and exc.status_code in {400, 403, 404, 409}:
        # App-authored Arabic details are user-facing reasons; keep them.
        # Anything else (framework "Not Found", programmer strings) gets a
        # neutral fallback so no internals leak into the page.
        detail = exc.detail if isinstance(exc.detail, str) else ""
        has_arabic_reason = any("\u0600" <= ch <= "\u06ff" for ch in detail)
        if is_reason_text(detail) and not has_arabic_reason:
            has_arabic_reason = True        # already localized by reason_for(); do not translate again
        elif has_arabic_reason:
            detail = _translate_text(detail, getattr(request.state, "language", "ar"))
        if exc.status_code in {400, 409}:
            # A refused form or action: the app-authored reason with a way back. The wording is the existing 422 page's.
            heading = "البيانات غير مكتملة أو غير صحيحة"
            fallback = "ارجع وجرّب مرة أخرى."
        elif exc.status_code == 403:
            heading = "غير مسموح بهذا الإجراء"
            fallback = "ليس لديك صلاحية تنفيذ هذا الإجراء. ارجع للرئيسية."
        else:
            heading = "الصفحة غير موجودة"
            fallback = "الرابط غير صحيح أو الصفحة انتقلت. ارجع إلى الرئيسية وأكمل من هناك."
        return _friendly_error_page(
            request, exc.status_code, heading, detail if has_arabic_reason else fallback,
            action_path=getattr(exc, "action_path", None),
            action_label=getattr(exc, "action_label", None),
        )
    from fastapi.responses import JSONResponse
    detail = exc.detail
    if isinstance(detail, str):
        from app.i18n import translate_text
        detail = translate_text(detail, getattr(request.state, "language", "ar"))
    return JSONResponse(status_code=exc.status_code, content={"detail": detail}, headers=exc.headers)


from fastapi.exceptions import RequestValidationError
from sqlalchemy.exc import IntegrityError as _IntegrityError, OperationalError as _OperationalError, ProgrammingError as _ProgrammingError


@app.exception_handler(_OperationalError)
async def database_unavailable_handler(request: Request, exc: _OperationalError):
    """A database that cannot be reached is said in words; other operational faults keep the generic error."""
    from app.database_busy import busy_response
    from app.database_down import database_down_response
    message = str(getattr(exc, "orig", exc)).lower()
    original = getattr(exc, "orig", None)
    sqlstate = getattr(original, "sqlstate", None) or getattr(original, "pgcode", None)
    # A lock timeout is the system being busy for a few seconds, not a fault: the employee is told to try again, not
    # sent to the operator. Without this branch the global handler answered "unexpected error, call the operator".
    if sqlstate == "55P03" or "lock timeout" in message or "locknotavailable" in message or "could not obtain lock" in message:
        return busy_response(request)
    if any(part in message for part in ("connection refused", "could not connect", "connection failed", "server closed the connection", "terminating connection", "the database system is")):
        return database_down_response(request)
    raise exc


_UNIQUE_FIELD_BY_CONSTRAINT = (
    ("national_id", "national_id"), ("fingerprint_id", "fingerprint_id"), ("passport_number", "passport_number"),
)


@app.exception_handler(_IntegrityError)
async def duplicate_value_handler(request: Request, exc: _IntegrityError):
    """A unique value saved twice at the same moment (two submissions racing) is a duplicate, not a server fault."""
    original = getattr(exc, "orig", None)
    sqlstate = getattr(original, "sqlstate", None) or getattr(original, "pgcode", None)
    text = str(original or exc).lower()
    if sqlstate != "23505" and "unique" not in text:
        raise exc
    detail = "القيمة المدخلة مستخدمة من قبل."
    for needle, field in _UNIQUE_FIELD_BY_CONSTRAINT:
        if needle in text:
            detail = f"القيمة المدخلة في {_DUPLICATE_FIELD_AR[field]} مستخدمة لموظف آخر."
            break
    return await authentication_exception_handler(request, HTTPException(status_code=409, detail=detail))


@app.exception_handler(_ProgrammingError)
async def database_schema_handler(request: Request, exc: _ProgrammingError):
    """A missing column or table is a schema behind the code, said in one sentence, never as SQL or a traceback."""
    original = getattr(exc, "orig", None)
    sqlstate = getattr(original, "sqlstate", None) or getattr(original, "pgcode", None)
    if sqlstate not in {"42703", "42P01", "42883", "42704"}:
        raise exc
    from fastapi.responses import JSONResponse
    from app.i18n import translate_text
    from app.schema_version import UPGRADE_AR
    language = getattr(request.state, "language", "ar")
    sentence = translate_text(UPGRADE_AR.splitlines()[0], language)
    if _wants_html(request):
        return _friendly_error_page(request, 503, "قاعدة البيانات محتاجة ترقية", sentence)
    return JSONResponse(status_code=503, content={"detail": sentence})


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    """Localize 422 payloads; keep type/loc/msg structure, never echo inputs."""
    from fastapi.responses import JSONResponse
    from app.i18n import translate_text
    from app.validation_labels import FIELD_LABELS_AR, MSG_INVALID_AR, MSG_REQUIRED_AR

    language = getattr(request.state, "language", "ar")
    detail = []
    for error in exc.errors():
        loc = [str(part) for part in error.get("loc", [])]
        field_key = loc[-1] if loc else ""
        label_ar = FIELD_LABELS_AR.get(field_key, field_key)
        msg_ar = MSG_REQUIRED_AR if error.get("type") == "missing" else MSG_INVALID_AR
        detail.append({
            "type": error.get("type"),
            "loc": loc,
            "field": translate_text(label_ar, language),
            "msg": translate_text(msg_ar, language),
        })
    if _wants_html(request):
        problems = ". ".join(f"{d['field']}: {d['msg']}" for d in detail[:3])
        retry = translate_text("ارجع وجرّب مرة أخرى.", language)
        return _friendly_error_page(
            request, 422, "البيانات غير مكتملة أو غير صحيحة",
            f"{problems} {retry}",
        )
    return JSONResponse(status_code=422, content={"detail": detail})


@app.exception_handler(Exception)
async def unexpected_exception_handler(request: Request, exc: Exception):
    """An unforeseen error answers with the app's own page, never Starlette's bare English one.

    The traceback goes to the log with a reference id; the page says only the approved generic sentence, in the
    user's language, with a way back. Nothing in the page is English in any language, and no
    exception text, path or SQL reaches it.
    """
    from fastapi.responses import JSONResponse

    from app.i18n import translate_text

    reference = uuid4().hex[:12].upper()
    logger.exception("unhandled error %s on %s %s", reference, request.method, request.url.path)
    language = getattr(request.state, "language", "ar")
    if _wants_html(request):
        return _friendly_error_page(request, 500, "تعذر إكمال العملية.", "ارجع وجرّب مرة أخرى.")
    return JSONResponse(status_code=500, content={"detail": translate_text("تعذر إكمال العملية.", language),
                                                 "reference": reference})


@app.get("/health")
def health():
    """Liveness only: the process is up and answering. It says nothing about the database
    (security review L3, 4 Dec 2026), so a page that answers cannot be read as "the database works"."""
    return {"status": "ok"}


def _safe_local_path(value: str) -> str | None:
    """A same-site path only: never another host, never a protocol-relative or backslash trick."""
    value = (value or "").strip()
    if not value.startswith("/") or value.startswith("//"):
        return None
    if "\\" in value or "\n" in value or "\r" in value:
        return None
    return value


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    context = {
        "error": None,
        "recovered": request.query_params.get("recovered") == "1",
        "csrf_token": get_csrf_token(request),
    }
    with SessionLocal() as db:
        # The lock is per account name, so the page (no name yet) cannot show it; the sign-in
        # attempt itself returns the locked message for that name.
        context["backup_passphrase_required"] = _post_restore_passphrase_armed(db)
    return templates.TemplateResponse(
        request=request, name="login.html",
        context=context,
    )


def _post_restore_passphrase_armed(db) -> bool:
    flag = db.get(SystemSetting, "post_restore_passphrase_required")
    return bool(flag is not None and flag.value)


def _wait_out_login_delay(seconds: float) -> None:
    """The one place the login delay waits.

    A seam, not `time.sleep` at the call site: tests patch it to record the steps or to skip them, and patching the global
    `time.sleep` reached every other sleeper in the process - the suite's stall watchdog among them, which then spun and
    starved the test it was watching (15 Dec 2026).
    """
    time.sleep(seconds)


@app.post("/login", dependencies=[Depends(csrf_protect)])
@takes_exclusive_credential_gate
def login(request: Request, username: str = Form(...), password: str = Form(...),
          backup_passphrase: str = Form("")):
    with SessionLocal() as db:
        # Exclude restores: credentials are verified and sessions written only
        # before a restore snapshot or after its finalization, never mid-swap.
        take_exclusive_credential_gate(db)
        # A reserved system account can never sign in. Refused here, before any password comparison and
        # before the lockout counters, with the same answer a wrong password gets.
        from app.system_account import is_system_account_name
        if is_system_account_name(username):
            return templates.TemplateResponse(
                request=request, name="login.html",
                context={
                    "error": "اسم المستخدم أو كلمة المرور غير صحيحة.",
                    "backup_passphrase_required": _post_restore_passphrase_armed(db),
                    "csrf_token": get_csrf_token(request),
                },
                status_code=401,
            )
        address = request.client.host if request.client else "unknown"
        admin = authenticate(db, username.strip(), password)
        if admin is None:
            engaged = record_failed_attempt(db, username, actor="login")
            # The per-name lockout cannot see a guesser who rotates names, so the address is counted too and its next
            # answer waits a little longer each time. A delay, never a lock: the hotel runs on one address, and
            # locking it would lock the front desk (security round, 11 Dec 2026).
            delay = record_failed_login_ip(db, address)
            if delay:
                _wait_out_login_delay(delay)
            # Owner alerts only for real accounts: the guesser sees the same HTTP answer either way.
            if engaged and is_real_account(db, username):
                send_login_alert("login_repeated_failures", username.strip(), failed_attempts=FAILED_ATTEMPTS_LIMIT)
                send_telegram_login_event(
                    "login_repeated_failures", username.strip(),
                    failed_attempts=FAILED_ATTEMPTS_LIMIT, app_name=settings.app_name,
                )
            return templates.TemplateResponse(
                request=request, name="login.html",
                context={
                    "error": "اسم المستخدم أو كلمة المرور غير صحيحة.",
                    "backup_passphrase_required": _post_restore_passphrase_armed(db),
                    "csrf_token": get_csrf_token(request),
                },
                status_code=401,
            )
        if _post_restore_passphrase_armed(db):
            # Disaster-restore identity proof: passwords alone came from the
            # archive, so the first sign-in must also present the offline
            # backup passphrase. Guesses share the sensitive-action throttle.
            from app.recovery_login_proof import verify_login_phrase, clear_proof
            if reauth_lockout_remaining(db) is not None:
                return templates.TemplateResponse(
                    request=request, name="login.html",
                    context={"error": "أُوقفت هذه العملية مؤقتًا بعد كثرة المحاولات. حاول لاحقًا.",
                             "backup_passphrase_required": True,
                             "csrf_token": get_csrf_token(request)},
                    status_code=429,
                )
            try:
                verify_login_phrase(db, backup_passphrase)
            except Exception:
                record_failed_reauth(db, actor="post_restore_login")
                return templates.TemplateResponse(
                    request=request, name="login.html",
                    context={"error": "كلمة مرور النسخ الاحتياطية غير صحيحة.",
                             "backup_passphrase_required": True,
                             "csrf_token": get_csrf_token(request)},
                    status_code=401,
                )
            clear_proof(db, actor=admin.username)
            clear_reauth_attempts(db, actor="post_restore_login")
            db.merge(SystemSetting(key="post_restore_passphrase_required", value="", updated_by=admin.username))
            db.add(AuditLog(
                actor=admin.username,
                action="post_restore_passphrase_verified",
                entity_type="admin_account",
                entity_id=admin.username,
                reason="Backup passphrase presented at first post-restore sign-in.",
            ))
        delay = ip_delay_seconds(db, address)
        if delay:
            _wait_out_login_delay(delay)   # a successful sign-in from a noisy address still waits its turn
        clear_attempts(db, username, actor="login")
        staged_token = request.session.get("security_roster_stage")
        if isinstance(staged_token, str):
            _clear_staged_security_roster(staged_token, request)
        session_id = secrets.token_hex(16)
        db.add(AdminSession(
            id=session_id,
            admin_account_id=admin.id,
            user_agent=(request.headers.get("user-agent") or "")[:300] or None,
            ip_address=request.client.host if request.client else None,
        ))
        prune_sessions(db)   # a row nobody ended is dead after the cookie expires; drop it (batch 45 item 3)
        db.commit()
        request.session.clear()
        request.session["admin_username"] = admin.username
        request.session["admin_session_version"] = admin.session_version
        request.session["admin_session_id"] = session_id
        get_csrf_token(request)
    send_login_alert("login_success", admin.username)
    send_telegram_login_event("login_success", admin.username, app_name=settings.app_name)
    if admin.must_change_password:
        destination = "/settings/password?forced=1"
    else:
        destination = "/attendance/import" if admin.role == ROLE_ASSISTANT else "/"
    # An expired form sends its own screen back (batch 45 item 3); the value is a same-site path or nothing.
    destination = _safe_local_path(request.query_params.get("next", "")) or destination
    return RedirectResponse(destination, status_code=303)


@app.post("/logout", dependencies=[Depends(csrf_protect)])
def logout(request: Request):
    session_id = request.session.get("admin_session_id")
    if isinstance(session_id, str) and session_id:
        with SessionLocal.begin() as db:
            db.execute(delete(AdminSession).where(AdminSession.id == session_id))
    staged_token = request.session.get("security_roster_stage")
    if isinstance(staged_token, str):
        _clear_staged_security_roster(staged_token, request)
    request.session.clear()
    response = RedirectResponse("/login", status_code=303)
    # The language picker is a device preference, not a session one: leaving it behind started the next person on the
    # same device in the previous user's language (item Z4).
    response.delete_cookie("my_hr_language")
    return response


@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request, admin: AdminAccount = Depends(get_current_admin)):
    if admin.role == ROLE_ASSISTANT:
        # The dashboard carries payroll/advance counters; the assistant
        # manager's home is attendance instead.
        return RedirectResponse("/attendance/import", status_code=303)
    with SessionLocal() as db:
        metrics = {
            "active_employees": db.scalar(
                select(func.count(Employee.id)).where(Employee.status == "active")
            ) or 0,
            "former_employees": db.scalar(
                select(func.count(Employee.id)).where(Employee.status.notin_(["active", "incomplete"]))
            ) or 0,
            "attendance_review": db.scalar(
                select(func.count(AttendanceDailyRecord.id)).where(
                    AttendanceDailyRecord.status.in_(["needs_review", "ready_for_review"])
                )
            ) or 0,
            "leave_drafts": db.scalar(
                select(func.count(LeaveRecord.id)).where(LeaveRecord.status == "draft")
            ) or 0,
            "advance_pending": db.scalar(
                select(func.count(AdvanceRequest.id)).where(AdvanceRequest.status == "pending")
            ) or 0,
            "staff_action_drafts": db.scalar(
                select(func.count(StaffAction.id)).where(StaffAction.status == "draft")
            ) or 0,
            "payroll_drafts": db.scalar(
                select(func.count(PayrollRun.id)).where(
                    PayrollRun.status.in_(["draft", "reopened"])
                )
            ) or 0,
        }
        alerts = []
        # The days line is only built for the account that runs backups, so it is defined here: reading it for any
        # other role raised UnboundLocalError and the dashboard answered 500 (found by the PostgreSQL CI group on
        # 0821719, batch 47; fixed forward).
        last_success_days = None
        if admin.role == "system_admin":
            if read_restore_marker() is not None:
                alerts.append({
                    "pre": "تعذرت الاستعادة. حاول النظام الرجوع إلى نسخة ما قبل الاستعادة؛ راجع السجل قبل أي محاولة جديدة.",
                    "value": None, "post": "",
                    "link": "/settings/backup", "link_label": "فتح النسخ الاحتياطي ←",
                    "danger": True,
                })
            # Mo, 7 Dec 2026: the machine's own disk is the target, so an install nobody configured is
            # not broken; it backs up into the default folder, and the banner says which folder that is.
            backup_root = get_backup_root(db)
            if backup_root is None:
                alerts.append({
                    "pre": "لم يُحدَّد مجلد النسخ؛ ستُحفظ النسخ في المجلد الافتراضي على قرص الجهاز.",
                    "value": None, "post": "",
                    "link": "/settings/backup", "link_label": "فتح النسخ الاحتياطي ←",
                })
            # Mo, 22 Nov 2026 19:27, 8 Dec 2026: the program, the database and the backups live in
            # C:\HotelHR. Neither condition stops the program, and neither is a refusal: each says plainly that the
            # folder rule is not met, at startup, so nobody assumes it holds when it does not.
            if backup_root is None and default_backup_root_fell_back():
                alerts.append({
                    "pre": "مجلد C:\\HotelHR\\backups غير قابل للكتابة، فالنسخ تُحفظ الآن في مجلد بيانات المستخدم. راجع صلاحيات C:\\HotelHR أو اضبط مجلد النسخ يدويًا.",
                    "value": None, "post": "",
                    "link": "/settings/backup", "link_label": "فتح النسخ الاحتياطي ←",
                    "danger": True,
                })
            if database_outside_hotel_folder(db):
                alerts.append({
                    "pre": "مجلد بيانات قاعدة البيانات (PostgreSQL) ليس داخل C:\\HotelHR. البرنامج يعمل عادي، لكن صلاحيات ويندوز اللي بتحمي المجلد مش شاملة قاعدة البيانات.",
                    "value": None, "post": "",
                    "link": "/settings/backup", "link_label": "فتح النسخ الاحتياطي ←",
                    "danger": True,
                })
            last_success_days = days_since_success(db)
            if last_success_days is None:
                alerts.append({
                    "pre": "لا توجد نسخة احتياطية ناجحة بعد.",
                    "value": None, "post": "",
                    "link": "/settings/backup", "link_label": "فتح النسخ الاحتياطي ←",
                })
            elif is_stale(last_success_days):
                # Mo's own sentence (WhatsApp 2026-11-29 18:25, option 3) belongs on a stopped backup; the generic
                # sentence is for a refused action, not for a drive that has stopped (item P).
                alerts.append({
                    "pre": "آخر نسخة احتياطية ناجحة منذ",
                    "value": last_success_days,
                    "post": "أيام." if last_success_days <= 10 else "يومًا.",
                    "link": "/settings/backup", "link_label": "فتح النسخ الاحتياطي ←",
                    "danger": True,
                })
            last_run = db.scalars(
                select(BackupRun).order_by(BackupRun.created_at.desc(), BackupRun.id.desc()).limit(1)
            ).first()
            if last_run is not None and last_run.status == "failed":
                alerts.append({
                    "pre": "فشلت آخر محاولة نسخ احتياطي؛ راجع صفحة النسخ الاحتياطي.",
                    "value": None, "post": "",
                    "link": "/settings/backup", "link_label": "فتح النسخ الاحتياطي ←",
                })
        # Six-month mini-charts (approved UI batch): posted payroll totals and
        # approved attended days per month. Month-scoped counts keep this
        # portable and cheap.
        def _month_add(d: date, n: int) -> date:
            m = d.month - 1 + n
            return date(d.year + m // 12, m % 12 + 1, 1)

        month_zero = today_cairo().replace(day=1)
        chart_payroll = []
        chart_attendance = []
        for i in range(-5, 1):
            m_start = _month_add(month_zero, i)
            m_end = _month_add(month_zero, i + 1)
            payroll_total = db.scalar(
                select(func.coalesce(func.sum(PayrollItem.net_pay), 0))
                .select_from(PayrollItem)
                .join(PayrollRun, PayrollRun.id == PayrollItem.payroll_run_id)
                .where(
                    PayrollRun.status.in_(["approved", "closed"]),
                    PayrollRun.period_start >= m_start,
                    PayrollRun.period_start < m_end,
                )
            ) or 0
            attended_days = db.scalar(
                select(func.count(AttendanceDailyRecord.id)).where(
                    AttendanceDailyRecord.status == "approved",
                    AttendanceDailyRecord.worked_minutes > 0,
                    AttendanceDailyRecord.work_date >= m_start,
                    AttendanceDailyRecord.work_date < m_end,
                )
            ) or 0
            label = m_start.strftime("%Y-%m")
            chart_payroll.append({"label": label, "value": float(payroll_total)})
            chart_attendance.append({"label": label, "value": int(attended_days)})
        charts = {
            "payroll": chart_payroll,
            "attendance": chart_attendance,
            "payroll_max": max((c["value"] for c in chart_payroll), default=0) or 1,
            "attendance_max": max((c["value"] for c in chart_attendance), default=0) or 1,
        }
        missing_fingerprint = db.scalar(
            select(func.count(Employee.id)).where(
                Employee.status == "active",
                (Employee.fingerprint_id.is_(None)) | (Employee.fingerprint_id == ""),
            )
        ) or 0
        if missing_fingerprint:
            alerts.append({
                "pre": "موظفون نشطون بدون رقم بصمة:",
                "value": missing_fingerprint, "post": "",
                "link": "/employees", "link_label": "فتح الموظفين ←",
            })
        return templates.TemplateResponse(
            request=request, name="dashboard.html",
            context={
                "app_name": settings.app_name,
                "admin": admin.display_name or admin.username,
                "csrf_token": get_csrf_token(request),
                "metrics": metrics,
                "alerts": alerts,
                "charts": charts,
                "backup_days": last_success_days,
            },
        )


# Fixed, per-language route errors for the AI assistant. Exception text is never rendered: it can
# carry Arabic business detail, hosts, SQL or paths and would mix UI languages.
_AI_ROUTE_ERRORS = {
    "prepare": {
        "ar": "لم يتم إعداد العملية. راجع الأمر وحاول مرة أخرى.",
        "en": "The operation could not be prepared. Check the command and try again.",
        "zh": "无法准备该操作。请检查指令后重试。",
    },
    "hr_query": {
        "ar": "تعذر قراءة بيانات الموارد البشرية المطلوبة.",
        "en": "Could not read the required HR data.",
        "zh": "无法读取所需的人力资源数据。",
    },
    "review": {
        "ar": "تغيرت البيانات. جهز معاينة جديدة.",
        "en": "Data changed. Prepare a new preview.",
        "zh": "数据已变更。请重新生成预览。",
    },
    "review_required": {
        "ar": "راجع التفاصيل قبل التأكيد.",
        "en": "Review the details before confirming.",
        "zh": "确认前请先查看详情。",
    },
    "approve": {
        "ar": "لم يتم تنفيذ العملية. جهز معاينة جديدة وراجعها قبل التأكيد.",
        "en": "The operation was not carried out. Prepare a new preview and review it before confirming.",
        "zh": "该操作未执行。请重新生成预览并在确认前查看。",
    },
    "reject": {
        "ar": "لم يتم رفض العملية.",
        "en": "The operation was not rejected.",
        "zh": "未能拒绝该操作。",
    },
}


def _write_identity(request, admin) -> dict:
    """The identity tuple a money-path write needs: who, which session, which restore epoch.

    Mo, 5 Dec 2026 00:51-00:52 : a leave confirmed in a new year must carry the identity the gate checks, and
    the AI confirm action must carry the same identity as the route, so both paths are refused the same way."""
    try:
        session = request.session
    except Exception:
        session = {}
    try:
        session_id = session.get('admin_session_id')
        session_version = session.get('admin_session_version')
    except AttributeError:
        session_id = session_version = None
    return dict(actor_id=getattr(admin, 'id', None), session_id=session_id, session_version=session_version,
                expected_epoch=getattr(getattr(request, 'state', None), 'restore_epoch', None))


def _ai_route_error(code: str, language: str) -> str:
    return _AI_ROUTE_ERRORS[code].get(language) or _AI_ROUTE_ERRORS[code]["ar"]


_AI_ROUTE_PREFIX = {
    "prepare": {"ar": "لم يتم إعداد العملية", "en": "The operation could not be prepared", "zh": "无法准备该操作"},
    "hr_query": {"ar": "تعذر قراءة بيانات الموارد البشرية المطلوبة", "en": "Could not read the required HR data",
                 "zh": "无法读取所需的人力资源数据"},
    "review": {"ar": "تغيرت البيانات", "en": "Data changed", "zh": "数据已变更"},
    "approve": {"ar": "لم يتم تنفيذ العملية", "en": "The operation was not carried out", "zh": "该操作未执行"},
    "reject": {"ar": "لم يتم رفض العملية", "en": "The operation was not rejected", "zh": "未能拒绝该操作"},
}


def _ai_failure(exc: BaseException, code: str, language: str) -> str:
    """Known, localized reason when the failure is an allowlisted refusal; otherwise the fixed generic text."""
    return safe_failure_message(exc, _AI_ROUTE_PREFIX[code].get(language) or _AI_ROUTE_PREFIX[code]["ar"],
                                _ai_route_error(code, language), language)


@app.get("/ai", response_class=HTMLResponse)
def ai_page(request: Request, admin: AdminAccount = Depends(require_system_admin)):
    return templates.TemplateResponse(
        request=request,
        name="ai.html",
        context={
            "admin": admin.display_name or admin.username,
            "csrf_token": get_csrf_token(request),
            "status": local_model_status(request.state.language),
            "model_state": local_model_state(request.state.language),
            "scan": build_smart_scan(request.state.language),
            "question": "",
            "answer": None,
            "memory": recent_memory(admin.username),
            "ui_language": request.state.language,
        },
    )


@app.post("/ai", response_class=HTMLResponse, dependencies=[Depends(csrf_protect)])
def ai_ask(
    request: Request,
    question: str = Form(...),
    intent: str = Form(""),
    admin: AdminAccount = Depends(require_system_admin),
):
    question = question.strip()
    if not question or len(question) > 2000:
        raise HTTPException(status_code=400, detail=_translate_text("اكتب أمرًا أو سؤالًا من 1 إلى 2000 حرف.", request.state.language))

    pending = None
    answer = None
    answer_origin = "system"   # every route except a generated model answer is calculated by the system
    suggestions: list[dict] = []
    answer_language = request.state.language
    # Fetch the thread before the gateway persists this turn, so the template
    # does not render the current exchange twice (once from memory, once as
    # the live question/answer bubbles).
    history = recent_memory(admin.username)
    if is_command_request(question):
        try:
            result = prepare_command(question, admin.username, language=request.state.language)
            pending = {
                "token": result["token"],
                "summary": result["summary"],
                "plan": result["plan"],
                "old_values": result.get("old_values", {}),
                "new_values": result.get("new_values", {}),
                "risks": result.get("risks", []),
                "expires_at": result["expires_at"].isoformat(),
            }
            answer = _translate_text("تم إعداد خطة التنفيذ. لن يتم أي تعديل قبل موافقتك الصريحة.", request.state.language)
        except (RuntimeError, ValueError, SQLAlchemyError) as exc:
            answer = _ai_failure(exc, "prepare", request.state.language)
    else:
        with SessionLocal() as db:
            context = {
                "metrics": {
                    "active_employees": db.scalar(select(func.count(Employee.id)).where(Employee.status == "active")) or 0,
                    "former_employees": db.scalar(select(func.count(Employee.id)).where(Employee.status.notin_(["active", "incomplete"]))) or 0,
                    "attendance_review": db.scalar(select(func.count(AttendanceDailyRecord.id)).where(
                        AttendanceDailyRecord.status.in_(["needs_review", "ready_for_review"])
                    )) or 0,
                    "leave_drafts": db.scalar(select(func.count(LeaveRecord.id)).where(LeaveRecord.status == "draft")) or 0,
                    "advance_pending": db.scalar(select(func.count(AdvanceRequest.id)).where(
                        AdvanceRequest.status == "pending"
                    )) or 0,
                    "payroll_drafts": db.scalar(select(func.count(PayrollRun.id)).where(
                        PayrollRun.status.in_(["draft", "reopened"])
                    )) or 0,
                }
            }
        decision = ai_intent_router.Decision("none")
        chosen = intent.strip() if isinstance(intent, str) else ""  # direct callers may pass a Form default
        if chosen and chosen not in ai_intent_router.READ_INTENTS:
            chosen = ""  # forged or unknown value: ignore it
        if not chosen and not is_structured_hr_query(question):
            decision = ai_intent_router.decide(question)
        if chosen or is_structured_hr_query(question) or decision.kind == "run":
            try:
                if chosen:
                    answer = answer_for_intent(chosen, question, language=request.state.language)
                elif decision.kind == "run":
                    answer = (ai_intent_router.understood_as(decision.intent, request.state.language) + "\n"
                              + answer_for_intent(decision.intent, question, language=request.state.language))
                else:
                    answer = answer_structured_hr_query(question, language=request.state.language)
            except (RuntimeError, ValueError, SQLAlchemyError) as exc:
                answer = _ai_failure(exc, "hr_query", request.state.language)
        elif decision.kind == "suggest":
            answer = ai_intent_router.suggest_title(request.state.language)
            suggestions = [{"intent": k, "label": ai_intent_router.label(k, request.state.language)}
                           for k, _ in decision.candidates]
        else:
            try:
                answer, answer_origin = ask_local_model_labeled(question, context, language=request.state.language)
            except RuntimeError:
                answer = local_fallback_answer(question, context, language=request.state.language)
                answer_origin = ""   # canned fallback text is system-written, not a calculation: no chip

    if answer is not None and pending is None and not suggestions:
        record_exchange(admin.username, question, answer, language=answer_language, origin=answer_origin or None)
    return templates.TemplateResponse(
        request=request,
        name="ai.html",
        context={
            "admin": admin.display_name or admin.username,
            "csrf_token": get_csrf_token(request),
            "status": local_model_status(request.state.language),
            "model_state": local_model_state(request.state.language),
            "scan": build_smart_scan(request.state.language),
            "question": question,
            "answer": answer,
            "answer_origin": answer_origin if (answer is not None and pending is None and not suggestions) else "",
            "suggestions": suggestions,
            "answer_language": answer_language,
            "pending": pending,
            "memory": history,
            "ui_language": request.state.language,
        },
    )


@app.post("/ai/review", response_class=HTMLResponse, dependencies=[Depends(csrf_protect)])
def ai_review(request: Request, token: str = Form(...),
              admin: AdminAccount = Depends(require_system_admin)):
    try:
        pending = review_command(token.strip(), admin.username, request.state.language)
        answer = None
    except (RuntimeError, ValueError, SQLAlchemyError) as exc:
        pending = None
        answer = _ai_failure(exc, "review", request.state.language)
    return templates.TemplateResponse(request=request, name="ai.html", context={
        "admin": admin.display_name or admin.username, "csrf_token": get_csrf_token(request),
        "status": local_model_status(request.state.language),
            "model_state": local_model_state(request.state.language), "scan": build_smart_scan(request.state.language),
        "question": "", "answer": answer, "answer_language": request.state.language,
        "pending": pending, "memory": recent_memory(admin.username), "ui_language": request.state.language})


@app.post("/ai/approve", response_class=HTMLResponse, dependencies=[Depends(csrf_protect)])
@takes_exclusive_credential_gate
def ai_approve(
    request: Request,
    token: str = Form(...),
    review_receipt: str = Form(""),
    human_coverage_confirmed: str = Form(""),
    zh_confirmed: str = Form(""),
    admin: AdminAccount = Depends(require_system_admin),
):
    history = recent_memory(admin.username)
    try:
        if not verify_review_receipt(token.strip(), admin.username, review_receipt):
            raise LocalizedValueError(_ai_route_error("review_required", request.state.language), request.state.language)
        answer = approve_command(token.strip(), admin.username, language=request.state.language,
                                 identity=_write_identity(request, admin),
                                 human_coverage_confirmed=human_coverage_confirmed == "confirmed",
                                 zh_confirmed=zh_confirmed == "confirmed")
        # structured execution results render fully in the UI language
        answer_language = request.state.language
    except (RuntimeError, ValueError, SQLAlchemyError) as exc:
        answer = _ai_failure(exc, "approve", request.state.language)
        answer_language = request.state.language
    return templates.TemplateResponse(
        request=request,
        name="ai.html",
        context={
            "admin": admin.display_name or admin.username,
            "csrf_token": get_csrf_token(request),
            "status": local_model_status(request.state.language),
            "model_state": local_model_state(request.state.language),
            "scan": build_smart_scan(request.state.language),
            "question": "",
            "answer": answer,
            "answer_language": answer_language,
            "pending": None,
            "memory": history,
            "ui_language": request.state.language,
        },
    )


@app.post("/ai/reject", response_class=HTMLResponse, dependencies=[Depends(csrf_protect)])
def ai_reject(
    request: Request,
    token: str = Form(...),
    admin: AdminAccount = Depends(require_system_admin),
):
    history = recent_memory(admin.username)
    try:
        answer = reject_command(token.strip(), admin.username, language=request.state.language)
        answer_language = request.state.language
    except (RuntimeError, ValueError, SQLAlchemyError) as exc:
        answer = _ai_failure(exc, "reject", request.state.language)
        answer_language = request.state.language
    return templates.TemplateResponse(
        request=request,
        name="ai.html",
        context={
            "admin": admin.display_name or admin.username,
            "csrf_token": get_csrf_token(request),
            "status": local_model_status(request.state.language),
            "model_state": local_model_state(request.state.language),
            "scan": build_smart_scan(request.state.language),
            "question": "",
            "answer": answer,
            "answer_language": answer_language,
            "pending": None,
            "memory": history,
            "ui_language": request.state.language,
        },
    )


@app.get("/security-roster", response_class=HTMLResponse)
def security_roster_page(
    request: Request,
    admin: AdminAccount = Depends(require_attendance_read),
):
    # Item 86: simple list of the confirmed security shifts for the coming
    # week under the upload form; read-only, no workflow change.
    # Established business timezone convention: CAIRO_TZ (as used app-wide).
    week_start = datetime.now(CAIRO_TZ).date()
    week_end = week_start + timedelta(days=7)
    with SessionLocal() as db:
        upcoming = db.execute(
            select(SecurityShiftAssignment, Employee, ShiftPattern)
            .join(Employee, Employee.id == SecurityShiftAssignment.employee_id)
            .join(ShiftPattern, ShiftPattern.id == SecurityShiftAssignment.shift_pattern_id)
            .where(SecurityShiftAssignment.work_date >= week_start)
            .where(SecurityShiftAssignment.work_date <= week_end)
            .order_by(SecurityShiftAssignment.work_date, ShiftPattern.start_time, Employee.full_name)
        ).all()
    upcoming_days = []
    for assignment, employee, pattern in upcoming:
        if not upcoming_days or upcoming_days[-1]["work_date"] != assignment.work_date:
            upcoming_days.append({"work_date": assignment.work_date, "rows": []})
        upcoming_days[-1]["rows"].append({
            "employee_name": employee.full_name,
            "employee_code": employee.code,
            "pattern_name": pattern.name,
            "start_time": pattern.start_time,
            "end_time": pattern.end_time,
        })
    return templates.TemplateResponse(
        request=request,
        name="security_roster.html",
        context={"upload_limit": upload_limit_parts(SECURITY_ROSTER_MAX_BYTES), 
            "admin": admin.display_name or admin.username,
            "csrf_token": get_csrf_token(request),
            "days": [],
            "issues": [],
            "error": None,
            "filename": None,
            "upcoming_days": upcoming_days,
            "upcoming_count": len(upcoming),
            "week_start": week_start,
            "week_end": week_end,
        },
    )


def _stage_security_roster(raw: bytes, request: Request) -> str:
    SECURITY_ROSTER_STAGING_DIR.mkdir(parents=True, exist_ok=True)
    try:
        SECURITY_ROSTER_STAGING_DIR.chmod(0o700)
    except OSError as exc:
        logging.getLogger(__name__).warning("the roster staging directory could not be restricted: %s", exc)
    now = time_module.time()
    _cleanup_expired_security_roster_files(now)
    token = secrets.token_urlsafe(32)
    path = SECURITY_ROSTER_STAGING_DIR / f"{token}.xlsx"
    path.write_bytes(raw)
    try:
        path.chmod(0o600)
    except OSError as exc:
        logging.getLogger(__name__).warning("a staged roster file could not be restricted to its owner: %s", exc)
    request.session["security_roster_stage"] = token
    return token


def _load_staged_security_roster(token: str, request: Request) -> bytes:
    expected = request.session.get("security_roster_stage")
    if not isinstance(expected, str) or not secrets.compare_digest(expected, token):
        raise HTTPException(status_code=403, detail="انتهت صلاحية معاينة الملف. ارفع الملف مرة أخرى.")
    if not token or any(ch not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for ch in token):
        raise HTTPException(status_code=400, detail="رمز المعاينة غير صالح.")
    path = SECURITY_ROSTER_STAGING_DIR / f"{token}.xlsx"
    try:
        if time_module.time() - path.stat().st_mtime > SECURITY_ROSTER_STAGING_TTL_SECONDS:
            path.unlink(missing_ok=True)
            raise HTTPException(status_code=410, detail="انتهت صلاحية معاينة الملف. ارفع الملف مرة أخرى.")
        raw = path.read_bytes()
    except FileNotFoundError:
        raise HTTPException(status_code=410, detail="ملف المعاينة غير موجود. ارفع الملف مرة أخرى.")
    if len(raw) > SECURITY_ROSTER_MAX_BYTES:
        path.unlink(missing_ok=True)
        raise HTTPException(status_code=413, detail="حجم ملف جدول الأمن غير صالح.")
    return raw


def _clear_staged_security_roster(token: str, request: Request) -> None:
    if request.session.get("security_roster_stage") == token:
        request.session.pop("security_roster_stage", None)
    if token and all(ch in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for ch in token):
        (SECURITY_ROSTER_STAGING_DIR / f"{token}.xlsx").unlink(missing_ok=True)


def _read_security_roster_upload(upload: UploadFile) -> bytes:
    filename = (upload.filename or "").strip()
    if not filename.lower().endswith(".xlsx"):
        raise HTTPException(status_code=400, detail="يرجى رفع ملف Excel بصيغة .xlsx.")
    raw = upload.file.read(SECURITY_ROSTER_MAX_BYTES + 1)
    if not raw:
        raise HTTPException(status_code=400, detail="الملف فارغ.")
    if len(raw) > SECURITY_ROSTER_MAX_BYTES:
        raise HTTPException(status_code=413, detail="حجم ملف جدول الأمن أكبر من الحد المسموح. أعد تصديره أصغر ثم ارفعه من جديد.")
    return raw


def _security_roster_aliases(db):
    from sqlalchemy import select
    from app.models import Employee
    from app.security_department import resolve_security_department
    department = resolve_security_department(db)
    if department is None:
        raise ValueError("security_department_not_configured")
    employees = db.scalars(select(Employee).where(
        Employee.department_id == department.id,
        Employee.status == "active",
    ).order_by(Employee.id)).all()
    if len(employees) < 2:
        raise ValueError("security_department_must_have_at_least_two_active_employees")
    aliases = {}
    normalized_owners = {}
    for employee in employees:
        for value in (employee.full_name, employee.code, employee.fingerprint_id):
            if not value:
                continue
            key = " ".join(str(value).casefold().split())
            owner = normalized_owners.get(key)
            if owner is not None and owner != employee.id:
                raise ValueError("security_employee_identifiers_are_ambiguous_for_excel_mapping")
            normalized_owners[key] = employee.id
            aliases[str(value)] = employee.id
    if len({value for value in aliases.values()}) < 2:
        raise ValueError("security_employee_identifiers_must_resolve_to_at_least_two_employees")
    return aliases


def _attendance_employee_aliases(db):
    employees = db.scalars(select(Employee).where(Employee.status != "incomplete").order_by(Employee.id)).all()
    try:
        # Owner decision (Mo, 29 Nov 2026 09:13:53, "1" quoting question 16): a shared full name no longer blocks the import (its rows stay unmatched);
        # a shared employee code or fingerprint number still does.
        aliases, _name_clashes = build_aliases((e.id, e.code, e.fingerprint_id, e.full_name) for e in employees)
    except StrongAliasClash as exc:
        error = ValueError("employee_identifiers_are_ambiguous_for_attendance_import")
        by_id = {e.id: e for e in employees}
        error.employees = [(by_id[i].full_name, by_id[i].code) for i in exc.employee_ids if i in by_id]
        raise error from exc
    if not aliases:
        raise ValueError("no_employee_identifiers_configured")
    return aliases


# The sentence lives once, in the reason table, with its four limits read from the parser's own constants. This name
# stays because the import screen's test reads it.
ATTENDANCE_UPLOAD_ERRORS = {"attendance_file_limits": REASONS["attendance_file_limits"][0]}


def _megabytes(size_bytes: int) -> str:
    """A byte limit as the page states it. The formatting lives in app.upload_limits so every screen states it alike."""
    return megabytes_text(size_bytes)


def _read_attendance_upload(upload: UploadFile) -> bytes:
    filename = (upload.filename or "").strip()
    if Path(filename).suffix.casefold() not in {".xls", ".xlsx", ".csv"}:
        raise HTTPException(status_code=400, detail="يرجى رفع ملف حضور بصيغة CSV أو XLS أو XLSX.")
    raw = upload.file.read(ATTENDANCE_UPLOAD_MAX_BYTES + 1)
    if not raw:
        raise HTTPException(status_code=400, detail="الملف فارغ.")
    if len(raw) > ATTENDANCE_UPLOAD_MAX_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"حجم ملف الحضور يجب ألا يتجاوز {_megabytes(ATTENDANCE_UPLOAD_MAX_BYTES)} ميجابايت.",
        )
    return raw


@app.get("/attendance/import/{batch_id}/download")
def attendance_import_download(
    batch_id: int,
    admin: AdminAccount = Depends(require_attendance_read),
):
    """Return the exact original workbook retained with an attendance import batch."""
    with SessionLocal() as db:
        batch = db.get(AttendanceImportBatch, batch_id)
        if batch is None:
            raise HTTPException(status_code=404, detail="ملف الاستيراد غير موجود.")
        if not batch.original_file_bytes:
            raise HTTPException(
                status_code=410,
                detail="الملف الأصلي لهذه الدفعة لم يُحفظ في النسخة القديمة من النظام.",
            )
        suffix = Path(batch.original_filename).suffix.casefold()
        media_type = (
            "text/csv; charset=utf-8" if suffix == ".csv"
            else "application/vnd.ms-excel" if suffix == ".xls"
            else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        from urllib.parse import quote
        filename = quote(Path(batch.original_filename).name)
        return Response(
            content=bytes(batch.original_file_bytes),
            media_type=media_type,
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
        )


@app.get("/attendance/import", response_class=HTMLResponse)
def attendance_import_page(
    request: Request,
    admin: AdminAccount = Depends(require_attendance_read),
):
    grid_year, grid_month = _grid_month_defaults()
    return templates.TemplateResponse(
        request=request,
        name="attendance_import.html",
        context={"admin": admin.display_name or admin.username, "csrf_token": get_csrf_token(request),
                 "error": None, "batch": None, "issues": [],
                 "grid_year": grid_year, "grid_month": grid_month, "month_choices": _month_choices(),
                 "upload_limit": upload_limit_parts(ATTENDANCE_UPLOAD_MAX_BYTES)},
    )


def _grid_month_defaults():
    """The month the upload form opens on: the current month in the hotel's own time."""
    from app.models import CAIRO_TZ

    today = datetime.now(CAIRO_TZ)
    return today.year, today.month


def _month_choices():
    """The twelve months as the page writes them, so the choice reads in the page's own language."""
    from app.report_builder import _AR_MONTHS

    return tuple((number, _AR_MONTHS[number - 1]) for number in range(1, 13))


def _grid_month_from_form(year_text, month_text):
    """(year, month) the caller named, or (None, None) when either is missing or not a number.

    The reader refuses a month it was not told, so an unreadable pair is the same answer as no pair: the
    screen asks for the month instead of the reader inferring one from the file.
    """
    try:
        return int(str(year_text).strip()), int(str(month_text).strip())
    except (TypeError, ValueError):
        return None, None


@app.post("/attendance/import", response_class=HTMLResponse, dependencies=[Depends(csrf_protect)])
def attendance_import_upload(
    request: Request,
    source_type: str = Form(...),
    file: UploadFile = File(...),
    grid_year: str = Form(""),
    grid_month: str = Form(""),
    admin: AdminAccount = Depends(require_attendance_write),
):
    context = {
        "admin": admin.display_name or admin.username, "csrf_token": get_csrf_token(request),
        "error": None, "batch": None, "issues": [],
        "grid_year": grid_year, "grid_month": grid_month, "month_choices": _month_choices(),
        "upload_limit": upload_limit_parts(ATTENDANCE_UPLOAD_MAX_BYTES),
    }
    try:
        if source_type not in {"program_report", "fingerprint"}:
            raise ValueError("unsupported_attendance_source_type")
        raw = _read_attendance_upload(file)
        filename = file.filename or "attendance.xlsx"
        # The file's own shape decides which reader reads it, not the type chosen on the form and not the file
        # name: the monthly register is not a punch export, and the punch importer's "headers not found" was a
        # sentence about a file this is not. Nothing is written on this path; the punch importer below is
        # untouched for the two shapes it owns.
        shape = month_grid_shape(raw)
        punch_refused_shape = False
        if shape == 'grid':
            # The punch shapes are older and narrower than the register, and a fingerprint export carries its own row
            # of day numbers: asking only the grid's question took the fingerprint file away from the importer that
            # reads it and answered 400 on an upload that had imported before (12 Dec 2026). So the punch importer is
            # asked first, and its own refusal is the signal: a workbook it cannot place is the register's. The read
            # is rolled back either way and nothing is written on this path.
            try:
                with SessionLocal() as probe:
                    parse_attendance_workbook(raw, filename, source_type, _attendance_employee_aliases(probe))
            except ValueError as exc:
                if str(exc) != 'attendance_headers_not_found':
                    raise
                punch_refused_shape = True
        if shape == 'grid' and punch_refused_shape:
            year, month = _grid_month_from_form(grid_year, grid_month)
            with SessionLocal() as db:
                context["grid"] = build_grid_view(db, raw, source_identity=filename, year=year, month=month)
            return templates.TemplateResponse(
                request=request, name="attendance_month_grid.html", context=context,
                status_code=200 if context["grid"]["verdict"] == 'importable' else 400,
            )
        with SessionLocal.begin() as db:
            aliases = _attendance_employee_aliases(db)
            parsed = parse_attendance_workbook(raw, filename, source_type, aliases)
            batch = persist_attendance_import(
                db, file_bytes=raw, filename=filename,
                parsed=parsed, actor=admin.username,
            )
            context.update({
                "batch": {
                    "id": batch.id, "source_type": batch.source_type,
                    "period_start": batch.period_start, "period_end": batch.period_end,
                    "row_count": batch.row_count, "issue_count": batch.issue_count,
                    "status": batch.status,
                },
                "issues": parsed["issues"],
            })
    except (ValueError, KeyError) as exc:
        # The sentence lives once, in the reason table: a second copy here is the copy that goes stale.
        language = getattr(request.state, "language", "ar")
        context["error"] = attendance_reason(exc, language) or reason_text(str(exc), language)
        return templates.TemplateResponse(
            request=request, name="attendance_import.html", context=context, status_code=400
        )
    return templates.TemplateResponse(
        request=request, name="attendance_import.html", context=context
    )


def _attendance_import_batch_options():
    with SessionLocal() as db:
        return db.scalars(
            select(AttendanceImportBatch)
            .where(AttendanceImportBatch.status == "parsed")
            .order_by(AttendanceImportBatch.created_at.desc(), AttendanceImportBatch.id.desc())
            .limit(50)
        ).all()


@app.get("/attendance/import/{batch_id}/issues", response_class=HTMLResponse)
def attendance_import_issues_page(
    request: Request,
    batch_id: int,
    admin: AdminAccount = Depends(require_attendance_read),
):
    with SessionLocal() as db:
        batch = db.get(AttendanceImportBatch, batch_id)
        if batch is None:
            raise HTTPException(status_code=404, detail="دفعة الاستيراد غير موجودة.")
        issues = db.scalars(
            select(AttendanceImportIssue)
            .where(AttendanceImportIssue.import_batch_id == batch_id)
            .order_by(AttendanceImportIssue.source_row, AttendanceImportIssue.id)
        ).all()
        employees = db.scalars(select(Employee).where(Employee.status != "incomplete").order_by(Employee.full_name, Employee.id)).all()
    return templates.TemplateResponse(
        request=request,
        name="attendance_import_issues.html",
        context={
            "admin": admin.display_name or admin.username, "csrf_token": get_csrf_token(request),
            "batch": batch, "issues": issues, "employees": employees, "error": None,
        },
    )


@app.post(
    "/attendance/import/{batch_id}/issues/{issue_id}/resolve",
    response_class=HTMLResponse,
    dependencies=[Depends(csrf_protect)],
)
def attendance_import_issue_resolve(
    request: Request,
    batch_id: int,
    issue_id: int,
    employee_id: int = Form(...),
    admin: AdminAccount = Depends(require_attendance_write),
):
    try:
        with SessionLocal.begin() as db:
            issue = db.get(AttendanceImportIssue, issue_id)
            if issue is None or issue.import_batch_id != batch_id:
                raise ValueError("attendance_import_issue_not_found")
            resolve_unknown_attendance_employee(
                db, issue_id=issue_id, employee_id=employee_id, actor=admin.username
            )
    except ValueError as exc:
        with SessionLocal() as db:
            batch = db.get(AttendanceImportBatch, batch_id)
            issues = db.scalars(
                select(AttendanceImportIssue)
                .where(AttendanceImportIssue.import_batch_id == batch_id)
                .order_by(AttendanceImportIssue.source_row, AttendanceImportIssue.id)
            ).all() if batch else []
            employees = db.scalars(select(Employee).where(Employee.status != "incomplete").order_by(Employee.full_name, Employee.id)).all()
        return templates.TemplateResponse(
            request=request,
            name="attendance_import_issues.html",
            context={
                "admin": admin.display_name or admin.username, "csrf_token": get_csrf_token(request),
                "batch": batch, "issues": issues, "employees": employees,
                "error": reason_for(exc, request),
            },
            status_code=400,
        )
    return RedirectResponse(f"/attendance/import/{batch_id}/issues", status_code=303)


@app.get("/attendance/reconcile", response_class=HTMLResponse)
def attendance_reconcile_page(
    request: Request,
    admin: AdminAccount = Depends(require_attendance_read),
):
    batches = _attendance_import_batch_options()
    return templates.TemplateResponse(
        request=request,
        name="attendance_reconcile.html",
        context={
            "admin": admin.display_name or admin.username, "csrf_token": get_csrf_token(request),
            "batches": batches, "error": None, "summary": None,
        },
    )


@app.post("/attendance/reconcile", response_class=HTMLResponse, dependencies=[Depends(csrf_protect)])
def attendance_reconcile_upload(
    request: Request,
    program_batch_id: int = Form(...),
    fingerprint_batch_id: int = Form(...),
    period_start: str = Form(...),
    period_end: str = Form(...),
    admin: AdminAccount = Depends(require_attendance_write),
):
    context = {
        "admin": admin.display_name or admin.username, "csrf_token": get_csrf_token(request),
        "batches": _attendance_import_batch_options(), "error": None, "summary": None,
    }
    try:
        selected_start = date.fromisoformat(period_start)
        selected_end = date.fromisoformat(period_end)
        with SessionLocal.begin() as db:
            summary = prepare_and_persist_monthly_reconciliation(
                db,
                program_batch_id=program_batch_id,
                fingerprint_batch_id=fingerprint_batch_id,
                period_start=selected_start,
                period_end=selected_end,
                actor=admin.username,
            )
        context["summary"] = summary
    except (ValueError, KeyError) as exc:
        context["error"] = reason_for(exc, request)
        return templates.TemplateResponse(
            request=request, name="attendance_reconcile.html",
            context=context, status_code=400,
        )
    return templates.TemplateResponse(
        request=request, name="attendance_reconcile.html", context=context
    )


@app.get("/attendance/review", response_class=HTMLResponse)
def attendance_review_page(
    request: Request,
    page: int = 1,
    month_id: int | None = None,
    admin: AdminAccount = Depends(require_attendance_read),
):
    page_size = 100
    page = max(1, page)
    pending_filter = AttendanceDailyRecord.status.in_(["ready_for_review", "needs_review"])
    with SessionLocal() as db:
        # Decision 13: a month link on this screen filters the table to that month, not only the bulk scope.
        selected_month = None
        if month_id is not None:
            try:
                selected_month = resolve_bulk_month(db, month_id)
            except ValueError:
                selected_month = None
        month_filter = []
        if selected_month is not None:
            month_filter = [AttendanceDailyRecord.work_date >= selected_month.period_start,
                            AttendanceDailyRecord.work_date <= selected_month.period_end]
        total_records = db.scalar(
            select(func.count()).select_from(AttendanceDailyRecord).where(pending_filter, *month_filter)
        ) or 0
        total_pages = max(1, (total_records + page_size - 1) // page_size)
        page = min(page, total_pages)
        rows = db.execute(
            select(AttendanceDailyRecord, Employee)
            .join(Employee, Employee.id == AttendanceDailyRecord.employee_id)
            .where(pending_filter, *month_filter)
            .order_by(AttendanceDailyRecord.work_date, Employee.full_name, AttendanceDailyRecord.id)
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
        status_counts = dict(
            db.execute(
                select(AttendanceDailyRecord.status, func.count())
                .where(pending_filter, *month_filter)
                .group_by(AttendanceDailyRecord.status)
            ).all()
        )
        records = []
        from app.department_mismatch_review import (
            notes_payload,
            rest_day_decisions_apply,
            rest_day_state,
        )

        _day_dates = {record.work_date for record, _ in rows}
        _holiday_dates = set(db.scalars(select(LeaveHoliday.holiday_date).where(
            LeaveHoliday.holiday_date.in_(_day_dates))).all()) if _day_dates else set()
        for record, employee in rows:
            # Manual HR evidence is the latest explicit correction and must
            # be visible as the default review proposal, without replacing raw punches.
            suggested_in, suggested_out = suggested_clock_pair(record)
            records.append({
                "id": record.id, "employee": employee.full_name,
                "employee_code": employee.code, "work_date": record.work_date,
                "scheduled_start_at": record.scheduled_start_at,
                "scheduled_end_at": record.scheduled_end_at,
                "program_clock_in": record.program_clock_in,
                "program_clock_out": record.program_clock_out,
                "fingerprint_in": record.first_clock_in,
                "fingerprint_out": record.last_clock_out,
                "manual_clock_in": record.manual_clock_in,
                "manual_clock_out": record.manual_clock_out,
                "manual_entry_reason": record.manual_entry_reason,
                "manual_entered_by": record.manual_entered_by,
                "manual_entered_at": record.manual_entered_at,
                "suggested_clock_in": suggested_in,
                "suggested_clock_out": suggested_out,
                "worked_minutes": record.worked_minutes,
                "status": record.status, "review_notes": record.review_notes,
                "review_notes_display": _attendance_notes_display(record.review_notes, request.state.language),
                # The three rest-day decisions are offered on a rest day only, never on a leave day (11 Dec 2026).
                "rest_day": rest_day_decisions_apply(
                    payload=notes_payload(record.review_notes), official_holiday=record.work_date in _holiday_dates),
                # A day whose notes are not this app's payload cannot be called a rest day: the screen says so and
                # links to the two sources that would settle it (11 Dec 2026).
                "rest_day_unknown": rest_day_state(
                    payload=notes_payload(record.review_notes),
                    official_holiday=record.work_date in _holiday_dates) == 'unknown',
            })
        from app.attendance_match_marks import matched_day_marks
        _marks = matched_day_marks(db, [(r.employee_id, r.work_date) for r, _ in rows])
        for _rec, (_r, _e) in zip(records, rows):
            _rec["match_mark"] = _marks.get((_r.employee_id, _r.work_date))
        # Item 52: the bulk action commits every ready record with a complete
        # suggested pair — the page lists that exact set with its times so the
        # reviewer inspects precisely what will be approved, and the digest
        # token is re-verified inside the locked approval transaction.
        # One bulk approval is scoped to ONE month under review: with two or more the reviewer picks it.
        bulk_months = bulk_month_choices(db)
        try:
            bulk_pairs, bulk_scope_token = bulk_approval_scope(db, month_id)
            bulk_month_required = False
        except ValueError:
            bulk_pairs, bulk_scope_token, bulk_month_required = [], "", True
        bulk_month = resolve_bulk_month(db, month_id) if not bulk_month_required else None
        bulk_employee_ids = {record.employee_id for record, _, _ in bulk_pairs}
        bulk_employees = {
            e.id: e for e in db.scalars(
                select(Employee).where(Employee.id.in_(bulk_employee_ids))
            ).all()
        } if bulk_employee_ids else {}
        bulk_rows = [{
            "id": record.id,
            "employee": bulk_employees[record.employee_id].full_name if record.employee_id in bulk_employees else "—",
            "employee_code": bulk_employees[record.employee_id].code if record.employee_id in bulk_employees else "—",
            "work_date": record.work_date,
            "suggested_clock_in": clock_in,
            "suggested_clock_out": clock_out,
        } for record, clock_in, clock_out in bulk_pairs]
    employees = db.scalars(
        select(Employee).where(Employee.status == "active").order_by(Employee.full_name, Employee.id)
    ).all()
    return templates.TemplateResponse(
        request=request, name="attendance_review.html",
        context={"admin": admin.display_name or admin.username, "csrf_token": get_csrf_token(request),
                 "records": records, "employees": employees, "error": None, "page": page,
                 "total_pages": total_pages, "total_records": total_records,
                 "page_size": page_size,
                 "matching_count": len(bulk_rows),
                 "needs_review_count": status_counts.get("needs_review", 0),
                 "bulk_rows": bulk_rows,
                 "bulk_scope_token": bulk_scope_token,
                 "bulk_month_required": bulk_month_required,
                 "bulk_month_id": bulk_month.id if bulk_month is not None else "",
                 "selected_month_id": selected_month.id if selected_month is not None else "",
                 "bulk_months": [{"id": m.id, "period_start": m.period_start, "period_end": m.period_end} for m in bulk_months],
                 "bulk_approved": request.query_params.get("bulk_approved"),
                 "bulk_skipped": request.query_params.get("bulk_skipped"),
                 "bulk_stale": request.query_params.get("bulk_stale")},
    )


@app.post("/attendance/manual", response_class=HTMLResponse, dependencies=[Depends(csrf_protect)])
def attendance_manual_entry(
    request: Request,
    employee_id: int = Form(...),
    work_date: str = Form(...),
    clock_in: str = Form(...),
    clock_out: str = Form(...),
    reason: str = Form(...),
    admin: AdminAccount = Depends(require_attendance_write),
):
    try:
        entered_date = date.fromisoformat(work_date)
        entered_in = datetime.fromisoformat(clock_in)
        entered_out = datetime.fromisoformat(clock_out)
    except ValueError:
        raise HTTPException(status_code=400, detail="صيغة التاريخ أو الوقت غير صحيحة.") from None
    try:
        with SessionLocal.begin() as db:
            add_manual_attendance(
                db,
                employee_id=employee_id,
                work_date=entered_date,
                clock_in=entered_in,
                clock_out=entered_out,
                reason=reason,
                actor=admin.username,
            )
    except (ValueError, KeyError) as exc:
        raise HTTPException(status_code=400, detail=attendance_reason(exc, request.state.language) or known_reason(exc, request.state.language) or str(exc)) from exc
    return RedirectResponse("/attendance/review", status_code=303)


@app.post("/attendance/{record_id}/approve", response_class=HTMLResponse, dependencies=[Depends(csrf_protect)])
def attendance_approve(
    record_id: int,
    request: Request,
    clock_in: str = Form(...),
    clock_out: str = Form(...),
    reason: str = Form(...),
    admin: AdminAccount = Depends(require_attendance_write),
):
    try:
        approved_in = datetime.fromisoformat(clock_in)
        approved_out = datetime.fromisoformat(clock_out)
    except ValueError:
        raise HTTPException(status_code=400, detail="صيغة التاريخ أو الوقت غير صحيحة.") from None
    try:
        with SessionLocal.begin() as db:
            approve_attendance_day(
                db, record_id=record_id, clock_in=approved_in,
                clock_out=approved_out, actor=admin.username, reason=reason,
            )
    except (ValueError, KeyError) as exc:
        raise HTTPException(status_code=400, detail=attendance_reason(exc, request.state.language) or known_reason(exc, request.state.language) or str(exc)) from exc
    return RedirectResponse("/attendance/review", status_code=303)


@app.post("/attendance/approve-all-matching", response_class=HTMLResponse, dependencies=[Depends(csrf_protect)])
def attendance_approve_all_matching(
    request: Request,
    reason: str = Form(...),
    scope_token: str = Form(default=""),
    month_id: str = Form(default=""),
    admin: AdminAccount = Depends(require_attendance_write),
):
    try:
        chosen_month = int(month_id) if month_id.strip() else None
    except ValueError:
        return RedirectResponse("/attendance/review?bulk_stale=1", status_code=303)
    if not scope_token.strip():
        # The bulk action is only valid against the exact set the reviewer saw
        # listed on the review page; a tokenless submission cannot prove that.
        return RedirectResponse("/attendance/review?bulk_stale=1", status_code=303)
    try:
        with SessionLocal.begin() as db:
            result = approve_all_matching_attendance(
                db, actor=admin.username, reason=reason,
                scope_token=scope_token, month_id=chosen_month,
            )
    except BulkScopeMismatch:
        # The ready set changed since the page was rendered: refuse the whole
        # action and ask for a fresh review instead of approving unseen times.
        return RedirectResponse("/attendance/review?bulk_stale=1", status_code=303)
    except ValueError as exc:
        if str(exc) in ("attendance_bulk_month_required", "attendance_bulk_month_not_under_review"):
            return RedirectResponse("/attendance/review?bulk_stale=1", status_code=303)
        raise HTTPException(status_code=400, detail=reason_for(exc, request)) from exc
    return RedirectResponse(
        f"/attendance/review?bulk_approved={result['approved']}&bulk_skipped={len(result['skipped'])}",
        status_code=303,
    )


@app.get("/attendance/months", response_class=HTMLResponse)
def attendance_months_page(
    request: Request,
    admin: AdminAccount = Depends(require_attendance_read),
):
    with SessionLocal() as db:
        months = db.scalars(
            select(AttendanceMonth).order_by(
                AttendanceMonth.period_start.desc(), AttendanceMonth.id.desc()
            )
        ).all()
        summaries = []
        for month in months:
            grouped = db.execute(
                select(AttendanceDailyRecord.status, func.count())
                .where(
                    AttendanceDailyRecord.work_date >= month.period_start,
                    AttendanceDailyRecord.work_date <= month.period_end,
                    AttendanceDailyRecord.program_import_batch_id == month.program_import_batch_id,
                    AttendanceDailyRecord.fingerprint_import_batch_id == month.fingerprint_import_batch_id,
                )
                .group_by(AttendanceDailyRecord.status)
            ).all()
            counts = {status: count for status, count in grouped}
            # Excel-only employees never block a month (0025), so their pending rows are not counted as blockers.
            from app.attendance_excel_only import flagged_ids
            excel_only = flagged_ids(db)
            if excel_only:
                flagged_pending = db.execute(
                    select(AttendanceDailyRecord.status, func.count())
                    .where(
                        AttendanceDailyRecord.work_date >= month.period_start,
                        AttendanceDailyRecord.work_date <= month.period_end,
                        AttendanceDailyRecord.program_import_batch_id == month.program_import_batch_id,
                        AttendanceDailyRecord.fingerprint_import_batch_id == month.fingerprint_import_batch_id,
                        AttendanceDailyRecord.employee_id.in_(excel_only),
                        AttendanceDailyRecord.status.not_in(("approved", "rejected")),
                    ).group_by(AttendanceDailyRecord.status)
                ).all()
            else:
                flagged_pending = []
            pending_counts = dict(counts)
            for status, count in flagged_pending:
                pending_counts[status] = pending_counts.get(status, 0) - count
            program = db.get(AttendanceImportBatch, month.program_import_batch_id) if month.program_import_batch_id else None
            fingerprint = db.get(AttendanceImportBatch, month.fingerprint_import_batch_id) if month.fingerprint_import_batch_id else None
            # Coverage is only actionable for a month still under review. Computing it
            # for every month ever stored is what made this page grow by about 0.2 s per
            # stored month (performance review, 4 Dec 2026).
            coverage = summarize_attendance_month_coverage(db, month) if month.status == "under_review" else None
            blocking = []
            blocking_total = 0
            if month.status == "under_review":
                blocking_rows = db.execute(
                    select(AttendanceDailyRecord, Employee)
                    .join(Employee, Employee.id == AttendanceDailyRecord.employee_id)
                    .where(
                        AttendanceDailyRecord.work_date >= month.period_start,
                        AttendanceDailyRecord.work_date <= month.period_end,
                        AttendanceDailyRecord.program_import_batch_id == month.program_import_batch_id,
                        AttendanceDailyRecord.fingerprint_import_batch_id == month.fingerprint_import_batch_id,
                        AttendanceDailyRecord.status.not_in(("approved", "rejected")),
                        AttendanceDailyRecord.employee_id.not_in(excel_only or {-1}),
                    )
                    .order_by(AttendanceDailyRecord.work_date, Employee.full_name, AttendanceDailyRecord.id)
                    .limit(20)
                ).all()
                blocking = [
                    {"employee": _name_label(employee, request.state.language), "code": employee.code,
                     "work_date": record.work_date,
                     "dst": "dst_wall_clock_duration_uncertain" in (record.review_notes or "")}
                    for record, employee in blocking_rows
                ]
                blocking_total = sum(count for status, count in pending_counts.items() if status not in ("approved", "rejected"))
            summaries.append({
                "id": month.id, "period_start": month.period_start,
                "period_end": month.period_end, "status": month.status,
                "total": sum(counts.values()),
                "approved": counts.get("approved", 0),
                "pending": sum(value for key, value in pending_counts.items() if key not in ("approved", "rejected")),
                "program_issues": program.issue_count if program else None,
                "fingerprint_issues": fingerprint.issue_count if fingerprint else None,
                "unrepresented_employee_days": coverage["unrepresented_employee_days"] if coverage else None,
                "coverage_examples": coverage["coverage_examples"] if coverage else [],
                "approved_by": month.approved_by,
                "blocking": blocking,
                "blocking_total": blocking_total,
            })
    return templates.TemplateResponse(
        request=request, name="attendance_months.html",
        context={"admin": admin.display_name or admin.username, "csrf_token": get_csrf_token(request),
                 "months": summaries, "error": None},
    )


@app.post("/attendance/months/{month_id}/approve", response_class=HTMLResponse, dependencies=[Depends(csrf_protect)])
def attendance_month_approve(
    month_id: int,
    request: Request,
    reason: str = Form(...),
    coverage_confirmed: bool = Form(False),
    admin: AdminAccount = Depends(require_attendance_write),
):
    try:
        with SessionLocal.begin() as db:
            approve_attendance_month(
                db, month_id=month_id, actor=admin.username,
                reason=reason, coverage_confirmed=coverage_confirmed,
            )
    except ValueError as exc:
        from app.month_approval_refusal import month_approval_action

        error = HTTPException(status_code=400, detail=reason_for(exc, request))
        action = month_approval_action(exc)
        if action:
            error.action_path, error.action_label = action
        raise error from exc
    return RedirectResponse("/attendance/months", status_code=303)


@app.post("/security-roster/preview", response_class=HTMLResponse, dependencies=[Depends(csrf_protect)])
def security_roster_preview(
    request: Request,
    file: UploadFile = File(...),
    admin: AdminAccount = Depends(require_attendance_write),
):
    try:
        raw = _read_security_roster_upload(file)
        with SessionLocal() as db:
            aliases = _security_roster_aliases(db)
            parsed = parse_security_roster_xlsx(raw, aliases)
            prepared = prepare_security_roster(db, parsed)
        from app.security_month_workbook import check_exported_month
        # Every date the file carries, including rows whose shift cells are empty or wrong: the month is checked on the
        # dates, not on whether the row could be read.
        # A note is written here, in the language of the screen, from the code and its own values: nothing is parsed
        # back out of a joined string.
        language = getattr(request.state, "language", "ar")
        for issue in parsed["issues"]:
            issue["reason"] = issue_reason(issue, language)
        seen_dates = [record["work_date"] for record in parsed["records"]]
        seen_dates += [date.fromisoformat(issue["date"]) for issue in parsed["issues"] if issue.get("date")]
        exported_month, outside = check_exported_month(raw, seen_dates)
        # A one-sheet-per-guard file names its own month from the dates it carries, so a row dated outside it is refused
        # even when the file carries no export reference to compare against (15 Dec 2026).
        dated_outside = [issue for issue in parsed["issues"] if issue.get("code") == "date_outside_the_month"]
        if dated_outside:
            raise ValueError("security_roster_month_mismatch:" + dated_outside[0]["month"] + ":"
                             + date.fromisoformat(dated_outside[0]["date"]).strftime("%d/%m/%Y"))
        if outside:
            raise ValueError("security_roster_month_mismatch:" + exported_month.strftime("%Y-%m") + ":"
                             + outside[0].strftime("%d/%m/%Y"))
        stage_token = _stage_security_roster(raw, request)
        return templates.TemplateResponse(
            request=request,
            name="security_roster.html",
            context={
                "admin": admin.display_name or admin.username,
                "csrf_token": get_csrf_token(request),
                "upload_limit": upload_limit_parts(SECURITY_ROSTER_MAX_BYTES),
                "days": prepared["days"],
                "issues": prepared["import_issues"],
                "error": None,
                "warning": (None if exported_month else
                            reason_text("security_roster_no_export_reference", getattr(request.state, "language", "ar"))),
                "filename": file.filename,
                "stage_token": stage_token,
            },
        )
    except (ValueError, KeyError) as exc:
        # The screen shows a sentence; the log keeps the rule that refused the file. A refusal nobody can read from
        # the log turns every later failure into a guess (12 Dec 2026).
        logging.getLogger(__name__).warning(
            "security roster preview refused: %s (file %s, %d bytes)",
            exc, file.filename, len(raw) if "raw" in locals() else -1)
        return templates.TemplateResponse(
            request=request,
            name="security_roster.html",
            context={
                "admin": admin.display_name or admin.username,
                "csrf_token": get_csrf_token(request),
                "upload_limit": upload_limit_parts(SECURITY_ROSTER_MAX_BYTES),
                "days": [],
                "issues": [],
                "error": reason_for(exc, request),
                "filename": file.filename,
            },
            status_code=400,
        )


@app.post("/security-roster/confirm", response_class=HTMLResponse, dependencies=[Depends(csrf_protect)])
def security_roster_confirm(
    request: Request,
    work_date: str = Form(...),
    stage_token: str = Form(...),
    reviewed: str = Form(""),
    admin: AdminAccount = Depends(require_attendance_write),
):
    from datetime import date
    if reviewed != "yes":
        raise HTTPException(status_code=400, detail="يجب تأكيد مراجعة ورديات اليوم قبل الاعتماد.")
    try:
        raw = _load_staged_security_roster(stage_token, request)
        selected_date = date.fromisoformat(work_date)
        with SessionLocal.begin() as db:
            aliases = _security_roster_aliases(db)
            parsed = parse_security_roster_xlsx(raw, aliases)
            prepared = prepare_security_roster(db, parsed)
            selected = next(
                (item for item in prepared["days"] if item["work_date"] == selected_date),
                None,
            )
            if selected is None or not selected["can_confirm"]:
                raise ValueError("security_roster_day_not_ready_for_approval")
            confirm_security_roster_day(
                db,
                selected_date,
                selected["roster"],
                admin,
                import_issues=parsed.get("issues", []),
            )
        # Keep the staged workbook available so the administrator can approve
        # each clean date independently; TTL cleanup removes it after one hour.
        # Rebuild the preview after commit so the remaining dates can be
        # approved from the same workbook without uploading it again.
        from app.models import SecurityShiftAssignment
        with SessionLocal() as db:
            aliases = _security_roster_aliases(db)
            refreshed = parse_security_roster_xlsx(raw, aliases)
            refreshed_preview = prepare_security_roster(db, refreshed)
            approved_dates = set(db.scalars(
                select(SecurityShiftAssignment.work_date).where(
                    SecurityShiftAssignment.work_date.in_(
                        [day["work_date"] for day in refreshed_preview["days"]]
                    )
                )
            ).all())
            for day in refreshed_preview["days"]:
                if day["work_date"] in approved_dates:
                    day["can_confirm"] = False
                    day["already_approved"] = True
            # The notes on this page are written here too: the preview filled them, and this route drew the freshly
            # parsed list as it came, so the guard's date and name reached the approver as `{date}` and `{employee}`
            # (16 Dec 2026).
            language = getattr(request.state, "language", "ar")
            for issue in refreshed_preview["import_issues"]:
                issue["reason"] = issue_reason(issue, language)
        return templates.TemplateResponse(
            request=request,
            name="security_roster.html",
            context={
                "admin": admin.display_name or admin.username,
                "csrf_token": get_csrf_token(request),
                "upload_limit": upload_limit_parts(SECURITY_ROSTER_MAX_BYTES),
                "days": refreshed_preview["days"],
                "issues": refreshed_preview["import_issues"],
                "error": None,
                "success": _translate_text("تم اعتماد جدول يوم {date} بنجاح.",
                                       getattr(request.state, "language", "ar")).replace("{date}", selected_date.strftime("%d/%m/%Y")),
                "filename": "ملف جدول الأمن",
                "stage_token": stage_token,
            },
        )
    except (ValueError, KeyError) as exc:
        return templates.TemplateResponse(
            request=request,
            name="security_roster.html",
            context={
                "admin": admin.display_name or admin.username,
                "csrf_token": get_csrf_token(request),
                "upload_limit": upload_limit_parts(SECURITY_ROSTER_MAX_BYTES),
                "days": [],
                "issues": [],
                "error": reason_for(exc, request),
                "filename": "ملف جدول الأمن",
            },
            status_code=400,
        )


@app.post("/translate-suggest", dependencies=[Depends(csrf_protect)])
def translate_suggest_route(
    text: str = Form(""),
    source: str = Form(""),
    kind: str = Form(""),
    admin: AdminAccount = Depends(require_attendance_write),
):
    """Pre-fill suggestion for the two other languages of a form entry. Saves nothing."""
    from fastapi.responses import JSONResponse
    import app.translate_suggest as translate_suggest
    if translate_suggest.rate_limited(admin.username):
        return JSONResponse({"source": "none", "suggestions": {}}, status_code=429, headers={"Cache-Control": "no-store"})
    # The optional local model only helps the live preview of a system admin; saving never uses it.
    return JSONResponse(translate_suggest.suggest(text, source, kind, use_model=admin.role == "system_admin"),
                        headers={"Cache-Control": "no-store"})


def _chinese_box(value: str, field_label: str) -> str | None:
    """The Chinese box on a create/edit form: blank means none, and Arabic letters are refused there.

    The Chinese value is what the Chinese sheet prints, so an Arabic name in that box would put Arabic letters in front
    of a Chinese reader - the same rule the forms follow (review, 10 Dec 2026).
    """
    import re as _re

    text = (value or "").strip()
    if not text:
        return None
    if _re.search(r"[\u0600-\u06ff]", text):
        raise HTTPException(status_code=400, detail=f"{field_label} بالصينية لازم يكون بحروف صينية، مش عربي.")
    return text[:120]


@app.post("/departments", dependencies=[Depends(csrf_protect)])
def create_department(
    name: str = Form(...),
    name_en: str = Form(""),
    name_zh: str = Form(""),
    admin: AdminAccount = Depends(require_staff_write),
):
    name = name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="اسم القسم مطلوب.")
    if not english_text_ok(name):
        raise HTTPException(status_code=400, detail=NAME_ENGLISH_ONLY)
    with SessionLocal.begin() as db:
        if db.scalar(select(Department.id).where(Department.name == name)):
            raise HTTPException(status_code=409, detail="اسم القسم مستخدم بالفعل.")
        # The Chinese box was on the screen and its value was dropped on the floor: the department printed the English
        # name on the Chinese sheet with nothing to say why (review, 10 Dec 2026). What HR typed is stored; an Arabic
        # value in the Chinese box is refused, because that box is what the Chinese sheet prints.
        department = Department(name=name, name_en=name_en.strip() or name,
                                name_zh=_chinese_box(name_zh, "اسم القسم"), active=True)
        db.add(department)
        db.flush()
        if is_security_name(name):
            # The security paths match by id now, so a department created under this name is remembered at once
            # (Mo's decision, 9 Dec 2026, D-O1).
            remember_security_department(db, department)
        db.add(AuditLog(
            actor=admin.username, action="department_created",
            entity_type="department", entity_id=str(department.id),
            new_value=f"name={name}; name_en={department.name_en or ''}; name_zh={department.name_zh or ''}",
            reason="Department created by HR",
        ))
    return RedirectResponse("/employees", status_code=303)


@app.post("/departments/{department_id}/edit", dependencies=[Depends(csrf_protect)])
def edit_department(
    department_id: int,
    name: str = Form(...),
    name_en: str = Form(""),
    name_zh: str = Form(""),
    active: bool = Form(False),
    admin: AdminAccount = Depends(require_staff_write),
):
    name = name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="اسم القسم مطلوب.")
    with SessionLocal.begin() as db:
        department = db.get(Department, department_id)
        if department is None:
            raise HTTPException(status_code=404, detail="القسم غير موجود.")
        shown = (department.name_en or department.name or "").strip()
        if name != shown and not english_text_ok(name):  # an unchanged legacy value is not re-validated
            raise HTTPException(status_code=400, detail=NAME_ENGLISH_ONLY)
        duplicate = db.scalar(select(Department.id).where(
            Department.name == name, Department.id != department_id
        ))
        if duplicate:
            raise HTTPException(status_code=409, detail="اسم القسم مستخدم بالفعل.")
        if not active:
            active_employee = db.scalar(select(Employee.id).where(
                Employee.department_id == department_id, Employee.status == "active"
            ).limit(1))
            if active_employee is not None:
                raise HTTPException(status_code=409, detail="انقل الموظفين النشطين إلى قسم آخر قبل إيقاف هذا القسم.")
        old_value = f"name={department.name}; name_en={department.name_en or ''}; name_zh={department.name_zh or ''}; active={department.active}"
        if name != shown:  # the old Arabic / Chinese values stay stored (and in the audit line), only the English name changes
            department.name = name
            department.name_en = name_en.strip() or name
            if is_security_name(name):
                remember_security_department(db, department)
        if name_zh.strip():
            # A typed Chinese name replaces the stored one; an empty box leaves it alone rather than erasing it.
            department.name_zh = _chinese_box(name_zh, "اسم القسم")
        department.active = active
        db.add(AuditLog(
            actor=admin.username, action="department_updated",
            entity_type="department", entity_id=str(department.id),
            old_value=old_value, new_value=f"name={name}; name_en={department.name_en or ''}; name_zh={department.name_zh or ''}; active={active}",
            reason="Department settings updated",
        ))
    return RedirectResponse("/employees", status_code=303)


@app.post("/branches", dependencies=[Depends(csrf_protect)])
def create_branch(
    department_id: int = Form(...),
    name: str = Form(...),
    name_en: str = Form(""),
    name_zh: str = Form(""),
    admin: AdminAccount = Depends(require_staff_write),
):
    name = name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="اسم الفرع مطلوب.")
    # No save-time fill (Mo, 2 Dec 21:56): the form shows a suggestion the user approves or edits. A name left empty is
    # saved as it is and flagged "needs translation"; it never blocks saving.
    with SessionLocal.begin() as db:
        department = db.get(Department, department_id)
        if department is None or not department.active:
            raise HTTPException(status_code=400, detail="القسم المحدد غير متاح.")
        duplicate = db.scalar(select(Branch.id).where(
            Branch.department_id == department_id, Branch.name == name
        ))
        if duplicate:
            raise HTTPException(status_code=409, detail="اسم الفرع مستخدم داخل هذا القسم.")
        branch = Branch(department_id=department_id, name=name, name_en=name_en.strip() or None, name_zh=name_zh.strip() or None, active=True)
        db.add(branch)
        db.flush()
        db.add(AuditLog(
            actor=admin.username, action="branch_created",
            entity_type="branch", entity_id=str(branch.id),
            new_value=f"{department.name}/{name}; name_en={name_en.strip()}; name_zh={name_zh.strip()}", reason="Branch created by HR",
        ))
    return RedirectResponse("/employees", status_code=303)


@app.post("/branches/{branch_id}/edit", dependencies=[Depends(csrf_protect)])
def edit_branch(
    branch_id: int,
    department_id: int = Form(...),
    name: str = Form(...),
    name_en: str | None = Form(None),
    name_zh: str | None = Form(None),
    active: bool = Form(False),
    admin: AdminAccount = Depends(require_staff_write),
):
    name = name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="اسم الفرع مطلوب.")
    with SessionLocal.begin() as db:
        branch = db.get(Branch, branch_id)
        if branch is None:
            raise HTTPException(status_code=404, detail="الفرع غير موجود.")
        # An omitted field keeps the stored value. Required only when the Arabic name changes or one of EN/ZH is filled.
        name_en = branch.name_en or "" if name_en is None else name_en
        name_zh = branch.name_zh or "" if name_zh is None else name_zh
        department = db.get(Department, department_id)
        if department is None or not department.active:
            raise HTTPException(status_code=400, detail="القسم المحدد غير متاح.")
        duplicate = db.scalar(select(Branch.id).where(
            Branch.department_id == department_id,
            Branch.name == name,
            Branch.id != branch_id,
        ))
        if duplicate:
            raise HTTPException(status_code=409, detail="اسم الفرع مستخدم داخل هذا القسم.")
        any_assignment = db.scalar(select(Employee.id).where(
            Employee.branch_id == branch_id
        ).limit(1))
        if any_assignment is not None and department_id != branch.department_id:
            raise HTTPException(status_code=409, detail="لا يمكن تغيير القسم التابع للفرع بعد ربط موظفين به؛ أنشئ فرعًا جديدًا للحفاظ على السجل التاريخي.")
        active_assignment = db.scalar(select(Employee.id).where(
            Employee.branch_id == branch_id, Employee.status == "active"
        ).limit(1))
        if not active and active_assignment is not None:
            raise HTTPException(status_code=409, detail="انقل الموظفين النشطين من هذا الفرع قبل إيقافه.")
        old_value = f"department_id={branch.department_id}; name={branch.name}; name_en={branch.name_en or ''}; name_zh={branch.name_zh or ''}; active={branch.active}"
        branch.department_id = department_id
        branch.name = name
        branch.name_en = name_en.strip() or None
        branch.name_zh = name_zh.strip() or None
        branch.active = active
        db.add(AuditLog(
            actor=admin.username, action="branch_updated",
            entity_type="branch", entity_id=str(branch.id),
            old_value=old_value,
            new_value=f"department_id={department_id}; name={name}; name_en={name_en.strip()}; name_zh={name_zh.strip()}; active={active}",
            reason="Branch settings updated",
        ))
    return RedirectResponse("/employees", status_code=303)


@app.get("/employees/{employee_id}/photo")
def employee_photo(
    employee_id: int,
    admin: AdminAccount = Depends(require_employee_read),
):
    """Serve an employee photo only to roles with employee-directory access."""
    with SessionLocal() as db:
        employee = db.get(Employee, employee_id)
        if employee is None or not employee.photo_path:
            raise HTTPException(status_code=404, detail="صورة الموظف غير موجودة.")

        # Only a stored basename is accepted; never allow a database value to
        # escape the private photo directory.
        filename = Path(employee.photo_path).name
        if filename != employee.photo_path:
            raise HTTPException(status_code=404, detail="صورة الموظف غير موجودة.")
        photo_path = EMPLOYEE_PHOTO_DIR / filename
        try:
            photo_path.resolve().relative_to(EMPLOYEE_PHOTO_DIR.resolve())
        except ValueError:
            raise HTTPException(status_code=404, detail="صورة الموظف غير موجودة.")
        if not photo_path.is_file():
            raise HTTPException(status_code=404, detail="صورة الموظف غير موجودة.")

        media_types = {
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".png": "image/png",
            ".webp": "image/webp",
        }
        media_type = media_types.get(photo_path.suffix.lower())
        if media_type is None:
            raise HTTPException(status_code=404, detail="صيغة صورة الموظف غير مدعومة.")
        return FileResponse(
            photo_path,
            media_type=media_type,
            headers={
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )


@app.get("/employees/{employee_id}/work-start-receipt.docx")
def employee_work_start_receipt_docx(
    employee_id: int,
    admin: AdminAccount = Depends(require_staff_write),
):
    """Item 8ج: the work-start receipt Word file, filled from the employee record.

    system_admin only, like every other receipt surface (the forms screens and their sidebar link). The wording is
    the provisional receipt text, not the owner's sample (see app/forms_receipt.py). Writer defaults, not owner
    decisions: the issue date is today (Cairo) and the start date is the recorded hire date. The receipt cannot be
    issued without a national ID, so an employee with none gets a clear 400, never a half-filled file. Nothing is
    stored except the audit row, which records only the action and the employee id, never personal data.
    """
    from urllib.parse import quote

    with SessionLocal() as db:
        employee = db.get(Employee, employee_id)
        if employee is None:
            raise HTTPException(status_code=404, detail="الموظف غير موجود.")
        national_id = (employee.national_id or "").strip()
        if not national_id:
            raise HTTPException(status_code=400, detail="لا يمكن إصدار إيصال استلام العمل قبل تسجيل الرقم القومي للموظف.")
        data = forms_receipt.WorkStartReceiptData(
            date=today_cairo().isoformat(),
            employee_name=employee.full_name,
            job_title=employee.position,
            national_id=national_id,
            start_date=employee.hire_date.isoformat(),
            employee_name_latin=latin_name(employee),
        )
        try:
            body = forms_receipt.render_receipt_docx(data)
        except forms_receipt.ReceiptTemplateMissing as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        db.add(AuditLog(actor=admin.username, action="work_start_receipt_downloaded",
                        entity_type="employee", entity_id=str(employee.id)))
        db.commit()
        filename = forms_receipt.receipt_filename(data)
    return Response(
        content=body,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}",
                 "Cache-Control": "no-store"},
    )


@app.get("/leave", response_class=HTMLResponse)
def leave_page(request: Request, page: int = 1, admin: AdminAccount = Depends(require_leave_read)):
    page_size = 100
    page = max(1, page)
    with SessionLocal() as db:
        employees = db.scalars(
            select(Employee).where(Employee.status == "active").order_by(Employee.code)
        ).all()
        leave_types = db.scalars(
            select(LeaveType).where(LeaveType.active.is_(True)).order_by(LeaveType.id)
        ).all()
        # Only the records table is paginated; balances and the latest
        # transactions below still cover the whole ledger.
        total_records = db.scalar(select(func.count()).select_from(LeaveRecord)) or 0
        total_pages = max(1, (total_records + page_size - 1) // page_size)
        page = min(page, total_pages)
        records = db.scalars(
            select(LeaveRecord).order_by(LeaveRecord.created_at.desc(), LeaveRecord.id.desc())
            .offset((page - 1) * page_size).limit(page_size)
        ).all()
        all_employees = db.scalars(select(Employee).where(Employee.status != "incomplete").order_by(Employee.code)).all()
        transactions = db.scalars(
            select(LeaveBalanceTransaction).order_by(
                LeaveBalanceTransaction.created_at.desc(),
                LeaveBalanceTransaction.id.desc(),
            ).limit(100)
        ).all()
        from app.leave_ledger_read import grouped_ledger_balances
        from app.leave_exact_amount import display_days
        balances = {f"{employee_id}:{leave_type_id}": display_days(total)
                    for (employee_id, leave_type_id), total in grouped_ledger_balances(db).items()}
        # What each draft's balance will be once confirmed (negative is allowed and never blocks the confirmation).
        from fractions import Fraction
        from app.leave_exact_amount import as_fraction
        exact_balances = grouped_ledger_balances(db)
        tracked = {t.id for t in db.scalars(select(LeaveType).where(LeaveType.tracks_balance.is_(True))).all()}
        after_confirm, before_confirm, negative_after = {}, {}, set()
        for r in records:
            if r.status == "draft" and r.leave_type_id in tracked:
                before = as_fraction(exact_balances.get((r.employee_id, r.leave_type_id), Fraction(0)))
                after = before - as_fraction(r.charged_days)
                before_confirm[r.id] = display_days(before)
                after_confirm[r.id] = display_days(after)
                if after < 0:
                    negative_after.add(r.id)
        # Which confirmed deductions HR approved above the available days, and why. The screen keeps the reason next to the
        # deduction, so an overdraft never looks like an ordinary charge.
        # Only the rows this page shows are annotated, and only their audit lines are read. Reading every row of these
        # three actions with no bound was fine on a young ledger and is a growing cost on one that lives for years
        # (reviewer, 16 Dec 2026).
        page_record_ids = [str(record.id) for record in records]
        page_reasons = {}
        for action in ("leave_overdraft_approved", "leave_retroactive_dates_conflict",
                       "leave_retroactive_cross_month_review"):
            page_reasons[action] = {}
            if not page_record_ids:
                continue
            for entity_id, reason in db.execute(select(AuditLog.entity_id, AuditLog.reason).where(
                    AuditLog.action == action,
                    AuditLog.entity_type == "leave_record",
                    AuditLog.entity_id.in_(page_record_ids)).order_by(AuditLog.id)).all():
                if str(entity_id).isdigit():
                    page_reasons[action][int(entity_id)] = reason
        # A retroactive entry whose moved dates collide with another leave stays on its own dates and is shown as a
        # conflict to review: it is never slid and never refused (16 Dec 2026).
        overdraft_reasons = page_reasons["leave_overdraft_approved"]
        retroactive_conflicts = page_reasons["leave_retroactive_dates_conflict"]
        # A leave that ran across a month boundary and was moved into one month as a block of the same length charges
        # days it was not about; it is kept and shown for review (16 Dec 2026, docs/OPEN_ITEMS.md).
        cross_month_reviews = page_reasons["leave_retroactive_cross_month_review"]
        from app.leave_sick_counter_view import sick_counter_by_employee
        sick_year = today_cairo()
        sick_counter = sick_counter_by_employee(db, [e.id for e in employees], sick_year)
        return templates.TemplateResponse(
            request=request,
            name="leave.html",
            context={
                "sick_counter": sick_counter,
                "sick_year": sick_year.year,
                "draft_year": sick_year.year,
                "draft_year_start": date(sick_year.year, 1, 1).isoformat(),
                "draft_year_end": date(sick_year.year, 12, 31).isoformat(),
                "sick_missing_total": sum(v['missing_certificate'] for v in sick_counter.values()),
                "employees": employees,
                "all_employees": all_employees,
                "leave_types": leave_types,
                "records": records,
                "page": page, "total_pages": total_pages,
                "total_records": total_records, "records_page_size": page_size,
                "employee_names": {employee.id: employee.full_name for employee in all_employees},
                "employee_codes": {employee.id: employee.code for employee in all_employees},
                "type_names": {item.id: _leave_type_name(item, request.state.language) for item in db.scalars(select(LeaveType)).all()},
                "balances": balances,
                "after_confirm": after_confirm, "before_confirm": before_confirm, "negative_after": negative_after,
                "overdraft_reasons": overdraft_reasons,
                "retroactive_conflicts": retroactive_conflicts,
                "cross_month_reviews": cross_month_reviews,
                "transactions": transactions,
                "csrf_token": get_csrf_token(request),
                "error": request.query_params.get("error"),
                "overdraft_id": request.query_params.get("overdraft"),
            },
        )


@app.post("/leave/types/{type_id}/names", dependencies=[Depends(csrf_protect)])
def complete_leave_type_names(
    type_id: int,
    name_en: str = Form(""),
    name_zh: str = Form(""),
    admin: AdminAccount = Depends(require_attendance_write),
):
    """HR or the assistant manager (the roles that can create leave types) completes the English / Chinese names of a leave type flagged "needs translation"."""
    from app.translate_suggest import script_ok
    name_en, name_zh = name_en.strip(), name_zh.strip()
    if (name_en and not script_ok(name_en, "en")) or (name_zh and not script_ok(name_zh, "zh")):
        raise HTTPException(status_code=400, detail=NAMES_3_LANG_REQUIRED)
    with SessionLocal.begin() as db:
        item = db.get(LeaveType, type_id)
        if item is None:
            raise HTTPException(status_code=404, detail="نوع الإجازة غير موجود.")
        old = f"name_en={item.name_en or ''}; name_zh={item.name_zh or ''}"
        item.name_en = name_en or item.name_en
        item.name_zh = name_zh or item.name_zh
        db.add(AuditLog(actor=admin.username, action="leave_type_names_completed", entity_type="leave_type",
                        entity_id=str(item.id), old_value=old,
                        new_value=f"name_en={item.name_en or ''}; name_zh={item.name_zh or ''}",
                        reason="Translation completed by an authorized user"))
    return RedirectResponse("/leave", status_code=303)


@app.post("/leave/types", dependencies=[Depends(csrf_protect)])
def create_leave_type(
    code: str = Form(...),
    name_ar: str = Form(...),
    name_en: str = Form(""),
    name_zh: str = Form(""),
    is_paid: str | None = Form(None),
    tracks_balance: str | None = Form(None),
    admin: AdminAccount = Depends(require_attendance_write),
):
    normalized_code = code.strip().lower()
    # No save-time fill: the form shows the suggested English/Chinese names and the user approves or edits them before saving.
    # A name left empty is saved as it is and flagged "needs translation".
    if not name_ar.strip():
        return RedirectResponse("/leave?error=type", status_code=303)
    if not normalized_code or not normalized_code.replace("_", "").isalnum():
        return RedirectResponse("/leave?error=type", status_code=303)
    with SessionLocal.begin() as db:
        if db.scalar(select(LeaveType.id).where(LeaveType.code == normalized_code)):
            return RedirectResponse("/leave?error=type", status_code=303)
        item = LeaveType(
            code=normalized_code,
            name_ar=name_ar.strip(),
            name_en=name_en.strip(),
            name_zh=name_zh.strip() or None,
            is_paid=is_paid == "yes",
            tracks_balance=tracks_balance == "yes",
            active=True,
        )
        db.add(item)
        db.flush()
        db.add(AuditLog(
            actor=admin.username, action="leave_type_created",
            entity_type="leave_type", entity_id=str(item.id),
            new_value=f"{normalized_code}|{name_ar.strip()}|{name_en.strip()}",
            reason="Created by HR administrator",
        ))
    return RedirectResponse("/leave", status_code=303)


@app.post("/leave/balances", dependencies=[Depends(csrf_protect)])
def record_leave_balance(
    employee_id: int = Form(...),
    leave_type_id: int = Form(...),
    transaction_type: str = Form(...),
    days_delta: Decimal = Form(...),
    reason: str = Form(...),
    admin: AdminAccount = Depends(require_staff_write),
):
    if transaction_type not in {"opening", "adjustment"} or not reason.strip():
        return RedirectResponse("/leave?error=balance", status_code=303)
    try:
        with SessionLocal.begin() as db:
            employee = db.get(Employee, employee_id)
            leave_type = db.get(LeaveType, leave_type_id)
            if employee is None or employee.status != "active" or leave_type is None:
                raise ValueError("Invalid employee or leave type.")
            add_balance_entry(
                db, employee_id=employee_id, leave_type=leave_type,
                transaction_type=transaction_type, days_delta=days_delta,
                reason=reason, actor=admin.username,
            )
    except (ValueError, SQLAlchemyError) as exc:
        # The engine's own code, so the page can say which input was wrong instead of one blanket sentence
        # (a refusal whose reason the owner can fix must reach him as the reason).
        from app.refusal_messages import owner_message
        return RedirectResponse(f"/leave?error={owner_message(exc)[0]}", status_code=303)
    return RedirectResponse("/leave", status_code=303)


@app.post("/leave/records", dependencies=[Depends(csrf_protect)])
def create_leave_record(
    employee_id: int = Form(...),
    leave_type_id: int = Form(...),
    start_date: date = Form(...),
    end_date: date = Form(...),
    charged_days: Decimal = Form(...),
    reason: str = Form(...),
    admin: AdminAccount = Depends(require_attendance_write),
):
    from app.leave_workflow import LeaveDraftError, create_leave_draft

    try:
        with SessionLocal.begin() as db:
            create_leave_draft(
                db, employee_id=employee_id, leave_type_id=leave_type_id,
                start_date=start_date, end_date=end_date, charged_days=charged_days,
                reason=reason, actor=admin.username,
            )
    except LeaveDraftError as exc:
        return RedirectResponse(f"/leave?error={exc.code}", status_code=303)
    return RedirectResponse("/leave", status_code=303)


@app.post("/leave/records/{record_id}/confirm", dependencies=[Depends(csrf_protect)])
@takes_exclusive_credential_gate
def confirm_leave_record(
    record_id: int,
    request: Request,
    overdraft_reason: str = Form(""),
    admin: AdminAccount = Depends(require_staff_write),
):
    from app.leave_workflow import OverdraftApprovalRequired
    try:
        with SessionLocal.begin() as db:
            record = db.scalar(
                select(LeaveRecord)
                .where(LeaveRecord.id == record_id)
                .with_for_update()
            )
            if record is None:
                return RedirectResponse("/leave?error=record", status_code=303)
            # Serialize balance-consuming approvals for the same employee.
            db.scalar(
                select(Employee)
                .where(Employee.id == record.employee_id)
                .with_for_update()
            )
            approval = None
            if overdraft_reason.strip():
                approval = {"reason": overdraft_reason, "approved_by": admin.username}
            confirm_leave(db, record, admin.username, identity=_write_identity(request, admin),
                          overdraft_approval=approval)
    except OverdraftApprovalRequired:
        # Not a failure: the screen has to ask HR, name the numbers and take a reason before this is committed.
        return RedirectResponse(f"/leave?overdraft={record_id}", status_code=303)
    except (ValueError, SQLAlchemyError):
        return RedirectResponse("/leave?error=confirm", status_code=303)
    return RedirectResponse("/leave", status_code=303)


@app.post("/leave/records/{record_id}/cancel", dependencies=[Depends(csrf_protect)])
def cancel_leave_record(
    record_id: int,
    reason: str = Form(...),
    admin: AdminAccount = Depends(require_staff_write),
):
    if not reason.strip():
        return RedirectResponse("/leave?error=cancel", status_code=303)
    try:
        with SessionLocal.begin() as db:
            record = db.scalar(select(LeaveRecord).where(LeaveRecord.id == record_id)
                               .with_for_update().execution_options(populate_existing=True))
            if record is None:
                return RedirectResponse("/leave?error=record", status_code=303)
            cancel_leave(db, record, admin.username, reason)
    except (ValueError, SQLAlchemyError):
        return RedirectResponse("/leave?error=cancel", status_code=303)
    return RedirectResponse("/leave", status_code=303)


def _month_param(value: str | None) -> str | None:
    return value if value and re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", value) else None


@app.get("/advances", response_class=HTMLResponse)
def advances_page(request: Request, page: int = 1, tab: str = "pending", admin: AdminAccount = Depends(require_payroll_access)):
    with SessionLocal() as db:
        employees = db.scalars(
            select(Employee).where(Employee.status == "active").order_by(Employee.code)
        ).all()
        all_employees = db.scalars(select(Employee).where(Employee.status != "incomplete").order_by(Employee.code)).all()
        # The per-employee summary must keep covering every request, so it
        # reads light columns for all rows plus one grouped installment sum
        # instead of a sum query per request. Only the table below pages.
        summary_rows = db.execute(
            select(
                AdvanceRequest.id, AdvanceRequest.employee_id,
                AdvanceRequest.amount, AdvanceRequest.advance_type,
                AdvanceRequest.status, AdvanceRequest.request_date,
            ).order_by(AdvanceRequest.request_date.desc(), AdvanceRequest.id.desc())
        ).all()
        applied_map = {
            request_id: Decimal(str(total or 0))
            for request_id, total in db.execute(
                select(
                    AdvanceInstallment.advance_request_id,
                    func.coalesce(func.sum(AdvanceInstallment.amount), 0),
                ).where(AdvanceInstallment.status == "applied")
                .group_by(AdvanceInstallment.advance_request_id)
            ).all()
        }
        page_size = 100
        page = max(1, page)
        # Item 53 tabs: pending / approved / all. Tab counts cover every
        # request regardless of the current page.
        if tab not in {"pending", "approved", "all"}:
            tab = "pending"
        tab_counts = dict(
            db.execute(
                select(AdvanceRequest.status, func.count()).group_by(AdvanceRequest.status)
            ).all()
        )
        list_query = select(AdvanceRequest)
        if tab != "all":
            list_query = list_query.where(AdvanceRequest.status == tab)
        total_requests = db.scalar(
            select(func.count()).select_from(AdvanceRequest).where(
                AdvanceRequest.status == tab if tab != "all" else True
            )
        ) or 0
        total_pages = max(1, (total_requests + page_size - 1) // page_size)
        page = min(page, total_pages)
        requests = db.scalars(
            list_query.order_by(
                AdvanceRequest.request_date.desc(), AdvanceRequest.id.desc()
            ).offset((page - 1) * page_size).limit(page_size)
        ).all()
        from app.advance_policy import current_policy
        ordinary_percent, exceptional_percent, _policy_id = current_policy(db)
        advance_summary = {}
        for employee in employees:
            employee_requests = [item for item in summary_rows if item.employee_id == employee.id]
            regular_outstanding = Decimal("0.00")
            installment_outstanding = Decimal("0.00")
            deducted = Decimal("0.00")
            for item in employee_requests:
                applied = applied_map.get(item.id, Decimal("0.00"))
                if item.status in {"pending", "approved", "paid"}:
                    remaining = Decimal(item.amount) - Decimal(applied)
                else:
                    remaining = Decimal("0.00")
                if item.advance_type == "regular":
                    regular_outstanding += max(Decimal("0.00"), remaining)
                else:
                    installment_outstanding += max(Decimal("0.00"), remaining)
                deducted += Decimal(applied)
            total = sum(
                (Decimal(item.amount) for item in employee_requests),
                Decimal("0.00"),
            )
            cap = money(advance_cap_basis(db, employee.id, payroll_month_for_advance(today_cairo()), Decimal(str(employee.basic_salary))) * (ordinary_percent / 100))
            advance_summary[employee.id] = {
                "latest": employee_requests[0] if employee_requests else None,
                "total": total,
                "deducted": deducted,
                "outstanding": regular_outstanding + installment_outstanding,
                "regular_outstanding": regular_outstanding,
                "installment_outstanding": installment_outstanding,
                "limit": cap,
                # The screen's «available» is what this employee can still borrow this month, so it follows the same
                # rule as creation: the 25% cap measures regular advances only, and an installment advance is outside
                # it (item 4 of the payroll rules the owner approved on 16:32, 28 Nov 2026). Charging both kinds here
                # printed «available 0.00» beside a form that would accept an installment (10 Dec 2026). The
                # installment is shown on its own line so the monthly instalment is still visible.
                "available": max(Decimal("0.00"), cap - regular_outstanding),
            }
        for employee in employees:
            if advance_summary.get(employee.id) is None:
                default_limit = money(advance_cap_basis(db, employee.id, payroll_month_for_advance(today_cairo()), Decimal(str(employee.basic_salary))) * (ordinary_percent / 100))
                advance_summary[employee.id] = {
                    "latest": None,
                    "total": Decimal("0.00"),
                    "deducted": Decimal("0.00"),
                    "outstanding": Decimal("0.00"),
                    "regular_outstanding": Decimal("0.00"),
                    "installment_outstanding": Decimal("0.00"),
                    "limit": default_limit,
                    "available": default_limit,
                }
        _advances_pager = {
            "page": page, "total_pages": total_pages,
            "total_records": total_requests, "records_page_size": page_size,
        }
        return templates.TemplateResponse(
            request=request,
            name="advances.html",
            context={**_advances_pager,
                "employees": employees,
                "requests": requests,
                "tab": tab,
                "tab_counts": tab_counts,
                "advance_summary": advance_summary,
                "ordinary_percent": ordinary_percent, "exceptional_percent": exceptional_percent,
                "employee_names": {e.id: e.full_name for e in all_employees},
                "employee_codes": {e.id: e.code for e in all_employees},
                "category_labels": CATEGORY_LABELS_AR,
                "today": today_cairo().isoformat(),
                "can_cap_exception": admin.role in CAP_EXCEPTION_ROLES,
                "can_window_exception": admin.role in WINDOW_EXCEPTION_ROLES,
                "submission_key": uuid4().hex,
                "csrf_token": get_csrf_token(request),
                "error": request.query_params.get("error"),
                "done": _month_param(request.query_params.get("done")),
                "retro": _month_param(request.query_params.get("retro")),
            },
        )


@app.post("/advances", dependencies=[Depends(csrf_protect)])
def create_advance_request(
    employee_id: int = Form(...),
    request_date: date = Form(...),
    # The typed text, not a Decimal: a Decimal field let pydantic reject "NaN" and "Infinity" with a bare 422 page
    # before the service could answer with the amount's own sentence. The service parses it once (AMT-1).
    amount: str = Form(...),
    advance_type: str = Form("regular"),
    reason: str = Form(...),
    submission_key: str = Form(..., min_length=32, max_length=80),
    cap_exception: str = Form(""),
    cap_exception_reason: str = Form(""),
    window_exception: str = Form(""),
    window_exception_reason: str = Form(""),
    admin: AdminAccount = Depends(require_payroll_access),
):
    try:
        with SessionLocal.begin() as db:
            create_advance(
                db,
                employee_id=employee_id,
                request_date=request_date,
                amount=amount,
                reason=reason,
                advance_type=advance_type,
                actor=admin.username,
                submission_key=submission_key,
                cap_exception=cap_exception == "1",
                cap_exception_reason=cap_exception_reason,
                actor_role=admin.role,
                window_exception=window_exception == "1",
                window_exception_reason=window_exception_reason,
            )
    except CapExceptionError:
        return RedirectResponse("/advances?error=cap_exception", status_code=303)
    except WindowExceptionError:
        return RedirectResponse("/advances?error=window_exception", status_code=303)
    except (ValueError, SQLAlchemyError) as exc:
        # Each refusal carries its own code instead of one code for every failure, and no message text is matched.
        # The fallback used to be "request", whose sentence tells the employee to check that the request date is
        # between the 15th and the 22nd - so a locked table or a dropped connection sent him to check a date
        # (reviewer, 11 Dec 2026). A failure that is not the engine's own refusal gets the neutral code instead.
        from app.refusal_messages import owner_message
        code = 'failed' if isinstance(exc, SQLAlchemyError) else owner_message(exc)[0]
        logging.getLogger(__name__).warning("advance request refused: %s", exc)
        return RedirectResponse(f"/advances?error={code}", status_code=303)
    return RedirectResponse("/advances", status_code=303)


@app.post("/advances/{request_id}/approve", dependencies=[Depends(csrf_protect)])
def approve_advance_request(
    request_id: int,
    installment_count: int = Form(1),
    admin: AdminAccount = Depends(require_payroll_access),
):
    try:
        with SessionLocal.begin() as db:
            request = db.scalar(
                select(AdvanceRequest)
                .where(AdvanceRequest.id == request_id)
                .with_for_update()
            )
            if request is None:
                return RedirectResponse("/advances?error=record", status_code=303)
            approval_installment_count = 1 if request.advance_type == "regular" else installment_count
            approve_advance(db, request, admin.username, installment_count=approval_installment_count)
    except (ValueError, SQLAlchemyError) as exc:
        return RedirectResponse("/advances?error=" + getattr(exc, "code", "approve"), status_code=303)
    return RedirectResponse("/advances", status_code=303)


@app.post("/advances/{request_id}/reject", dependencies=[Depends(csrf_protect)])
def reject_advance_request(
    request_id: int,
    reason: str = Form(...),
    admin: AdminAccount = Depends(require_payroll_access),
):
    try:
        with SessionLocal.begin() as db:
            request = db.scalar(
                select(AdvanceRequest)
                .where(AdvanceRequest.id == request_id)
                .with_for_update()
            )
            if request is None:
                return RedirectResponse("/advances?error=record", status_code=303)
            reject_advance(db, request, admin.username, reason)
    except (ValueError, SQLAlchemyError) as exc:
        # Same hole as the request route: "reject" prints "a rejection reason is required", which is not what a
        # database failure means (reviewer, 11 Dec 2026).
        from app.refusal_messages import owner_message
        code = 'failed' if isinstance(exc, SQLAlchemyError) else owner_message(exc)[0]
        logging.getLogger(__name__).warning("advance rejection refused: %s", exc)
        return RedirectResponse(f"/advances?error={code}", status_code=303)
    return RedirectResponse("/advances", status_code=303)


@app.post("/advances/{request_id}/paid", dependencies=[Depends(csrf_protect)])
def mark_advance_request_paid(
    request_id: int,
    paid_date: str | None = Form(None),
    reason: str = Form(""),
    start_delay: int = Form(0),
    admin: AdminAccount = Depends(require_payroll_access),
):
    try:
        with SessionLocal.begin() as db:
            request = db.scalar(
                select(AdvanceRequest)
                .where(AdvanceRequest.id == request_id)
                .with_for_update()
            )
            if request is None:
                return RedirectResponse("/advances?error=record", status_code=303)
            try:
                paid_on = date.fromisoformat(paid_date) if paid_date else None
            except ValueError:
                return RedirectResponse("/advances?error=paid_date", status_code=303)
            first_month = mark_advance_paid(
                db, request, admin.username, paid_on=paid_on, reason=reason, start_delay_months=start_delay)
            retro = request.retroactive_for_month
    except ValueError as exc:
        # The refusal carries its code; matching the English message text meant a wording change silently changed
        # the page.
        return RedirectResponse("/advances?error=" + getattr(exc, "code", "paid"), status_code=303)
    except SQLAlchemyError:
        return RedirectResponse("/advances?error=paid", status_code=303)
    done = first_month.strftime("%Y-%m") + (("&retro=" + retro.strftime("%Y-%m")) if retro else "")
    return RedirectResponse("/advances?done=" + done, status_code=303)


@app.post("/advances/{request_id}/reverse-payment", dependencies=[Depends(csrf_protect)])
def reverse_advance_payment_route(
    request_id: int,
    reason: str = Form(""),
    admin: AdminAccount = Depends(require_payroll_access),
):
    """Undo a payment confirmation that never happened. Nothing is deleted and the reason is audited."""
    from app.advance_workflow import reverse_advance_payment
    try:
        with SessionLocal.begin() as db:
            request = db.scalar(
                select(AdvanceRequest).where(AdvanceRequest.id == request_id).with_for_update()
            )
            if request is None:
                return RedirectResponse("/advances?error=record", status_code=303)
            reverse_advance_payment(db, request, admin.username, reason=reason)
    except ValueError as exc:
        return RedirectResponse("/advances?error=" + getattr(exc, "code", "reverse"), status_code=303)
    except SQLAlchemyError:
        return RedirectResponse("/advances?error=reverse", status_code=303)
    return RedirectResponse("/advances?done=reversed", status_code=303)


@app.get("/staff-actions", response_class=HTMLResponse)
def staff_actions_page(request: Request, page: int = 1, admin: AdminAccount = Depends(require_payroll_access)):
    page_size = 100
    page = max(1, page)
    with SessionLocal() as db:
        employees = db.scalars(
            select(Employee).where(Employee.status == "active").order_by(Employee.code)
        ).all()
        all_employees = db.scalars(select(Employee).where(Employee.status != "incomplete").order_by(Employee.code)).all()
        total_records = db.scalar(select(func.count()).select_from(StaffAction)) or 0
        total_pages = max(1, (total_records + page_size - 1) // page_size)
        page = min(page, total_pages)
        actions = db.scalars(
            select(StaffAction).order_by(StaffAction.created_at.desc(), StaffAction.id.desc())
            .offset((page - 1) * page_size).limit(page_size)
        ).all()
        return templates.TemplateResponse(
            request=request,
            name="staff_actions.html",
            context={
                "employees": employees,
                "actions": actions,
                "page": page, "total_pages": total_pages,
                "total_records": total_records, "records_page_size": page_size,
                "employee_names": {e.id: e.full_name for e in all_employees},
                "employee_codes": {e.id: e.code for e in all_employees},
                "category_labels": CATEGORY_LABELS_AR,
                "csrf_token": get_csrf_token(request),
                "error": request.query_params.get("error"),
                "adjusted": request.query_params.get("adjusted"),
                "basic_timelines": {e.id: basic_salary_timeline(db, e) for e in employees},
            },
        )


def _attendance_adjustment_error(exc, refund_requested):
    """Which banner line HR sees. A refund by date has no half days and has its own two causes ."""
    from app.staff_actions_workflow import EXCESS_REFUND_DAYS_MESSAGE, NO_ABSENCE_REFUND_MESSAGE
    if not refund_requested:
        return "adjust"
    text = str(exc)
    if text == NO_ABSENCE_REFUND_MESSAGE:
        return "refund_no_absence"
    if text == EXCESS_REFUND_DAYS_MESSAGE:
        return "refund_exceeds"
    return "refund"


@app.post("/staff-actions/attendance-adjustment", dependencies=[Depends(csrf_protect)])
def create_attendance_adjustment_route(
    employee_id: int = Form(...),
    attendance_month: str = Form(...),
    adjustment: str = Form(...),
    days: Decimal | None = Form(None),
    amount: Decimal | None = Form(None),
    day_date: list[str] = Form([]),
    reason: str = Form(...),
    admin: AdminAccount = Depends(require_payroll_access),
):
    refund_requested = bool([value for value in (day_date or []) if value])
    try:
        month = date.fromisoformat(attendance_month + "-01") if len(attendance_month) == 7 else date.fromisoformat(attendance_month)
        # Item 3: a refund lists the wrong days themselves, one row per day; the amount is what that
        # month's payroll deducted for them, so no count and no amount are taken from the form.
        day_dates = [date.fromisoformat(value) for value in (day_date or []) if value]
        if day_dates:
            days = None
            amount = None
        with SessionLocal.begin() as db:
            create_attendance_adjustment(
                db, employee_id=employee_id, attendance_month=month, adjustment=adjustment,
                days=days, amount=amount, reason=reason, actor=admin.username, day_dates=day_dates or None,
            )
    except (ValueError, ArithmeticError, SQLAlchemyError) as exc:
        return RedirectResponse(f"/staff-actions?error={_attendance_adjustment_error(exc, refund_requested)}",
                                status_code=303)
    return RedirectResponse("/staff-actions?adjusted=1", status_code=303)


STAFF_ACTION_CREATE_FIELDS = {
    "Invalid staff action type.": "create_kind",
    "Invalid category for this action.": "create_category",
    "A title and reason are required.": "create_title",
    "The employee is not active.": "create_employee",
    "A salary deduction must have a financial amount.": "create_amount",
    "A financial reward must have a financial amount.": "create_amount",
    "Financial actions need a positive amount and payroll month.": "create_financial",
    "Financial action amount must be positive.": "create_amount",
    "Payroll month must be entered as the first day of the month.": "create_month",
}


def _staff_action_create_error(exc: ValueError) -> str:
    """Name the refused field on the page; an unrecognised refusal keeps the generic sentence."""
    return STAFF_ACTION_CREATE_FIELDS.get(str(exc), "create")


@app.post("/staff-actions", dependencies=[Depends(csrf_protect)])
def create_staff_action_route(
    employee_id: int = Form(...),
    kind: str = Form(...),
    category: str = Form(...),
    title: str = Form(...),
    is_financial: str | None = Form(None),
    amount: Decimal | None = Form(None),
    payroll_month: date | None = Form(None),
    reason: str = Form(...),
    admin: AdminAccount = Depends(require_payroll_access),
):
    try:
        with SessionLocal.begin() as db:
            create_staff_action(
                db,
                employee_id=employee_id,
                kind=kind,
                category=category,
                title=title,
                is_financial=is_financial == "yes",
                amount=amount,
                payroll_month=payroll_month,
                reason=reason,
                actor=admin.username,
            )
    except ValueError as exc:
        return RedirectResponse(f"/staff-actions?error={_staff_action_create_error(exc)}", status_code=303)
    except SQLAlchemyError:
        return RedirectResponse("/staff-actions?error=create", status_code=303)
    return RedirectResponse("/staff-actions", status_code=303)


@app.post("/staff-actions/{action_id}/approve", dependencies=[Depends(csrf_protect)])
def approve_staff_action_route(
    action_id: int,
    admin: AdminAccount = Depends(require_payroll_access),
):
    try:
        with SessionLocal.begin() as db:
            item = db.scalar(
                select(StaffAction)
                .where(StaffAction.id == action_id)
                .with_for_update()
            )
            if item is None:
                return RedirectResponse("/staff-actions?error=record", status_code=303)
            approve_staff_action(db, item, admin.username)
    except (ValueError, SQLAlchemyError):
        return RedirectResponse("/staff-actions?error=approve", status_code=303)
    return RedirectResponse("/staff-actions", status_code=303)


@app.post("/staff-actions/{action_id}/cancel", dependencies=[Depends(csrf_protect)])
def cancel_staff_action_route(
    action_id: int,
    reason: str = Form(...),
    admin: AdminAccount = Depends(require_payroll_access),
):
    try:
        with SessionLocal.begin() as db:
            item = db.scalar(
                select(StaffAction)
                .where(StaffAction.id == action_id)
                .with_for_update()
            )
            if item is None:
                return RedirectResponse("/staff-actions?error=record", status_code=303)
            cancel_staff_action(db, item, admin.username, reason)
    except (ValueError, SQLAlchemyError):
        return RedirectResponse("/staff-actions?error=cancel", status_code=303)
    return RedirectResponse("/staff-actions", status_code=303)


@app.post("/staff-actions/{action_id}/acknowledgement", dependencies=[Depends(csrf_protect)])
def staff_action_acknowledgement_route(
    action_id: int,
    status: str = Form(...),
    note: str = Form(""),
    admin: AdminAccount = Depends(require_payroll_access),
):
    try:
        with SessionLocal.begin() as db:
            item = db.scalar(
                select(StaffAction)
                .where(StaffAction.id == action_id)
                .with_for_update()
            )
            if item is None:
                return RedirectResponse("/staff-actions?error=record", status_code=303)
            record_employee_acknowledgement(
                db, item, admin.username, status, note
            )
    except (ValueError, SQLAlchemyError):
        return RedirectResponse("/staff-actions?error=ack", status_code=303)
    return RedirectResponse("/staff-actions", status_code=303)


@app.get("/payroll", response_class=HTMLResponse)
def payroll_page(request: Request, admin: AdminAccount = Depends(require_payroll_access)):
    with SessionLocal() as db:
        runs = db.scalars(
            select(PayrollRun).order_by(PayrollRun.period_start.desc())
        ).all()
        # Mo's decision (5 Dec 2026 09:37): a month with open three-source review items warns on the month itself and
        # asks for an acknowledgement before payroll, without blocking. The warning used to appear only after HR tried
        # to create the run, which is too late to be seen (Instinct, 10 Dec 2026).
        from app.threeway_review_store import open_item_count
        open_threeway_months = []
        first_of_month = today_cairo().replace(day=1)
        for back in range(0, 13):
            month_index = (first_of_month.year * 12 + first_of_month.month - 1) - back
            month_start = date(month_index // 12, month_index % 12 + 1, 1)
            next_month = date(month_start.year + (month_start.month == 12), month_start.month % 12 + 1, 1)
            month_end = next_month - timedelta(days=1)
            open_items = open_item_count(db, month_start, month_end)
            if open_items:
                open_threeway_months.append({"year": month_start.year, "month": month_start.month,
                                             "count": open_items})
        return templates.TemplateResponse(
            request=request,
            name="payroll.html",
            context={
                "runs": runs,
                "open_threeway_months": open_threeway_months,
                "csrf_token": get_csrf_token(request),
                "error": request.query_params.get("error"),
                "blocker_message": refusal_message(
                    request.query_params.get("error"), request.query_params,
                    getattr(request.state, "language", "ar"),
                ),
            },
        )


def debt_parts(db, debt, part_labels: dict | None = None) -> list[dict]:
    """What a debt is made of, in money the debt actually holds.

    A debt can cover an entry only in part, so the part it holds is the entry's `settled_by_debt_amount`, never its
    whole amount: the page must add up to the debt, not to more (review of D11, 9 Dec 2026). Whatever the entries do
    not explain is the unpaid advance instalments the debt absorbed.
    """
    from decimal import Decimal
    from app.models import StaffAction
    part_labels = part_labels or {"sanction": "جزاء لم يخصم من الأجر", "reward": "مكافأة لم تدفع"}
    parts = []
    for entry in db.scalars(select(StaffAction).where(StaffAction.debt_id == debt.id)
                            .order_by(StaffAction.id)).all():
        amount = Decimal(entry.amount or 0)
        carried = getattr(entry, "settled_by_debt_amount", None)
        if carried is not None:
            amount = min(Decimal(carried), amount)
        parts.append({"label": part_labels.get(entry.kind, entry.kind), "amount": amount})
    entries_total = sum((part["amount"] for part in parts), Decimal("0.00"))
    advance_part = Decimal(debt.amount) - entries_total
    if advance_part > 0:
        parts.append({"label": "أقساط سلفة غير مسددة", "amount": advance_part})
    return parts


@app.get("/employee-debts", response_class=HTMLResponse)
def employee_debts_page(request: Request, admin: AdminAccount = Depends(require_payroll_access)):
    """Own page for what a leaver still owes (Mo, 29 Nov 2026 2:05:03 AM "توصياتك": own page linked from the payroll page; 2:08:38 AM "توصيتك":
    no write-off inside the system). Four payment methods for the whole system (app/payment_methods.py)."""
    from app.employee_debts import paid_total
    from app.models import EmployeeDebt, EmployeeDebtPayment
    part_labels = {"sanction": "جزاء لم يخصم من الأجر", "reward": "مكافأة لم تدفع"}
    with SessionLocal() as db:
        rows = []
        for debt in db.scalars(select(EmployeeDebt).order_by(EmployeeDebt.status.desc(), EmployeeDebt.id.desc())).all():
            emp = db.get(Employee, debt.employee_id)
            item = db.get(PayrollItem, debt.payroll_item_id)
            run = db.get(PayrollRun, item.payroll_run_id) if item is not None else None
            paid = paid_total(db, debt.id)
            # What the debt is made of: the entries it carries, and the unpaid advance parts it absorbed. A debt shown
            # as one figure hides that a sanction inside it is settled money, not a sanction that vanished
            # (review D10, 9 Dec 2026).
            parts = debt_parts(db, debt, part_labels)
            rows.append({
                "id": debt.id, "code": emp.code if emp else "", "name": emp.full_name if emp else "",
                "month": run.period_start.strftime("%Y-%m") if run else "",
                "amount": Decimal(debt.amount), "paid": paid, "remaining": Decimal(debt.amount) - paid,
                "open": debt.status == "open",
                "parts": parts,
            })
        codes = {r["id"]: r["code"] for r in rows}
        pays = db.scalars(select(EmployeeDebtPayment).order_by(EmployeeDebtPayment.id.desc())).all()
        payments = [{"id": x.id, "code": codes.get(x.debt_id, ""), "at": x.recorded_at, "amount": Decimal(x.amount),
                     "method": x.method, "reference": x.reference, "reversed": x.reversed_at is not None,
                     "reversal_reason": x.reversal_reason} for x in pays]
        return templates.TemplateResponse(
            request=request,
            name="employee_debts.html",
            context={
                "payments": payments,
                "debts": rows,
                "open_debts": [r for r in rows if r["open"]],
                "csrf_token": get_csrf_token(request),
                "error": request.query_params.get("error"),
                "error_text": _payroll_error_text(request.query_params.get("error")),
                "done": request.query_params.get("done"),
            },
        )


@app.post("/employee-debts/payments", dependencies=[Depends(csrf_protect)])
def employee_debt_payment_route(
    debt_id: int = Form(...),
    amount: Decimal = Form(...),
    method: str = Form(...),
    reference: str = Form(""),
    admin: AdminAccount = Depends(require_payroll_access),
):
    from app.employee_debts import record_debt_payment
    try:
        with SessionLocal.begin() as db:
            record_debt_payment(db, debt_id, amount, method, admin.username, reference.strip()[:200] or None)
    except (ValueError, SQLAlchemyError, ArithmeticError) as exc:
        # One code for every refusal printed the sentence for recording a payment, so a debt that was already paid
        # read as a wrong amount (reviewer, 11 Dec 2026). The engine's own text carries the code; the over-remaining
        # refusal prints the remaining figure inside the text, so it is matched by prefix.
        from app.refusal_messages import owner_message
        if isinstance(exc, (SQLAlchemyError, ArithmeticError)):
            code = 'failed'
        else:
            # The engine's code, never the wording: the over-remaining refusal prints the remaining figure inside its
            # sentence, and matching that sentence by prefix made the words the decision (reviewer, 11 Dec 2026).
            code = getattr(exc, 'code', None) or owner_message(exc)[0]
        logging.getLogger(__name__).warning("debt payment refused for debt %s: %s", debt_id, exc)
        return RedirectResponse(f"/employee-debts?error={code}", status_code=303)
    return RedirectResponse("/employee-debts?done=1", status_code=303)


@app.post("/employee-debts/payments/{payment_id}/reverse", dependencies=[Depends(csrf_protect)])
def employee_debt_payment_reverse_route(
    payment_id: int,
    reason: str = Form(""),
    admin: AdminAccount = Depends(require_payroll_access),
):
    """Reverse a payment recorded by mistake. Nothing is deleted, and the reason is audited."""
    from app.employee_debts import reverse_debt_payment
    try:
        with SessionLocal.begin() as db:
            reverse_debt_payment(db, payment_id, admin.username, reason=reason)
    except (ValueError, SQLAlchemyError, ArithmeticError) as exc:
        # The debts screen had no branch for "reverse", so it printed the sentence for recording a payment: a direction
        # to the wrong place for a man trying to cancel one (review, 11 Dec 2026).
        from app.refusal_messages import owner_message
        code = owner_message(exc)[0] if not isinstance(exc, (SQLAlchemyError, ArithmeticError)) else 'failed'
        logging.getLogger(__name__).warning("debt payment reversal refused for payment %s: %s", payment_id, exc)
        return RedirectResponse(f"/employee-debts?error={code}", status_code=303)
    return RedirectResponse("/employee-debts?done=reversed", status_code=303)


@app.post("/payroll", dependencies=[Depends(csrf_protect)])
def create_payroll_run_route(
    request: Request,
    year: int = Form(...),
    month: int = Form(...),
    threeway_ack: str = Form(""),
    admin: AdminAccount = Depends(require_payroll_access),
):
    try:
        with SessionLocal.begin() as db:
            run = create_payroll_run(
                db, year=year, month=month, actor=admin.username,
                threeway_acknowledged=threeway_ack.strip() == "1",
                language=getattr(request.state, "language", "ar"),
            )
            run_id = run.id
    except PayrollBlocked as blocked:
        return RedirectResponse(f"/payroll?{blocked.query()}&year={year}&month={month}", status_code=303)
    except ValueError as exc:
        # The code the exception carries, never a guess from its English words (review, 11 Dec 2026). A figure above the
        # money column ceiling used to read "attendance is not approved" because no branch of the word-matching named it.
        from app.refusal_messages import owner_message
        code = owner_message(exc)[0]
        extra = ""
        if code == "allowance_ceiling":
            # The page names the cell and the figure it refused, so the cashier can go straight to it.
            extra = "&field=" + str(getattr(exc, "field", "")) + "&amount=" + str(getattr(exc, "amount", ""))
        return RedirectResponse(f"/payroll?error={code}&year={year}&month={month}{extra}", status_code=303)
    except SQLAlchemyError:
        return RedirectResponse("/payroll?error=create", status_code=303)
    return RedirectResponse(f"/payroll/runs/{run_id}", status_code=303)


@app.get("/payroll/runs/{run_id}", response_class=HTMLResponse)
def payroll_run_page(
    run_id: int,
    request: Request,
    admin: AdminAccount = Depends(require_payroll_access),
):
    with SessionLocal() as db:
        run = db.get(PayrollRun, run_id)
        if run is None:
            return RedirectResponse("/payroll?error=run", status_code=303)
        if run.status in {"draft", "reopened"}:
            # Decision 11 compares the approval with the figures this screen showed, so opening the screen records
            # them. Nothing is recomputed here: a page view that recomputed overwrote the absence days HR typed by
            # hand and ran the month's lateness limits a second time (CI run 47962370448 on 1159463, defects 3 and 5).
            # The record is a select and one batch write, so it does not bring the statement count back either.
            from app.payroll_workflow import capture_reviewed_figures
            try:
                capture_reviewed_figures(db, run, admin.username)
                db.commit()
            except Exception:
                # Approving without a record of what this screen showed is not allowed: the
                # comparison would silently compare nothing, so the screen says so and asks for a retry instead.
                db.rollback()
                return _friendly_error_page(
                    request, 503, "تعذّر تسجيل أرقام المراجعة",
                    "المسير مااتغيرش. جرّب تاني.")
        items = db.scalars(
            select(PayrollItem)
            .where(PayrollItem.payroll_run_id == run.id)
            .order_by(PayrollItem.employee_id)
        ).all()
        employee_ids = [item.employee_id for item in items]
        employees = db.scalars(
            select(Employee).where(Employee.id.in_(employee_ids or {-1}))
        ).all()
        employee_names = {e.id: e.full_name for e in employees}
        employee_codes = {e.id: e.code for e in employees}
        summaries = {item.id: payment_totals(db, item) for item in items}
        financials = {}
        for item in items:
            from app.allowance_catalog import total as allowance_total, label as allowance_label
            gross = (
                allowance_total(item) +
                Decimal(item.base_salary)
                + Decimal(item.attendance_bonus)
                + Decimal(item.performance_bonus)
                + Decimal(item.occupancy_bonus)
                + Decimal(item.overtime_amount)
                + Decimal(item.other_bonus)
                + Decimal(item.staff_reward_amount)
                # It prints on its own line and it is inside the earnings and the net (rules item 1, Mo's explicit
                # approval 28 Nov 2026 16:32, wamid ...MEI0NTI0MzcA), so this card reads earnings minus deductions
                # equals the net it shows. The comment was here before the term was: a 42.86 cash-out printed a net of
                # 3,643 above earnings of 3,600.00 (10 Dec 2026), so the term is the fix and the comment is not.
                + Decimal(item.leave_cash_amount or 0)
            )
            from app.payroll_workflow import deduction_line_amounts
            # Cancelled lines read zero here, as they do on the payslip and in the net.
            deductions = sum(deduction_line_amounts(item).values(), Decimal("0.00"))
            financials[item.id] = {"gross": gross, "deductions": deductions, "allowances": allowance_total(item),
                                   "leave_cash": Decimal(item.leave_cash_amount or 0)}
        payments = db.scalars(
            select(PayrollPayment)
            .where(PayrollPayment.payroll_item_id.in_([item.id for item in items] or {-1}))
            .order_by(PayrollPayment.paid_at.desc(), PayrollPayment.id.desc())
        ).all()
        # The page states a payment only when a payment row exists: the approval sentence used to say the salaries
        # were disbursed on the approval date, on a page whose own figures showed 0 paid and the whole net still due
        # (11 Dec 2026). A superseded row is not a payment, so it cannot supply the date.
        live_payments = [row for row in payments if row.superseded_by_payment_id is None]
        last_paid_at = live_payments[0].paid_at if live_payments else None
        # Protection 1: absence deduction vs confirmed paid leave (review gate).
        conflict_map = {}
        if run.status in {"draft", "reopened"}:
            for item in items:
                conflicts = absence_leave_conflicts(db, item, run)
                if conflicts:
                    conflict_map[item.id] = conflicts
        # Protection 2: warn when the item snapshot no longer matches the
        # employee's effective compensation for the period (entered after the
        # draft was created), or when a mid-period change now exists.
        from app.payroll_workflow import _employee_snapshot_on_date, expected_base_salary
        stale_codes = []
        if run.status in {"draft", "reopened"}:
            for item in items:
                employee = db.get(Employee, item.employee_id)
                if employee is None:
                    continue
                try:
                    snapshot, changes = _employee_snapshot_on_date(db, employee, run.period_start)
                except ValueError:
                    stale_codes.append(item.employee_code_snapshot)
                    continue
                if (
                    Decimal(snapshot["basic_salary"]) != Decimal(item.salary_basis)
                    or Decimal(snapshot["daily_hours"]) != Decimal(item.daily_hours)
                    or any(
                        change.field_name == "daily_hours"
                        and run.period_start < change.effective_date <= run.period_end
                        for change in changes
                    )
                    or (
                        any(change.field_name == "basic_salary"
                            and run.period_start < change.effective_date <= run.period_end
                            for change in changes)
                        and expected_base_salary(
                            db, item.employee_id, Decimal(snapshot["basic_salary"]), changes,
                            run.period_start, run.period_end,
                        ) != Decimal(item.base_salary)
                    )
                ):
                    stale_codes.append(item.employee_code_snapshot)
        # Missing-employee alert: an active service period in this month with
        # no payroll item in the run (e.g. an employee entered after the draft
        # was created). Alert only; inclusion is an HR decision.
        missing_employees = []
        if run.status in {"draft", "reopened"}:
            item_employee_ids = {item.employee_id for item in items}
            active_periods = db.scalars(
                select(EmployeeServicePeriod).where(
                    EmployeeServicePeriod.start_date <= run.period_end,
                    or_(
                        EmployeeServicePeriod.end_date.is_(None),
                        EmployeeServicePeriod.end_date >= run.period_start,
                    ),
                )
            ).all()
            missing_ids = sorted({p.employee_id for p in active_periods} - item_employee_ids)
            # The page's language decides the spelling, as it does in the row beside the alert: the raw `full_name`
            # listed Arabic names on the English and Chinese pages (reviewer 3, 10 Dec 2026).
            for missing_id in missing_ids:
                employee = db.get(Employee, missing_id)
                if employee is not None:
                    missing_employees.append(
                        f"{employee.code} — {_name_label(employee, getattr(request.state, 'language', 'ar'))}")
        # The page's totals are the register's own: the sum of the printed cells, so the header, the cards and the
        # printed sheet read the same figure instead of 6,733.33 beside 6,733 beside 6,155 (11 Dec 2026).
        from app.payroll_register import printed_totals
        from app.print_amounts import printed_total, rounding_gap

        printed_gross, printed_deductions, printed_net, printed_carried = printed_totals(items)
        totals = {
            "count": len(items),
            "gross": printed_gross,
            "deductions": printed_deductions,
            "net": printed_net,
            "leave_cash": printed_total([financials[item.id]["leave_cash"] for item in items]),
            "paid": printed_total([summaries[item.id][0] for item in items]),
            "due": printed_total([summaries[item.id][1] for item in items]),
            # The amount carried to next month is its own figure, not rounding: a shortfall row holds its net at zero
            # and the excess sits in the carried column, so the header read 500 of «فرق التقريب» that was 500 carried
            # on the screen the month is approved from (12 Dec 2026). The same equation the register and the payslip
            # print, so a difference that really is rounding still says so.
            "carried": printed_carried,
            "gap": rounding_gap(printed_net, printed_gross, printed_deductions, printed_carried),
        }
        # What-if simulation (GET, read-only): transient copies recomputed by
        # the payroll engine; nothing is written, approved or audited.
        from app.payroll_simulation import (
            ADJUSTABLE_FIELDS, FIELD_LABELS, simulate_run_adjustment,
        )
        sim_params = {
            "field": request.query_params.get("sim_field") or "",
            "mode": request.query_params.get("sim_mode") or "add",
            "value": request.query_params.get("sim_value") or "",
            "employee": request.query_params.get("sim_employee") or "",
        }
        payments_by_item = {}
        for payment in payments:
            payments_by_item.setdefault(payment.payroll_item_id, []).append(payment)
        simulation = None
        simulation_error = False
        if sim_params["field"]:
            try:
                employee_ids = [int(sim_params["employee"])] if sim_params["employee"] else None
                simulation = simulate_run_adjustment(
                    db, run.id,
                    field=sim_params["field"], mode=sim_params["mode"],
                    value=sim_params["value"], employee_ids=employee_ids,
                )
            except (ValueError, TypeError):
                simulation_error = True
        from app.payroll_workflow import deduction_decisions, deduction_line_amounts
        # One row per line HR may approve or cancel, with the amount that will be paid and the figure the engine
        # put on the item beside it. A cancelled line stays visible at zero with its reason.
        deduction_cards = {}
        for item in items:
            effective = deduction_line_amounts(item)
            decisions = deduction_decisions(item)
            rows = []
            for kind, label, column, hint_label, hint_value in (
                ("lateness", "خصم تأخير/انصراف مبكر", "lateness_deduction", "دقيقة تأخير", item.late_minutes),
                ("absence", "خصم غياب", "absence_deduction", "يوم غياب", item.absence_days),
                ("other", "خصومات أخرى", "other_deductions", None, None),
                ("sanction", "خصم الجزاءات", "staff_sanction_amount", None, None),
            ):
                decision = decisions.get(kind) or {}
                rows.append({
                    "kind": kind, "label": label,
                    "amount": effective[column], "stored": Decimal(getattr(item, column) or 0),
                    "hint_label": hint_label, "hint_value": hint_value,
                    "status": decision.get("status"), "reason": decision.get("reason"),
                    "by": decision.get("by"), "at": decision.get("at"),
                })
            deduction_cards[item.id] = rows
        # The reason box appears only for a monthly line that grew past the recorded attendance surplus
        # (question 14, 8 Dec 2026): an unchanged figure needs nothing from HR.
        from app.overtime_day_award import month_attendance_surplus_hours, previous_monthly_overtime_hours
        _previous_monthly = previous_monthly_overtime_hours(db, run)
        monthly_overtime_reason_needed = any(
            it.overtime_daily_digest is None
            and Decimal(it.overtime_hours or 0) > 0
            and _previous_monthly.get(str(it.id)) != str(it.overtime_hours or 0)
            and Decimal(it.overtime_hours or 0) > month_attendance_surplus_hours(db, run, it.employee_id)
            for it in items
        )
        # A carried amount that is already a recorded debt is not "carried to next month": the debt is the instrument
        # that holds that money, and the card has to say so or HR reads the line and looks for the entry elsewhere
        # (review D10, 9 Dec 2026).
        from app.models import EmployeeDebt
        debt_item_ids = set(db.scalars(select(EmployeeDebt.payroll_item_id).where(
            EmployeeDebt.payroll_item_id.in_([it.id for it in items] or [-1]))))
        # A carried-in deduction now has a source month and a state, so the card can name where it came from and offer
        # the one action that takes it off this month (10 Dec 2026).
        from app.models import PayrollCarryIn
        carried_in_sources = {
            row.target_item_id: row.source_item_id
            for row in db.scalars(select(PayrollCarryIn).where(
                PayrollCarryIn.target_item_id.in_([it.id for it in items] or [-1]),
                PayrollCarryIn.state == "applied")).all()
        }
        source_months = {
            item_id: db.scalar(select(PayrollRun.period_start).join(
                PayrollItem, PayrollItem.payroll_run_id == PayrollRun.id).where(PayrollItem.id == item_id))
            for item_id in set(carried_in_sources.values())
        }
        # A payslip whose printed lines do not add up is shown on stored figures, so the card must say so: a card that
        # looks like every other card is the defect (11 Dec 2026). The sentence lives in its own module so all three
        # languages stay together and the screen prints a variable, never a Python-built sentence.
        printed_lines, payslip_mismatched = _printed_payslip_lines(items)
        printed_mismatch_notice = payroll_printed_mismatch.notice(
            [item.employee_name_snapshot for item in payslip_mismatched],
            getattr(request.state, "language", "ar"))
        return templates.TemplateResponse(
            request=request,
            name="payroll_run.html",
            context={
                "run": run,
                "items": items,
                "debt_item_ids": debt_item_ids,
                "carried_in_sources": carried_in_sources,
                "source_months": source_months,
                "monthly_overtime_reason_needed": monthly_overtime_reason_needed,
                "employee_names": employee_names,
                "employee_codes": employee_codes,
                "summaries": summaries,
                "financials": financials,
                "payments": payments,
                "payments_by_item": payments_by_item,
                "conflict_map": conflict_map,
                "stale_codes": stale_codes,
                # Allowances are not carried automatically, so a month where they were simply not recorded looks
                # like a month of zeroes. The screen names those employees before HR approves.
                "allowance_gap_names": _allowance_gap_names(db, run, items),
                "missing_employees": missing_employees,
                # A day whose window has no schedule behind it is never charged lateness; the screen says so before
                # HR reads the net, and it counts days, never minutes (11 Dec 2026).
                "lateness_uncharged": lateness_visibility(
                    db, run.period_start, run.period_end, getattr(request.state, "language", "ar"),
                    lambda employee: _name_label(employee, getattr(request.state, "language", "ar"))),
                "printed_lines": printed_lines,
                "payslip_mismatch": printed_mismatch_notice,
                "totals": totals,
                # The date the last payment was recorded, or None: the register block prints it instead of dating
                # a disbursement on the approval line (11 Dec 2026).
                "paid_at": last_paid_at,
                "csrf_token": get_csrf_token(request),
                "error": request.query_params.get("error"),
                # The register approval step names the rule that refused it, not one word for four different reasons.
                "error_text": _payroll_error_text(request.query_params.get("error")),
                "blocker_message": refusal_message(
                    request.query_params.get("error"), request.query_params,
                    getattr(request.state, "language", "ar"),
                ),
                "missing_departments": (
                    missing_department_files(db, run.period_start, run.period_end)
                    if request.query_params.get("error") == "missing_dept_files" else []),
                "simulation": simulation,
                "simulation_error": simulation_error,
                "sim_params": sim_params,
                "sim_field_labels": FIELD_LABELS,
                "sim_fields": sorted(ADJUSTABLE_FIELDS, key=lambda f: FIELD_LABELS[f]),
                "allowance_label": allowance_label,
                "deduction_cards": deduction_cards,
            },
        )


def _carried_amount_is_debt(db, item) -> bool:
    """A carried amount that is a recorded debt is not money carried to a next month the employee does not have."""
    from app.models import EmployeeDebt
    return db.scalar(select(EmployeeDebt.id).where(EmployeeDebt.payroll_item_id == item.id).limit(1)) is not None


def _payslip_item(db, run_id: int, item_id: int):
    run = db.get(PayrollRun, run_id)
    item = db.get(PayrollItem, item_id)
    if run is None or item is None or item.payroll_run_id != run.id:
        raise HTTPException(status_code=404, detail="قسيمة الراتب غير موجودة.")
    return run, item


# The payslip refusal, worded once here and translated by the interface catalog (app/i18n.py) for every language the
# screen speaks; the figures are filled in after translation so the placeholder survives it.
PAYSLIP_ADVANCE_SCHEDULE_MISMATCH = (
    "القسيمة مش هتتطبع: أقساط السلفة المجدولة لهذا المسير بتجمع {scheduled}، والمخصوم منها {deducted}. "
    "راجع جدول الأقساط أو السلفة قبل الطباعة."
)
PAYSLIP_DOES_NOT_ADD_UP = (
    "القسيمة مش هتتطبع: السطور المطبوعة بتجمع {gross}، والصافي المخزَّن {net}، والفرق {gap}. "
    "ده مش فرق تقريب — السجل محتاج إعادة حساب قبل الطباعة."
)


def _latin_name_refusal(language: str) -> HTTPException:
    """The refusal for a document with no Latin name to print, in the page's own language (10 Dec 2026)."""
    from app.ar_translit import LatinNameRequired
    from app.i18n import translate_text

    return HTTPException(status_code=409, detail=translate_text(str(LatinNameRequired()), language))


def _payslip_refusal(refusal, language: str) -> HTTPException:
    """The 409 both payslip files answer with, in the page's own language.

    One handler for the PDF and the workbook: the same two refusals, the same sentences, the same code. The workbook
    route caught neither, so a record that refuses to print reached HR as a server error (10 Dec 2026).
    """
    from app.i18n import translate_text
    from app.payslip import PayslipAdvanceScheduleMismatch, PayslipDoesNotAddUpError
    from app.print_amounts import fmt_pounds

    if isinstance(refusal, PayslipAdvanceScheduleMismatch):
        template = translate_text(PAYSLIP_ADVANCE_SCHEDULE_MISMATCH, language)
        return HTTPException(status_code=409, detail=template.format(
            scheduled=fmt_pounds(refusal.scheduled), deducted=fmt_pounds(refusal.deducted)))
    if isinstance(refusal, PayslipDoesNotAddUpError):
        template = translate_text(PAYSLIP_DOES_NOT_ADD_UP, language)
        return HTTPException(status_code=409, detail=template.format(
            gross=fmt_pounds(refusal.gross), net=fmt_pounds(refusal.net), gap=fmt_pounds(refusal.gap)))
    raise refusal


@app.get("/payroll/runs/{run_id}/items/{item_id}/payslip.pdf")
def payroll_item_payslip(
    run_id: int,
    item_id: int,
    request: Request,
    blank: bool = False,
    admin: AdminAccount = Depends(require_payroll_access),
):
    from app.payroll_register_flow import payslip_allowed
    from app.payslip import build_payslip_pdf
    from app.ar_translit import LatinNameRequired

    with SessionLocal() as db:
        run, item = _payslip_item(db, run_id, item_id)
        if not payslip_allowed(run):
            raise HTTPException(status_code=403, detail="طباعة القسائم تبدأ بعد اعتماد كشف الرواتب من المدير المالي.")
        totals = payment_totals(db, item)
        # blank=1 prints the same payslip with every value left empty, to be filled by hand
        # (Mo, 5 Dec 2026: blank printing of the payslip).
        from app.payslip import PayslipAdvanceScheduleMismatch, PayslipDoesNotAddUpError

        try:
            pdf = build_payslip_pdf(run, item, totals, datetime.now(timezone.utc), language=request.state.language,
                                    blank=blank, settled_by_debt=_carried_amount_is_debt(db, item))
        except (PayslipAdvanceScheduleMismatch, PayslipDoesNotAddUpError) as refusal:
            # A page whose lines do not sum to its own net is never handed to an employee (10 Dec 2026). The
            # message is an interface message, so it speaks the interface's language, not only the printed page's.
            raise _payslip_refusal(refusal, request.state.language) from refusal
        except LatinNameRequired as refusal:
            # An English or Chinese payslip never carries the Arabic name; it stops and asks for the Latin one.
            raise _latin_name_refusal(request.state.language) from refusal
        filename = f"payslip-{item.employee_code_snapshot}-{run.period_start.isoformat()}.pdf"
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{filename}"', "Cache-Control": "no-store"},
    )


@app.get("/payroll/runs/{run_id}/items/{item_id}/payslip.xlsx")
def payroll_item_payslip_xlsx(
    run_id: int,
    item_id: int,
    request: Request,
    admin: AdminAccount = Depends(require_payroll_access),
):
    from app.payroll_register_flow import payslip_allowed
    from app.payslip import build_payslip_xlsx
    from app.ar_translit import LatinNameRequired

    with SessionLocal() as db:
        run, item = _payslip_item(db, run_id, item_id)
        if not payslip_allowed(run):
            raise HTTPException(status_code=403, detail="طباعة القسائم تبدأ بعد اعتماد كشف الرواتب من المدير المالي.")
        totals = payment_totals(db, item)
        from app.payslip import PayslipAdvanceScheduleMismatch, PayslipDoesNotAddUpError

        try:
            content = build_payslip_xlsx(run, item, totals, datetime.now(timezone.utc),
                                         language=request.state.language,
                                         settled_by_debt=_carried_amount_is_debt(db, item))
        except (PayslipAdvanceScheduleMismatch, PayslipDoesNotAddUpError) as refusal:
            # The workbook answers what the PDF answers: the same two refusals, the same sentences, the same 409.
            raise _payslip_refusal(refusal, request.state.language) from refusal
        except LatinNameRequired as refusal:
            raise _latin_name_refusal(request.state.language) from refusal
        filename = f"payslip-{item.employee_code_snapshot}-{run.period_start.isoformat()}.xlsx"
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "no-store"},
    )


def _payroll_error_text(code: str | None) -> str:
    """The owner sentence for a refusal code on the payroll run screen and the debts screen, or '' for none."""
    from app.refusal_messages import sentence_for_code
    return sentence_for_code(code)


def _receipt_error_text(code: str | None) -> str:
    """The owner sentence for a refused receipt, looked up by the code the redirect carries."""
    from app.refusal_messages import RECEIPT_SENTENCES, sentence_for_code
    return sentence_for_code(code, RECEIPT_SENTENCES)


@app.get("/payroll/runs/{run_id}/items/{item_id}/payslip", response_class=HTMLResponse)
def payroll_item_payslip_entry(
    run_id: int,
    item_id: int,
    request: Request,
    admin: AdminAccount = Depends(require_payroll_access),
):
    """Print entry: paid items open the PDF at once; unpaid items first offer to record the receipt."""
    from app.payroll_register_flow import payslip_allowed

    with SessionLocal() as db:
        run, item = _payslip_item(db, run_id, item_id)
        pdf_url = f"/payroll/runs/{run.id}/items/{item.id}/payslip.pdf"
        allowed = payslip_allowed(run)
        paid, due, _status = payment_totals(db, item)
        if allowed and due <= 0:
            return RedirectResponse(pdf_url, status_code=303)
        return templates.TemplateResponse(
            request=request,
            name="payslip_receipt.html",
            context={
                "run": run, "item": item, "allowed": allowed, "due": due, "pdf_url": pdf_url,
                "csrf_token": get_csrf_token(request),
                "error": request.query_params.get("error"),
                "error_text": _payroll_error_text(request.query_params.get("error")),
            },
        )


@app.post("/payroll/runs/{run_id}/items/{item_id}/payslip/record", dependencies=[Depends(csrf_protect)])
def payroll_item_payslip_record(
    run_id: int,
    item_id: int,
    method: str = Form(...),
    admin: AdminAccount = Depends(require_payroll_access),
):
    from app.payroll_register_flow import RegisterFlowError, record_receipt

    entry_url = f"/payroll/runs/{run_id}/items/{item_id}/payslip"
    try:
        with SessionLocal.begin() as db:
            from app.overtime_day_award import monthly_lock_scope
            monthly_lock_scope(db)
            item = db.scalar(select(PayrollItem).where(PayrollItem.id == item_id).with_for_update())
            run = db.get(PayrollRun, run_id)
            if item is None or run is None or item.payroll_run_id != run.id:
                raise HTTPException(status_code=404, detail="قسيمة الراتب غير موجودة.")
            record_receipt(db, run, item, method, admin.username, today_cairo())
    except PayrollPaymentNotWholePoundsError:
        # A row stored before the whole-pound rule can still carry piastres in net_pay; the receipt then refuses
        # with the same readable sentence as the payment form instead of an error page.
        return RedirectResponse(f"{entry_url}?error=payment_not_whole", status_code=303)
    except (RegisterFlowError, ValueError, SQLAlchemyError) as exc:
        # The owner sees why the receipt was refused, not one word for every reason. The screen carries a code, never
        # the exception, so the log is the only place the refusal itself survives (review, 11 Dec 2026).
        logging.getLogger(__name__).warning(
            "payslip receipt refused for run %s item %s: %s", run_id, item_id, exc)
        from app.refusal_messages import owner_message
        code = owner_message(exc)[0] if not isinstance(exc, SQLAlchemyError) else 'failed'
        return RedirectResponse(f"{entry_url}?error={code}", status_code=303)
    return RedirectResponse(f"/payroll/runs/{run_id}/items/{item_id}/payslip.pdf", status_code=303)


@app.get("/payroll/runs/{run_id}/register.pdf")
def payroll_register_pdf(
    run_id: int,
    request: Request,
    admin: AdminAccount = Depends(require_payroll_access),
):
    from app.payroll_register import build_payroll_register_pdf
    from app.ar_translit import LatinNameRequired
    from app.payroll_register_flow import register_ready

    with SessionLocal() as db:
        run = db.get(PayrollRun, run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="مسير الرواتب غير موجود.")
        if not register_ready(run):
            raise HTTPException(status_code=403, detail="الكشف يُطبع بعد إرسال إشعار الجاهزية إلى المالية.")
        try:
            pdf = build_payroll_register_pdf(db, run, datetime.now(timezone.utc), language=request.state.language)
        except PayrollRegisterNotReadable as broken:
            # Nothing was printed and nothing was changed: the sheet must add up before three people sign it
            return _friendly_error_page(request, 409, "تعذّر طباعة كشف الرواتب", str(broken),
                                        details="، ".join(broken.employees))
        except LatinNameRequired as refusal:
            # An English or Chinese register never carries an Arabic name; it stops and asks for the Latin one.
            raise _latin_name_refusal(request.state.language) from refusal
        filename = f"payroll-register-{run.period_start.isoformat()}.pdf"
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{filename}"', "Cache-Control": "no-store"},
    )


@app.get("/payroll/runs/{run_id}/register.xlsx")
def payroll_register_xlsx(
    run_id: int,
    request: Request,
    admin: AdminAccount = Depends(require_payroll_access),
):
    from app.payroll_register import build_payroll_register_xlsx
    from app.ar_translit import LatinNameRequired
    from app.payroll_register_flow import register_ready

    with SessionLocal() as db:
        run = db.get(PayrollRun, run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="مسير الرواتب غير موجود.")
        if not register_ready(run):
            raise HTTPException(status_code=403, detail="الكشف يُطبع بعد إرسال إشعار الجاهزية إلى المالية.")
        try:
            content = build_payroll_register_xlsx(db, run, datetime.now(timezone.utc), language=request.state.language)
        except PayrollRegisterNotReadable as broken:
            return _friendly_error_page(request, 409, "تعذّر طباعة كشف الرواتب", str(broken),
                                        details="، ".join(broken.employees))
        except LatinNameRequired as refusal:
            raise _latin_name_refusal(request.state.language) from refusal
        filename = f"payroll-register-{run.period_start.isoformat()}.xlsx"
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "no-store"},
    )


@app.post("/payroll/runs/{run_id}/send-to-finance", dependencies=[Depends(csrf_protect)])
def payroll_send_to_finance_route(
    run_id: int,
    admin: AdminAccount = Depends(require_payroll_access),
):
    from app.payroll_register_flow import RegisterFlowError, send_to_finance

    try:
        with SessionLocal.begin() as db:
            run = db.scalar(select(PayrollRun).where(PayrollRun.id == run_id).with_for_update())
            if run is None:
                return RedirectResponse("/payroll?error=run", status_code=303)
            send_to_finance(db, run, admin.username, admin.role)
    except (RegisterFlowError, SQLAlchemyError):
        return RedirectResponse(f"/payroll/runs/{run_id}?error=send_finance", status_code=303)
    return RedirectResponse(f"/payroll/runs/{run_id}", status_code=303)


@app.post("/payroll/runs/{run_id}/register-approve", dependencies=[Depends(csrf_protect)])
def payroll_register_approve_route(
    run_id: int,
    admin: AdminAccount = Depends(require_payroll_access),
):
    from app.payroll_register_flow import RegisterFlowError, approve_register

    try:
        with SessionLocal.begin() as db:
            from app.overtime_day_award import monthly_lock_scope
            monthly_lock_scope(db)
            run = db.scalar(select(PayrollRun).where(PayrollRun.id == run_id).with_for_update())
            if run is None:
                return RedirectResponse("/payroll?error=run", status_code=303)
            approve_register(db, run, admin.username, admin.role)
    except (RegisterFlowError, ValueError, SQLAlchemyError) as exc:
        # The owner sees which rule refused the approval, not one sentence for every reason (batch 2, 11 Dec 2026).
        # The redirect carries a short code, so without this line the refusing exception left no trace anywhere.
        logging.getLogger(__name__).warning(
            "payroll register approval refused for run %s: %s", run_id, exc)
        from app.refusal_messages import owner_message
        code = owner_message(exc)[0] if not isinstance(exc, SQLAlchemyError) else 'failed'
        return RedirectResponse(f"/payroll/runs/{run_id}?error={code}", status_code=303)
    return RedirectResponse(f"/payroll/runs/{run_id}", status_code=303)


@app.get("/employees/{employee_id}/card.pdf")
def employee_card_pdf_route(
    employee_id: int,
    request: Request,
    admin: AdminAccount = Depends(require_employee_read),
):
    from app.employee_card_pdf import build_employee_card_pdf

    with SessionLocal() as db:
        employee = db.get(Employee, employee_id)
        if employee is None:
            raise HTTPException(status_code=404, detail="الموظف غير موجود.")
        try:
            pdf = build_employee_card_pdf(
                db, employee, datetime.now(timezone.utc), language=request.state.language,
                include_payroll=admin.role in (ROLE_SYSTEM_ADMIN, ROLE_FINANCE),
            )
        except ValueError as exc:
            # A card that no longer fits one page is refused on the page, in the page's language (batch 50 item 12).
            raise HTTPException(status_code=400, detail=_translate_text(str(exc), request.state.language))
        filename = f"employee-card-{employee.code}.pdf"
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{filename}"'},
    )


@app.get("/employees/{employee_id}/card.xlsx")
def employee_card_xlsx_route(
    employee_id: int,
    request: Request,
    admin: AdminAccount = Depends(require_employee_read),
):
    from app.employee_card_pdf import build_employee_card_xlsx

    with SessionLocal() as db:
        employee = db.get(Employee, employee_id)
        if employee is None:
            raise HTTPException(status_code=404, detail="الموظف غير موجود.")
        content = build_employee_card_xlsx(
            db, employee, datetime.now(timezone.utc), language=request.state.language,
            include_payroll=admin.role in (ROLE_SYSTEM_ADMIN, ROLE_FINANCE),
        )
        filename = f"employee-card-{employee.code}.xlsx"
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/payroll/runs/{run_id}/approve", dependencies=[Depends(csrf_protect)])
def approve_payroll_run_route(
    run_id: int,
    request: Request,
    reason: str = Form(""),
    admin: AdminAccount = Depends(require_payroll_access),
):
    try:
        with SessionLocal.begin() as db:
            from app.overtime_day_award import monthly_lock_scope
            monthly_lock_scope(db)
            run = db.scalar(
                select(PayrollRun).where(PayrollRun.id == run_id).with_for_update()
            )
            if run is None:
                return RedirectResponse("/payroll?error=run", status_code=303)
            approve_payroll_run(db, run, admin.username, reason=reason)
    except PayrollMonthNotEndedError:
        return RedirectResponse(f"/payroll/runs/{run_id}?error=approve_early", status_code=303)
    except AbsenceLeaveConflictError:
        return RedirectResponse(
            f"/payroll/runs/{run_id}?error=absence_leave_conflict", status_code=303
        )
    except PayrollFiguresChangedError:
        # Decision 11: approval was refused because the figures moved. Save the refreshed figures so the run screen
        # shows exactly what would be approved now; nothing is approved here. The entries approved after the draft are
        # linked here too, in the same order approval does it: without that step the saved figures would still carry
        # the old reward, the next attempt would move them again, and the run could never be approved at all
        # (reviewer3 M4 on 438ce82).
        from app.payroll_workflow import refresh_draft_run_entries, refresh_payroll_figures
        with SessionLocal.begin() as db:
            from app.overtime_day_award import monthly_lock_scope
            monthly_lock_scope(db)
            run = db.scalar(select(PayrollRun).where(PayrollRun.id == run_id).with_for_update())
            if run is not None:
                try:
                    refresh_draft_run_entries(db, run, admin.username)
                    refresh_payroll_figures(db, run)
                except ValueError:
                    # The refreshed figures cannot be saved: the carried deduction would change while a later month
                    # already exists, and payroll refuses that until the later month is recreated. The refusal that
                    # brought us here still stands and the run stays unapproved, so this saves nothing and says
                    # nothing new rather than turning a refusal into an error page
                    # (CI 47973687200 on 0bb1083, tests/test_g4_payroll_carry_real_pg.py).
                    db.rollback()
        return RedirectResponse(f"/payroll/runs/{run_id}?error=figures_changed", status_code=303)
    except MissingDepartmentFilesError:
        return RedirectResponse(f"/payroll/runs/{run_id}?error=missing_dept_files", status_code=303)
    except MonthlyOvertimeReasonRequired:
        return RedirectResponse(f"/payroll/runs/{run_id}?error=overtime_reason", status_code=303)
    except PayrollReviewRecordMissingError as missing:
        # The message names the items that have no review record, so HR knows which line to open and save.
        return _friendly_error_page(
            request, 409, "الاعتماد محتاج سجل مراجعة",
            "مفيش سجل مراجعة لأرقام البنود دي. افتح شاشة المسير عشان تتسجل الأرقام، وبعدين اعتمد.",
            details="، ".join(missing.employees))
    except (ValueError, SQLAlchemyError):
        return RedirectResponse(f"/payroll/runs/{run_id}?error=approve", status_code=303)
    return RedirectResponse(f"/payroll/runs/{run_id}", status_code=303)


@app.post("/payroll/items/{item_id}/absence-leave-review", dependencies=[Depends(csrf_protect)])
def absence_leave_review_route(
    item_id: int,
    admin: AdminAccount = Depends(require_payroll_access),
):
    with SessionLocal() as db:
        item = db.get(PayrollItem, item_id)
        if item is None:
            return RedirectResponse("/payroll?error=run", status_code=303)
        run_id = item.payroll_run_id
    try:
        with SessionLocal.begin() as db:
            from app.overtime_day_award import monthly_lock_scope
            monthly_lock_scope(db)
            review_absence_leave_conflict(db, db.get(PayrollItem, item_id), admin.username)
    except (ValueError, SQLAlchemyError) as exc:
        # "item" printed the sentence for editing an item, which is a different act: the owner pressed review and read
        # a line about deductions (review, 11 Dec 2026). The engine's own refusal now carries its code.
        from app.refusal_messages import owner_message
        code = owner_message(exc)[0] if not isinstance(exc, SQLAlchemyError) else 'failed'
        logging.getLogger(__name__).warning("absence conflict review refused for item %s: %s", item_id, exc)
        return RedirectResponse(f"/payroll/runs/{run_id}?error={code}", status_code=303)
    return RedirectResponse(f"/payroll/runs/{run_id}", status_code=303)


@app.post("/payroll/runs/{run_id}/cancel", dependencies=[Depends(csrf_protect)])
def cancel_payroll_run_route(
    run_id: int,
    reason: str = Form(""),
    admin: AdminAccount = Depends(require_payroll_access),
):
    """Cancel a draft run so its month is free again. Nothing is deleted and the reason is audited."""
    try:
        with SessionLocal.begin() as db:
            from app.overtime_day_award import monthly_lock_scope
            monthly_lock_scope(db)
            run = db.scalar(
                select(PayrollRun).where(PayrollRun.id == run_id).with_for_update()
            )
            if run is None:
                return RedirectResponse("/payroll?error=run", status_code=303)
            cancel_payroll_run(db, run, admin.username, reason=reason)
    except PayrollRunCancelRefused:
        return RedirectResponse(f"/payroll/runs/{run_id}?error=cancel_refused", status_code=303)
    except (ValueError, SQLAlchemyError):
        return RedirectResponse(f"/payroll/runs/{run_id}?error=cancel", status_code=303)
    return RedirectResponse("/payroll", status_code=303)


@app.post("/payroll/items/{item_id}/carry-in/release", dependencies=[Depends(csrf_protect)])
def release_carry_in_route(
    item_id: int,
    reason: str = Form(""),
    admin: AdminAccount = Depends(require_payroll_access),
):
    """Release a carried-in deduction: the month it came from no longer owes it, so the later month stops taking it.

    The automatic path is cancelling the source run. This is the other door, for the case the source month still stands
    but the excess is no longer owed, and it needs the same written reason and writes the same audit row.
    """
    with SessionLocal() as db:
        item = db.get(PayrollItem, item_id)
        if item is None:
            return RedirectResponse("/payroll?error=run", status_code=303)
        run_id = item.payroll_run_id
    try:
        with SessionLocal.begin() as db:
            from app.overtime_day_award import monthly_lock_scope
            monthly_lock_scope(db)
            from app.models import PayrollCarryIn
            carry = db.scalar(select(PayrollCarryIn).where(
                PayrollCarryIn.target_item_id == item_id, PayrollCarryIn.state == "applied"))
            if carry is None:
                return RedirectResponse(f"/payroll/runs/{run_id}?error=carry_release", status_code=303)
            # Release changes what a month takes, so it belongs to a month that has not been approved yet. On an
            # approved or closed run the service would only write an audit line and leave the money deducted, which
            # reads as "released" while the employee stays short (Grok review, 11 Dec 2026). The page does not offer
            # the button there either; this is the second door, for a request posted by hand.
            run = db.get(PayrollRun, run_id)
            if run is None or run.status not in {"draft", "reopened"}:
                return RedirectResponse(f"/payroll/runs/{run_id}?error=carry_release", status_code=303)
            release_carry_in(db, source_item_id=carry.source_item_id, reason=reason, actor=admin.username)
    except ValueError:
        # The service refuses a blank reason; the page says so in words instead of a database error.
        return RedirectResponse(f"/payroll/runs/{run_id}?error=carry_release_reason", status_code=303)
    except SQLAlchemyError:
        return RedirectResponse(f"/payroll/runs/{run_id}?error=carry_release", status_code=303)
    return RedirectResponse(f"/payroll/runs/{run_id}", status_code=303)


@app.post("/payroll/runs/{run_id}/close", dependencies=[Depends(csrf_protect)])
def close_payroll_run_route(
    run_id: int,
    reason: str = Form(""),
    admin: AdminAccount = Depends(require_payroll_access),
):
    try:
        with SessionLocal.begin() as db:
            from app.overtime_day_award import monthly_lock_scope
            monthly_lock_scope(db)
            run = db.scalar(
                select(PayrollRun).where(PayrollRun.id == run_id).with_for_update()
            )
            if run is None:
                return RedirectResponse("/payroll?error=run", status_code=303)
            close_payroll_run(db, run, admin.username, reason=reason)
    except MonthlyOvertimeReasonRequired:
        return RedirectResponse(f"/payroll/runs/{run_id}?error=overtime_reason", status_code=303)
    except AdvanceDeductionsChangedError:
        # The run is approved; what moved is the advance deduction. Saying "approve it first" would send HR to a wall.
        return RedirectResponse(f"/payroll/runs/{run_id}?error=advance_deduction_changed", status_code=303)
    except (ValueError, SQLAlchemyError):
        return RedirectResponse(f"/payroll/runs/{run_id}?error=close", status_code=303)
    return RedirectResponse(f"/payroll/runs/{run_id}", status_code=303)


def _posted_form_fields(request: Request) -> frozenset:
    """Names present in the posted form, so absent fields keep their stored values.
    FastAPI has already parsed the form for the Form() parameters and Starlette caches it on the
    request; reading the cache avoids an extra route dependency."""
    form = getattr(request, "_form", None)
    return frozenset(form.keys()) if form is not None else frozenset()


@app.post("/payroll/items/{item_id}/update", dependencies=[Depends(csrf_protect)])
def update_payroll_item_route(
    item_id: int,
    request: Request,
    attendance_bonus: Decimal | None = Form(None),
    performance_bonus: Decimal | None = Form(None),
    occupancy_bonus: Decimal | None = Form(None),
    overtime_hours: Decimal | None = Form(None),
    other_bonus: Decimal | None = Form(None),
    absence_days: Decimal | None = Form(None),
    lateness_deduction: Decimal | None = Form(None),
    insurance_share: Decimal | None = Form(None),
    taxes: Decimal | None = Form(None),
    other_deductions: Decimal | None = Form(None),
    note: str | None = Form(None),
    admin: AdminAccount = Depends(require_payroll_access),
):
    run_id = None
    posted_fields = _posted_form_fields(request)
    try:
        with SessionLocal.begin() as db:
            from app.overtime_day_award import monthly_lock_scope
            monthly_lock_scope(db)
            item = db.scalar(
                select(PayrollItem).where(PayrollItem.id == item_id).with_for_update()
            )
            if item is None:
                return RedirectResponse("/payroll?error=item", status_code=303)
            run_id = item.payroll_run_id
            update_payroll_item(
                db,
                item,
                {
                    **{key: (value if value is not None else Decimal("0"))
                       for key, value in {
                           "attendance_bonus": attendance_bonus,
                           "performance_bonus": performance_bonus,
                           "occupancy_bonus": occupancy_bonus,
                           "other_bonus": other_bonus,
                           "absence_days": absence_days,
                           "lateness_deduction": lateness_deduction,
                           "insurance_share": insurance_share,
                           "taxes": taxes,
                           "other_deductions": other_deductions,
                       }.items() if key in posted_fields},
                    **({"overtime_hours": overtime_hours} if overtime_hours is not None else {}),
                    **({"note": note or ""} if "note" in posted_fields else {}),
                },
                admin.username,
                getattr(request.state, "language", "ar"),
            )
    except PayrollBlocked as blocked:
        return RedirectResponse(f"/payroll/runs/{run_id}?{blocked.query()}", status_code=303)
    except (ValueError, SQLAlchemyError):
        return RedirectResponse(f"/payroll/runs/{run_id}?error=item", status_code=303)
    return RedirectResponse(f"/payroll/runs/{run_id}", status_code=303)


def _decide_deduction_line(item_id: int, kind: str, *, approve: bool, reason: str | None,
                           admin: AdminAccount):
    """Approve or cancel one deduction line. Same people and same run states as editing the item by hand."""
    run_id = None
    try:
        with SessionLocal.begin() as db:
            from app.overtime_day_award import monthly_lock_scope
            monthly_lock_scope(db)
            item = db.scalar(
                select(PayrollItem).where(PayrollItem.id == item_id).with_for_update()
            )
            if item is None:
                return RedirectResponse("/payroll?error=item", status_code=303)
            run_id = item.payroll_run_id
            decide_deduction_line(db, item, kind=kind, approve=approve, reason=reason, actor=admin.username)
    except (ValueError, SQLAlchemyError) as exc:
        # The engine's own refusal, not one dead word for every reason (review, 11 Dec 2026): three different refusals
        # used to land on "deduction", and the screen printed "the operation could not be done" for all of them.
        from app.refusal_messages import owner_message
        code = owner_message(exc)[0] if not isinstance(exc, SQLAlchemyError) else 'failed'
        logging.getLogger(__name__).warning("deduction decision refused for item %s: %s", item_id, exc)
        return RedirectResponse(f"/payroll/runs/{run_id}?error={code}", status_code=303)
    return RedirectResponse(f"/payroll/runs/{run_id}", status_code=303)


@app.post("/payroll/items/{item_id}/deductions/{kind}/approve", dependencies=[Depends(csrf_protect)])
def approve_deduction_line_route(
    item_id: int,
    kind: str,
    admin: AdminAccount = Depends(require_payroll_access),
):
    return _decide_deduction_line(item_id, kind, approve=True, reason=None, admin=admin)


@app.post("/payroll/items/{item_id}/deductions/{kind}/cancel", dependencies=[Depends(csrf_protect)])
def cancel_deduction_line_route(
    item_id: int,
    kind: str,
    reason: str | None = Form(None),
    admin: AdminAccount = Depends(require_payroll_access),
):
    return _decide_deduction_line(item_id, kind, approve=False, reason=reason, admin=admin)


@app.post("/payroll/items/{item_id}/overtime-approve", dependencies=[Depends(csrf_protect)])
def approve_overtime_route(
    item_id: int,
    admin: AdminAccount = Depends(require_payroll_access),
):
    run_id = None
    try:
        with SessionLocal.begin() as db:
            from app.overtime_day_award import monthly_lock_scope
            monthly_lock_scope(db)
            item = db.scalar(
                select(PayrollItem).where(PayrollItem.id == item_id).with_for_update()
            )
            if item is None:
                return RedirectResponse("/payroll?error=item", status_code=303)
            run_id = item.payroll_run_id
            approve_overtime(db, item, admin.username)
    except (ValueError, SQLAlchemyError) as exc:
        # Same reason as the deduction line above: run state, daily overtime, and no positive hours are three different
        # refusals, and each has its own sentence now (review, 11 Dec 2026).
        from app.refusal_messages import owner_message
        code = owner_message(exc)[0] if not isinstance(exc, SQLAlchemyError) else 'failed'
        logging.getLogger(__name__).warning("overtime approval refused for item %s: %s", item_id, exc)
        return RedirectResponse(f"/payroll/runs/{run_id}?error={code}", status_code=303)
    return RedirectResponse(f"/payroll/runs/{run_id}", status_code=303)


@app.post("/payroll/items/{item_id}/payments", dependencies=[Depends(csrf_protect)])
def add_payroll_payment_route(
    item_id: int,
    amount: Decimal = Form(...),
    paid_date: date = Form(...),
    method: str = Form(...),
    reference: str = Form(""),
    admin: AdminAccount = Depends(require_payroll_access),
):
    run_id = None
    try:
        with SessionLocal.begin() as db:
            from app.overtime_day_award import monthly_lock_scope
            monthly_lock_scope(db)
            item = db.scalar(
                select(PayrollItem).where(PayrollItem.id == item_id).with_for_update()
            )
            if item is None:
                return RedirectResponse("/payroll?error=item", status_code=303)
            run_id = item.payroll_run_id
            add_payroll_payment(
                db,
                item,
                amount=amount,
                paid_date=paid_date,
                method=method,
                reference=reference,
                actor=admin.username,
            )
    except PayrollPaymentNotWholePoundsError:
        return RedirectResponse(f"/payroll/runs/{run_id}?error=payment_not_whole", status_code=303)
    # ArithmeticError as well as ValueError: a decimal operation that fails on an amount the form let through is a
    # refusal the clerk can act on, not a 500.
    except (ValueError, ArithmeticError, SQLAlchemyError):
        return RedirectResponse(f"/payroll/runs/{run_id}?error=payment", status_code=303)
    return RedirectResponse(f"/payroll/runs/{run_id}", status_code=303)


@app.post("/payroll/payments/{payment_id}/correct", dependencies=[Depends(csrf_protect)])
def correct_payroll_payment_route(
    payment_id: int,
    corrected_amount: Decimal = Form(...),
    reason: str = Form(...),
    admin: AdminAccount = Depends(require_payroll_access),
):
    run_id = None
    try:
        with SessionLocal.begin() as db:
            from app.overtime_day_award import monthly_lock_scope
            monthly_lock_scope(db)
            payment = db.scalar(
                select(PayrollPayment).where(PayrollPayment.id == payment_id).with_for_update()
            )
            if payment is None:
                return RedirectResponse("/payroll?error=payment", status_code=303)
            # Lock the payroll item too, in the same order as the add-payment
            # route, so a correction can never interleave with a new payment
            # on the same item and both read a stale paid total.
            item = db.scalar(
                select(PayrollItem).where(PayrollItem.id == payment.payroll_item_id).with_for_update()
            )
            run_id = item.payroll_run_id if item is not None else None
            correct_payroll_payment(
                db,
                payment,
                corrected_amount=corrected_amount,
                reason=reason,
                actor=admin.username,
            )
    except PayrollPaymentNotWholePoundsError:
        return RedirectResponse(f"/payroll/runs/{run_id}?error=payment_not_whole", status_code=303)
    except (ValueError, SQLAlchemyError):
        return RedirectResponse(f"/payroll/runs/{run_id}?error=payment_correction", status_code=303)
    return RedirectResponse(f"/payroll/runs/{run_id}", status_code=303)


@app.get("/reports", response_class=HTMLResponse)
def reports_page(
    request: Request,
    admin: AdminAccount = Depends(get_current_admin),
):
    params = request.query_params
    selection = ReportSelection()
    active_preset = None
    with SessionLocal() as db:
        preset_id = None
        try:
            preset_id = int(params.get("preset_id", "") or 0) or None
        except ValueError:
            preset_id = None
        if preset_id is not None:
            active_preset = load_preset(db, preset_id)
        if params.get("report_type") or params.get("period") or params.get("start_date"):
            # A submitted request form (or the view page's edit link) repopulates everything.
            selection = selection_from_params(params)
            _assistant_default_fields(params, selection, admin)
        elif active_preset is not None:
            selection = ReportSelection.from_config(preset_config(active_preset))
        elif admin.role == ROLE_ASSISTANT:
            selection.report_type = REPORT_TYPE_ATTENDANCE
            selection.fields = set(_ATTENDANCE_SAFE_FIELDS)
        elif admin.role == ROLE_FINANCE:
            selection.report_type = REPORT_TYPE_PAYROLL
        _enforce_report_scope(selection, admin)
        if selection.report_type == REPORT_TYPE_PAYROLL and selection.period_choice == "this_month":
            # Payroll's "this month" is the last complete month (Mo, 6 Dec 2026), so the form shows that choice.
            selection.period_choice = "last_month"
        try:
            start, end = resolve_period(selection)
        except ValueError:
            # An inverted custom range is a date mistake the user can fix, not a server fault (
            # this escaped as a 500 and the friendly message could never be reached). The redirect carries no
            # dates, so rebuilding the page cannot raise again.
            return RedirectResponse("/reports?error=dates", status_code=303)
        employees = db.scalars(select(Employee).where(Employee.status != "incomplete").order_by(Employee.code)).all()
        departments = db.scalars(select(Department).order_by(Department.name)).all()
        presets = list_presets(db)
        allowed_types = _REPORT_TYPES_BY_ROLE.get(admin.role)
        if allowed_types is not None:
            presets = [
                preset for preset in presets
                if preset_config(preset).get("report_type") in allowed_types
            ]
    # Item 87: library cards — one per ready report type for this role, each
    # running the report with this month's default selection; plus the newest
    # saved export copies with download links. The custom builder, monthly
    # PDF and presets below stay exactly as they are.
    allowed_for_role = [
        report_type for report_type in REPORT_TYPES
        if report_type in _REPORT_TYPES_BY_ROLE.get(admin.role, set(REPORT_TYPES))
    ]
    today = datetime.now(CAIRO_TZ).date()
    month_start = today.replace(day=1)
    # Both cards below carry payroll, and payroll needs whole months (Mo, 6 Dec 2026), so they point at the last
    # complete month instead of the current one.
    previous_month_end = month_start - timedelta(days=1)
    complete_start = previous_month_end.replace(day=1)
    library_cards = []
    for report_type in allowed_for_role:
        if report_type == REPORT_TYPE_COMPREHENSIVE:
            # No preview exists for the comprehensive report: the card links the
            # working direct Excel export of the last complete month, labeled as such.
            run_url = (
                f"/reports/export.xlsx?report_type={report_type}"
                f"&start_date={complete_start.isoformat()}&end_date={previous_month_end.isoformat()}"
            )
            action = "تصدير Excel مباشر"
        else:
            period = "last_month" if report_type == REPORT_TYPE_PAYROLL else "this_month"
            run_url = f"/reports/view?report_type={report_type}&period={period}"
            action = "توليد التقرير"
        library_cards.append({
            "type": report_type,
            "label": "مجاميع لكل مكون" if report_type == REPORT_TYPE_PAYROLL else REPORT_TYPE_LABELS[report_type],
            "description": _REPORT_LIBRARY_DESCRIPTIONS.get(report_type, ""),
            "run_url": run_url,
            "action": action,
        })
    latest_files = _list_latest_report_files()
    return templates.TemplateResponse(
        request=request,
        name="reports.html",
        context={
            "selection": selection,
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "full_year_warning": (end - start).days >= 300,
            "employees": employees,
            "departments": departments,
            "presets": presets,
            "active_preset": active_preset,
            "field_group_defs": FIELD_GROUP_DEFS,
            "field_groups_by_type": FIELD_GROUPS_BY_TYPE,
            "report_types": [
                report_type for report_type in REPORT_TYPES
                if report_type in _REPORT_TYPES_BY_ROLE.get(admin.role, set(REPORT_TYPES))
            ],
            "report_type_labels": REPORT_TYPE_LABELS,
            "monthly_option_labels": MONTHLY_OPTION_LABELS,
            "monthly_allowed_options": sorted(monthly_options_for_types(_monthly_allowed_types(admin))),
            "csrf_token": get_csrf_token(request),
            "error": params.get("error"),
            "saved": params.get("saved"),
            "deleted": params.get("deleted"),
            "library_cards": library_cards,
            "latest_files": latest_files,
            "can_download_files": admin.role not in _REPORT_TYPES_BY_ROLE,
        },
    )


_REPORT_LIBRARY_DESCRIPTIONS = {
    REPORT_TYPE_PAYROLL: "مجاميع الرواتب لكل مكون، مع تفاصيل الموظفين مجمعة حسب القسم",
    REPORT_TYPE_ATTENDANCE: "سجلات الحضور والانصراف والغياب والوقت الإضافي",
    REPORT_TYPE_ADVANCES: "طلبات السلف وحالاتها وأقساط السداد",
    REPORT_TYPE_LEAVE: "أرصدة الإجازات وسجلاتها",
    REPORT_TYPE_STAFF_ACTIONS: "الجزاءات والمكافآت المسجلة",
    REPORT_TYPE_COMPREHENSIVE: "كل الأقسام والبيانات في ملف واحد",
}


def _list_latest_report_files(limit: int = 10) -> list[dict]:
    """Newest saved export copies (written on every xlsx/pdf export) for the
    reports library's latest-files list; newest first, names only — contents
    are served by the guarded download route."""
    try:
        entries = [
            entry for entry in REPORTS_DIR.iterdir()
            if entry.is_file() and (
                _REPORT_FILE_NAME_RE.match(entry.name) or _REPORT_FILE_NAME_LEGACY_RE.match(entry.name)
            )
        ]
    except OSError as exc:
        # An unreadable reports folder looked exactly like an empty one on the screen (11 Dec 2026).
        logging.getLogger(__name__).warning("the reports directory could not be listed: %s", exc)
        return []
    entries.sort(key=lambda entry: entry.stat().st_mtime, reverse=True)
    files = []
    for entry in entries[:limit]:
        try:
            stat = entry.stat()
        except OSError as exc:
            logging.getLogger(__name__).debug("a report file disappeared while the list was built: %s (%s)",
                                              entry, exc)
            continue
        # The name pattern is anchored: MY_HR_Report_<start>_<end>_…, so the
        # date offsets are safe for a friendly display label.
        files.append({
            "name": entry.name,
            "kind": (
                "monthly" if "_monthly_" in entry.name
                else "custom" if _REPORT_FILE_NAME_RE.match(entry.name)
                else "legacy"
            ),
            "start": entry.name[13:23],
            "end": entry.name[24:34],
            "ext": entry.name.rsplit(".", 1)[-1].upper(),
            "size_kb": max(1, stat.st_size // 1024),
            "modified": datetime.fromtimestamp(stat.st_mtime),
        })
    return files


_REPORT_FILE_NAME_RE = re.compile(
    r"^MY_HR_Report_\d{4}-\d{2}-\d{2}_\d{4}-\d{2}-\d{2}_(employee-\d+|all-employees)_\d{8}-\d{6}-\d+_(custom|monthly)_?[0-9a-f]{8}\.(xlsx|pdf)$"
)
# Pre-kind filenames (before the kind segment existed) are still listed and
# downloadable; they just carry a generic label.
_REPORT_FILE_NAME_LEGACY_RE = re.compile(
    r"^MY_HR_Report_\d{4}-\d{2}-\d{2}_\d{4}-\d{2}-\d{2}_(employee-\d+|all-employees)_\d{8}-\d{6}-\d+_[0-9a-f]{8}\.(xlsx|pdf)$"
)


@app.get("/reports/files/{filename}")
def reports_download_saved_file(
    filename: str,
    admin: AdminAccount = Depends(get_current_admin),
):
    """Item 87: download a saved export copy from the latest-files list.
    A copy may carry any section the generator's role allowed, so only roles
    with unrestricted report access may download: a restricted role (finance,
    assistant_manager) could otherwise read sections outside its scope. The
    name pattern and path containment check block traversal."""
    if admin.role in _REPORT_TYPES_BY_ROLE:
        raise HTTPException(status_code=403, detail="هذا الجزء غير متاح لصلاحية حسابك.")
    if not (_REPORT_FILE_NAME_RE.match(filename) or _REPORT_FILE_NAME_LEGACY_RE.match(filename)):
        raise HTTPException(status_code=404, detail="الملف غير موجود.")
    path = (REPORTS_DIR / filename).resolve()
    if REPORTS_DIR.resolve() not in path.parents or not path.is_file():
        raise HTTPException(status_code=404, detail="الملف غير موجود.")
    media_type = "application/pdf" if filename.endswith(".pdf") else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return FileResponse(path, media_type=media_type, filename=filename)


def _report_export_query(request: Request, result) -> str:
    """The preview's own query with the dates the preview resolved filled in.

    The export and print routes declare start_date and end_date as required, and a library card links the preview
    with report_type and period only, so the hop from the preview to Excel, PDF or direct print has to carry the
    resolved dates (every card except comprehensive landed on the validation page).
    """
    from urllib.parse import urlencode

    params = [(key, value) for key, value in request.query_params.multi_items()
              if key not in ("start_date", "end_date")]
    params.append(("start_date", result.start_date.isoformat()))
    params.append(("end_date", result.end_date.isoformat()))
    return urlencode(params)


@app.get("/reports/view", response_class=HTMLResponse)
def view_hr_report(
    request: Request,
    admin: AdminAccount = Depends(get_current_admin),
):
    selection = selection_from_params(request.query_params)
    _assistant_default_fields(request.query_params, selection, admin)
    _enforce_report_scope(selection, admin)
    if selection.report_type == REPORT_TYPE_COMPREHENSIVE:
        return RedirectResponse(f"/reports?error=comprehensive&{request.url.query}", status_code=303)
    try:
        with SessionLocal() as db:
            # The preview renders in the UI language, like the PDF and the workbook exported from the same page
            # (item Q).
            result = build_report(db, selection, language=getattr(request.state, "language", "ar"))
    except PartialPayrollMonth as exc:
        # Mo, 6 Dec 2026 (option 3 of three): a partial month is refused for payroll, and the page
        # names the months that have to be whole.
        logger.warning("payroll report refused: partial month(s) %s", list(exc.months))
        return RedirectResponse("/reports?error=partial_month&months=" + ",".join(str(m) for m in exc.months)
                                + "&" + request.url.query, status_code=303)
    except ValueError:
        return RedirectResponse(f"/reports?error=dates&{request.url.query}", status_code=303)
    except SQLAlchemyError:
        return RedirectResponse(f"/reports?error=report&{request.url.query}", status_code=303)
    except ReportBreakdownDoesNotAddUp as exc:
        # A month whose printed lines do not add up is refused, and the screen names the payslip and the difference
        # instead of a bare 500 with a generic sentence (11 Dec 2026).
        logger.warning("report refused: %s", exc)
        language = getattr(request.state, "language", "ar")
        return templates.TemplateResponse(
            request=request, name="report_refusal.html", status_code=409,
            context={"admin": admin.username, "heading": report_breakdown_refusal.heading(language),
                     "sentence": report_breakdown_refusal.sentence(exc, language)})
    return templates.TemplateResponse(
        request=request,
        name="report_view.html",
        context={
            "result": result,
            "payroll_warning": (payroll_draft_warning(getattr(request.state, "language", "ar") or "ar")
                                if selection.report_type == REPORT_TYPE_PAYROLL
                                and payroll_has_drafts(db, result.start_date, result.end_date) else None),
            "warning_sep": list_sep(request.state.language),
            "query_string": request.url.query,
            "export_query": _report_export_query(request, result),
            "breakdown_defs": PAYROLL_BREAKDOWN_DEFS,
            "paper": report_paper_content(result),
            "period_month": (
                (month_label(result.start_date).rsplit(" ", 1)[0], str(result.start_date.year))
                if result.start_date.month == result.end_date.month
                and result.start_date.year == result.end_date.year
                else None
            ),
        },
    )


@app.post("/reports/presets", dependencies=[Depends(csrf_protect)])
async def save_report_preset_route(
    request: Request,
    admin: AdminAccount = Depends(get_current_admin),
):
    form = await request.form()
    name = str(form.get("preset_name", "")).strip()
    config = preset_config_from_params(form)
    _enforce_report_scope(ReportSelection.from_config(config), admin)
    try:
        with SessionLocal() as db:
            preset = save_preset(
                db, name, config, admin.username,
                existing_check=lambda stored: _enforce_report_scope(ReportSelection.from_config(stored), admin),
            )
            db.commit()
            preset_id = preset.id
    except ValueError:
        return RedirectResponse("/reports?error=preset", status_code=303)
    return RedirectResponse(f"/reports?saved=1&preset_id={preset_id}", status_code=303)


@app.post("/reports/presets/{preset_id}/delete", dependencies=[Depends(csrf_protect)])
def delete_report_preset_route(
    preset_id: int,
    admin: AdminAccount = Depends(get_current_admin),
):
    with SessionLocal() as db:
        if delete_preset(
            db, preset_id,
            existing_check=lambda stored: _enforce_report_scope(ReportSelection.from_config(stored), admin),
        ):
            db.commit()
    return RedirectResponse("/reports?deleted=1", status_code=303)


def _custom_report_requested(params) -> bool:
    return bool(params.get("report_type") or params.get("fields"))


_PAYROLL_REPORT_FIELD_KEYS = {key for key, _label in PAYROLL_FIELD_DEFS}
# National ID / passport numbers are personal identifiers outside the approved
# assistant scope, so attendance reports keep names and codes only.
_ASSISTANT_FORBIDDEN_FIELDS = _PAYROLL_REPORT_FIELD_KEYS | {"emp_id_proof"}
_ATTENDANCE_SAFE_FIELDS = {
    key for key, _label in EMPLOYEE_FIELD_DEFS + ATTENDANCE_FIELD_DEFS
} - _ASSISTANT_FORBIDDEN_FIELDS

# Report types each role may run: the finance role owns payroll, advances and
# sanctions/rewards with read-only attendance, and reads leave records and
# balances read-only (Mo, WhatsApp 2026-11-22 22:20:06; commit b532de4). The
# comprehensive export (which embeds the leave sheet) stays with the system
# administrator.
_REPORT_TYPES_BY_ROLE = {
    ROLE_ASSISTANT: {REPORT_TYPE_ATTENDANCE},
    ROLE_FINANCE: {
        REPORT_TYPE_PAYROLL,
        REPORT_TYPE_ATTENDANCE,
        REPORT_TYPE_ADVANCES,
        REPORT_TYPE_STAFF_ACTIONS,
        REPORT_TYPE_LEAVE,
    },
}


def _assistant_default_fields(params, selection: ReportSelection, admin: AdminAccount) -> None:
    """An assistant request with no explicit field choice gets the attendance-safe
    default set; an explicit payroll field choice stays visible so the scope check
    refuses it instead of silently trimming."""
    if admin.role != ROLE_ASSISTANT:
        return
    explicit = params.getlist("fields") if hasattr(params, "getlist") else params.get("fields")
    if not explicit:
        selection.fields = set(_ATTENDANCE_SAFE_FIELDS)


def _enforce_report_scope(selection: ReportSelection, admin: AdminAccount) -> None:
    """Each role runs only the report types its approved scope covers; the
    assistant's selection must not smuggle payroll or national-ID fields."""
    allowed = _REPORT_TYPES_BY_ROLE.get(admin.role)
    if allowed is None:
        return
    if selection.report_type not in allowed:
        raise HTTPException(status_code=403, detail="هذا الجزء غير متاح لصلاحية حسابك.")
    if admin.role == ROLE_ASSISTANT and (selection.fields & _ASSISTANT_FORBIDDEN_FIELDS):
        raise HTTPException(status_code=403, detail="هذا الجزء غير متاح لصلاحية حسابك.")


_BILINGUAL_REFUSED = "التقارير ثنائية اللغة غير متاحة لتقارير الرواتب والتقرير الشامل. اختر لغة واحدة."

PARTIAL_MONTH_REFUSED = "تعذر إنشاء تقرير الرواتب: الشهر يجب أن يكون كاملًا. عدّل الفترة إلى شهور كاملة."
PARTIAL_MONTH_MONTHS_LABEL = "الأشهر التي يجب أن تكون كاملة:"


def _partial_month_detail(months, language: str = "ar") -> str:
    """The refusal with the months that have to be whole, in the language of the page it lands on.

    Each part is translated on its own and the months are joined with the separator that language uses, so the
    English and Chinese messages carry no Arabic and no Arabic comma. The Arabic text is
    unchanged, character for character.
    """
    refused = _translate_text(PARTIAL_MONTH_REFUSED, language)
    label = _translate_text(PARTIAL_MONTH_MONTHS_LABEL, language)
    separator = {"en": ", ", "zh": "、"}.get(language, "، ")
    # A month can arrive as a date or as YYYY-MM text depending on the caller; joining the raw values raised
    # TypeError on the date case (batch 50, Z1).
    shown = [month if isinstance(month, str) else str(month) for month in months]
    if language == "zh":
        # Chinese runs the parts together: no space before the label or the months.
        return refused + label + separator.join(shown)
    return refused + " " + label + " " + separator.join(shown)


def _bilingual_pair(params, *, payroll: bool):
    """The requested language pair, or None. Payroll vocabulary reports are never bilingual (refused, not ignored)."""
    try:
        pair = pair_from(params.get("bilingual"))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if pair and payroll:
        raise HTTPException(status_code=400, detail=_BILINGUAL_REFUSED)
    return pair


@app.get("/reports/export.xlsx")
def export_hr_reports(
    request: Request,
    start_date: date,
    end_date: date,
    employee_id: int | None = None,
    admin: AdminAccount = Depends(get_current_admin),
):
    params = request.query_params
    if admin.role != "system_admin" and not _custom_report_requested(params):
        # The all-modules workbook includes payroll and leave sheets.
        raise HTTPException(status_code=403, detail="هذا الجزء غير متاح لصلاحية حسابك.")
    try:
        with SessionLocal() as db:
            if _custom_report_requested(params):
                selection = selection_from_params(params)
                _assistant_default_fields(params, selection, admin)
                _enforce_report_scope(selection, admin)
                pair = _bilingual_pair(params, payroll=selection.report_type in (REPORT_TYPE_COMPREHENSIVE, REPORT_TYPE_PAYROLL))
                if selection.report_type == REPORT_TYPE_COMPREHENSIVE:
                    content = build_hr_workbook(db, start_date, end_date, employee_id=selection.employee_id, language=request.state.language)
                elif pair:
                    content = build_bilingual(pair, lambda lg: build_custom_workbook(db, selection, language=lg), pdf=False)
                else:
                    content = build_custom_workbook(db, selection, language=request.state.language)
            else:
                pair = _bilingual_pair(params, payroll=True)
                content = build_hr_workbook(db, start_date, end_date, employee_id=employee_id, language=request.state.language)
    except PartialPayrollMonth as exc:
        raise HTTPException(status_code=400, detail=_partial_month_detail(exc.months, request.state.language))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except SQLAlchemyError:
        raise HTTPException(status_code=503, detail="تعذر إنشاء التقرير بسبب خطأ في قاعدة البيانات.")
    _save_report_copy(content, "xlsx", start_date, end_date, employee_id)
    filename = f"MY_HR_Report_{start_date.isoformat()}_{end_date.isoformat()}.xlsx"
    from urllib.parse import quote
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
    )



@app.get("/reports/export.pdf")
def export_hr_reports_pdf(
    request: Request,
    start_date: date,
    end_date: date,
    employee_id: int | None = None,
    admin: AdminAccount = Depends(get_current_admin),
):
    params = request.query_params
    if admin.role != "system_admin" and not _custom_report_requested(params):
        # The all-modules PDF includes payroll and leave sections.
        raise HTTPException(status_code=403, detail="هذا الجزء غير متاح لصلاحية حسابك.")
    try:
        with SessionLocal() as db:
            if _custom_report_requested(params):
                selection = selection_from_params(params)
                _assistant_default_fields(params, selection, admin)
                _enforce_report_scope(selection, admin)
                pair = _bilingual_pair(params, payroll=selection.report_type in (REPORT_TYPE_COMPREHENSIVE, REPORT_TYPE_PAYROLL))
                if selection.report_type == REPORT_TYPE_COMPREHENSIVE:
                    content = build_hr_pdf(db, start_date, end_date, employee_id=selection.employee_id, language=request.state.language)
                elif pair:
                    content = build_bilingual(pair, lambda lg: build_custom_pdf(db, selection, language=lg), pdf=True)
                else:
                    content = build_custom_pdf(db, selection, language=request.state.language)
            else:
                pair = _bilingual_pair(params, payroll=True)
                content = build_hr_pdf(db, start_date, end_date, employee_id=employee_id, language=request.state.language)
    except PartialPayrollMonth as exc:
        raise HTTPException(status_code=400, detail=_partial_month_detail(exc.months, request.state.language))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except SQLAlchemyError:
        raise HTTPException(status_code=503, detail="تعذر إنشاء التقرير بسبب خطأ في قاعدة البيانات.")
    _save_report_copy(content, "pdf", start_date, end_date, employee_id)
    filename = f"MY_HR_Report_{start_date.isoformat()}_{end_date.isoformat()}.pdf"
    from urllib.parse import quote
    return Response(
        content=content,
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
    )

def _monthly_allowed_types(admin: AdminAccount) -> set[str] | None:
    if admin.role == ROLE_ASSISTANT:
        return {REPORT_TYPE_ATTENDANCE, REPORT_TYPE_LEAVE}
    return _REPORT_TYPES_BY_ROLE.get(admin.role)


@app.get("/reports/monthly.xlsx")
def reports_monthly_xlsx(
    request: Request,
    month: str = "",
    opt: list[int] = Query(default=[]),
    admin: AdminAccount = Depends(get_current_admin),
):
    """The same approved monthly report as an Excel workbook, one sheet per chosen section."""
    from app.report_builder import build_monthly_xlsx

    try:
        month_start = date.fromisoformat((month or "").strip() + "-01")
    except ValueError:
        raise HTTPException(status_code=400, detail="اختر شهرًا صالحًا للتقرير الشهري.")
    requested = set(opt)
    if not requested or requested - MONTHLY_ALL_OPTIONS:
        raise HTTPException(status_code=400, detail="خيارات التقرير الشهري غير صالحة.")
    allowed_options = monthly_options_for_types(_monthly_allowed_types(admin))
    rejected = requested - allowed_options
    if rejected:
        names = list_sep(request.state.language).join(sorted(_translate_text(MONTHLY_OPTION_LABELS[o], request.state.language) for o in rejected if o in MONTHLY_OPTION_LABELS))
        raise HTTPException(status_code=403, detail=f"{_translate_text('خيارات غير متاحة لصلاحية حسابك:', request.state.language)} {names}")
    if not requested - {10, 11}:
        raise HTTPException(status_code=403, detail="هذا الجزء غير متاح لصلاحية حسابك.")
    try:
        month_start, month_end = monthly_date_bounds(month_start, requested)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    try:
        with SessionLocal() as db:
            content = build_monthly_xlsx(db, month_start, requested, language=request.state.language,
                                        aggregate_leave=(admin.role == ROLE_ASSISTANT))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except SQLAlchemyError:
        raise HTTPException(status_code=503, detail="تعذر إنشاء التقرير بسبب خطأ في قاعدة البيانات.")
    except ReportBreakdownDoesNotAddUp as exc:
        # No workbook is written: the refusal names the payslip and the difference, and nothing half-built downloads.
        logger.warning("monthly workbook refused: %s", exc)
        raise HTTPException(status_code=409,
                            detail=report_breakdown_refusal.sentence(exc, getattr(request.state, "language", "ar")))
    _save_report_copy(content, "xlsx", month_start, month_end, kind="monthly")
    filename = f"MY_HR_Monthly_{month_start.strftime('%Y-%m')}.xlsx"
    from urllib.parse import quote
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
    )


@app.get("/reports/monthly.pdf")
def reports_monthly_pdf(
    request: Request,
    month: str = "",
    opt: list[int] = Query(default=[]),
    admin: AdminAccount = Depends(get_current_admin),
):
    """Approved monthly report: 11 checkboxes + explicit month, PDF only.

    Role scope matches the existing custom report: each option is allowed only
    when its underlying report type is in the role's approved set, and the
    assistant never receives payroll or national-ID content. Nothing is
    scheduled or sent automatically.
    """
    try:
        month_start = date.fromisoformat((month or "").strip() + "-01")
    except ValueError:
        raise HTTPException(status_code=400, detail="اختر شهرًا صالحًا للتقرير الشهري.")
    requested = set(opt)
    if not requested or requested - MONTHLY_ALL_OPTIONS:
        raise HTTPException(status_code=400, detail="خيارات التقرير الشهري غير صالحة.")
    allowed_types = _monthly_allowed_types(admin)
    allowed_options = monthly_options_for_types(allowed_types)
    rejected = requested - allowed_options
    if rejected:
        # Never silently drop options: a partial report with unannounced
        # omissions misleads. Name what the role cannot see and refuse.
        names = list_sep(request.state.language).join(sorted(_translate_text(MONTHLY_OPTION_LABELS[o], request.state.language) for o in rejected if o in MONTHLY_OPTION_LABELS))
        raise HTTPException(status_code=403, detail=f"{_translate_text('خيارات غير متاحة لصلاحية حسابك:', request.state.language)} {names}")
    options = requested
    data_options = options - {10, 11}
    if not data_options:
        raise HTTPException(status_code=403, detail="هذا الجزء غير متاح لصلاحية حسابك.")
    try:
        month_start, month_end = monthly_date_bounds(month_start, options)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    pair = _bilingual_pair(request.query_params, payroll=any(MONTHLY_OPTION_TYPE.get(o) == REPORT_TYPE_PAYROLL for o in options))
    try:
        with SessionLocal() as db:
            if pair:
                content = build_bilingual(pair, lambda lg: build_monthly_pdf(db, month_start, options, language=lg, aggregate_leave=(admin.role == ROLE_ASSISTANT)), pdf=True)
            else:
                content = build_monthly_pdf(db, month_start, options, language=request.state.language, aggregate_leave=(admin.role == ROLE_ASSISTANT))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except SQLAlchemyError:
        raise HTTPException(status_code=503, detail="تعذر إنشاء التقرير بسبب خطأ في قاعدة البيانات.")
    except ReportBreakdownDoesNotAddUp as exc:
        logger.warning("monthly pdf refused: %s", exc)
        raise HTTPException(status_code=409,
                            detail=report_breakdown_refusal.sentence(exc, getattr(request.state, "language", "ar")))
    _save_report_copy(content, "pdf", month_start, month_end, kind="monthly")
    filename = f"MY_HR_Monthly_{month_start.strftime('%Y-%m')}.pdf"
    from urllib.parse import quote
    return Response(
        content=content,
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
    )


def _telegram_context(request: Request) -> dict:
    with SessionLocal() as db:
        config = telegram_get_config(db)
    bind_link = None
    bind_expires = None
    expiry = config["bind_nonce_expires_at"]
    if (
        config["bot_username"]
        and config["bind_nonce"]
        and not config["bind_nonce_used"]
        and expiry is not None
        and expiry > datetime.now(timezone.utc)
    ):
        bind_link = telegram_bind_deep_link(config["bot_username"], config["bind_nonce"])
        bind_expires = expiry.astimezone().strftime("%Y-%m-%d %H:%M")
    return {
        "tg_configured": bool(config["bot_token"]),
        "tg_enabled": config["enabled"],
        "tg_chat_id": config["chat_id"],
        "tg_language": config["language"],
        "tg_bot_username": config["bot_username"],
        "tg_bind_link": bind_link,
        "tg_bind_expires": bind_expires,
        "tg_status": request.query_params.get("tg"),
    }


@app.get("/settings", response_class=HTMLResponse)
def settings_hub(request: Request, admin: AdminAccount = Depends(get_current_admin)):
    return templates.TemplateResponse(
        request=request, name="settings.html",
        context={"csrf_token": get_csrf_token(request)},
    )


@app.get("/settings/password", response_class=HTMLResponse)
def password_page(request: Request, admin: AdminAccount = Depends(get_current_admin)):
    return templates.TemplateResponse(
        request=request,
        name="password.html",
        context={
            "error": None,
            "success": False,
            "forced": request.query_params.get("forced") == "1" or admin.must_change_password,
            "csrf_token": get_csrf_token(request),
            **_telegram_context(request),
        },
    )


def _revalidate_actor(db, admin: AdminAccount) -> AdminAccount | None:
    """Re-read the acting system administrator INSIDE the credential write
    lock. The session was authenticated before the lock was taken, so a
    restore (or another admin) may have changed the account in between; only
    a still-active system administrator may proceed."""
    actor = db.scalar(select(AdminAccount).where(AdminAccount.username == admin.username))
    if actor is None or not actor.active or actor.role != ROLE_SYSTEM_ADMIN:
        return None
    return actor


def _sensitive_reauth(admin: AdminAccount, current_password: str) -> str:
    """Gate for sensitive in-session actions: the administrator's own current
    password, with its own failure throttle so a hijacked unlocked session
    cannot guess without limit. Returns "ok", "failed" or "locked"."""
    with SessionLocal() as db:
        if reauth_lockout_remaining(db) is not None:
            return "locked"
    if current_password and verify_password(current_password, admin.password_hash):
        with SessionLocal() as db:
            take_exclusive_credential_gate(db)
            clear_reauth_attempts(db, actor=admin.username)
        return "ok"
    with SessionLocal() as db:
        take_exclusive_credential_gate(db)
        record_failed_reauth(db, actor=admin.username)
    return "failed"


@app.post("/settings/telegram", dependencies=[Depends(csrf_protect)])
@takes_exclusive_credential_gate
def telegram_settings_save(
    request: Request,
    bot_token: str = Form(""),
    chat_id: str = Form(""),
    language: str = Form("ar"),
    enabled: str = Form(""),
    current_password: str = Form(""),
    admin: AdminAccount = Depends(require_system_admin),
):
    reauth = _sensitive_reauth(admin, current_password)
    if reauth != "ok":
        return RedirectResponse(f"/settings/password?tg={'auth_locked' if reauth == 'locked' else 'auth'}", status_code=303)
    with SessionLocal.begin() as db:
        # The mutation itself must hold the credential write lock (reauth's
        # lock ends with its own transaction) — otherwise a mid-restore
        # telegram config write can land in the half-restored window.
        take_exclusive_credential_gate(db, expected_epoch=getattr(request.state, "restore_epoch", None))
        current = telegram_get_config(db)
        token = bot_token.strip() or current["bot_token"]
        token_changed = bool(bot_token.strip()) and token != current["bot_token"]
        bot_username = None
        if bot_token.strip():
            bot_username = verify_telegram_token(token)
            if bot_username is None:
                return RedirectResponse("/settings/password?tg=bad_token", status_code=303)
        telegram_save_config(
            db,
            bot_token=token,
            chat_id=("" if token_changed else (chat_id.strip() or current["chat_id"])),
            enabled=enabled == "on",
            language=language,
            actor=admin.username,
            bot_username=bot_username,
            clear_binding=token_changed,
        )
        db.add(AuditLog(
            actor=admin.username,
            action="telegram_alerts_configured",
            entity_type="system_setting",
            entity_id="telegram_alerts",
            old_value=None,
            new_value=f"enabled={enabled == 'on'}, chat_id={'set' if (chat_id.strip() or current['chat_id']) else 'unset'}",
            reason=None,
        ))
    return RedirectResponse("/settings/password?tg=saved", status_code=303)


@app.post("/settings/telegram/bind-link", dependencies=[Depends(csrf_protect)])
@takes_exclusive_credential_gate
def telegram_bind_link(request: Request, current_password: str = Form(""), admin: AdminAccount = Depends(require_system_admin)):
    reauth = _sensitive_reauth(admin, current_password)
    if reauth != "ok":
        return RedirectResponse(f"/settings/password?tg={'auth_locked' if reauth == 'locked' else 'auth'}", status_code=303)
    with SessionLocal.begin() as db:
        take_exclusive_credential_gate(db, expected_epoch=getattr(request.state, "restore_epoch", None))
        nonce = generate_telegram_bind_nonce(db, actor=admin.username)
        if nonce is None:
            return RedirectResponse("/settings/password?tg=need_token", status_code=303)
        db.add(AuditLog(
            actor=admin.username,
            action="telegram_bind_link_created",
            entity_type="system_setting",
            entity_id="telegram_alerts",
            old_value=None,
            new_value="single-use binding nonce issued",
            reason=None,
        ))
    return RedirectResponse("/settings/password?tg=link_created", status_code=303)


@app.post("/settings/telegram/bind-confirm", dependencies=[Depends(csrf_protect)])
@takes_exclusive_credential_gate
def telegram_bind_confirm(request: Request, current_password: str = Form(""), admin: AdminAccount = Depends(require_system_admin)):
    reauth = _sensitive_reauth(admin, current_password)
    if reauth != "ok":
        return RedirectResponse(f"/settings/password?tg={'auth_locked' if reauth == 'locked' else 'auth'}", status_code=303)
    with SessionLocal.begin() as db:
        take_exclusive_credential_gate(db, expected_epoch=getattr(request.state, "restore_epoch", None))
        status = bind_telegram_chat_from_nonce(db, actor=admin.username)
        if status == "bound":
            db.add(AuditLog(
                actor=admin.username,
                action="telegram_alerts_chat_bound",
                entity_type="system_setting",
                entity_id="telegram_alerts",
                old_value=None,
                new_value="private chat bound via single-use nonce",
                reason=None,
            ))
    if status == "no_token":
        status = "need_token"
    elif status != "bound":
        status = f"bind_{status}"
    return RedirectResponse(f"/settings/password?tg={status}", status_code=303)


@app.post("/settings/telegram/test", dependencies=[Depends(csrf_protect)])
@takes_exclusive_credential_gate
def telegram_test_message(request: Request, current_password: str = Form(""), admin: AdminAccount = Depends(require_system_admin)):
    reauth = _sensitive_reauth(admin, current_password)
    if reauth != "ok":
        return RedirectResponse(f"/settings/password?tg={'auth_locked' if reauth == 'locked' else 'auth'}", status_code=303)
    with SessionLocal() as db:
        sent = send_telegram_test_message(db)
    return RedirectResponse(f"/settings/password?tg={'test_ok' if sent else 'test_failed'}", status_code=303)


@app.post("/settings/password", dependencies=[Depends(csrf_protect)])
@takes_exclusive_credential_gate
def change_password_route(
    request: Request,
    current_password: str = Form(...),
    new_password: str = Form(...),
    confirm_password: str = Form(...),
    admin: AdminAccount = Depends(get_current_admin),
):
    def render(error: str | None, success: bool = False, status_code: int = 200):
        return templates.TemplateResponse(
            request=request,
            name="password.html",
            context={
                "error": error,
                "success": success,
                "forced": admin.must_change_password and not success,
                "csrf_token": get_csrf_token(request),
                **_telegram_context(request),
            },
            status_code=status_code,
        )

    if new_password != confirm_password:
        return render("mismatch", status_code=400)
    with SessionLocal.begin() as db:
        take_exclusive_credential_gate(db, expected_epoch=getattr(request.state, "restore_epoch", None))
        db_admin = db.get(AdminAccount, admin.id)
        if db_admin is None or not verify_password(current_password, db_admin.password_hash):
            return render("wrong_current", status_code=400)
        if verify_password(new_password, db_admin.password_hash):
            return render("same", status_code=400)
        try:
            change_admin_password(db, db_admin, new_password)
        except ValueError:
            return render("too_short", status_code=400)
        db_admin.must_change_password = False
        db.add(AuditLog(
            actor=admin.username,
            action="admin_password_changed",
            entity_type="admin_account",
            entity_id="admin",
        ))
        new_session_version = db_admin.session_version
    # The rotation invalidates every other session; keep this one signed in.
    request.session["admin_session_version"] = new_session_version
    with SessionLocal.begin() as db:
        take_exclusive_credential_gate(db, expected_epoch=getattr(request.state, "restore_epoch", None))
        db.execute(
            delete(AdminSession).where(
                AdminSession.admin_account_id == admin.id,
                AdminSession.id != (request.session.get("admin_session_id") or ""),
            )
        )
    return render(None, success=True)


@app.get("/settings/accounts", response_class=HTMLResponse)
def accounts_page(request: Request, admin: AdminAccount = Depends(require_system_admin)):
    return _accounts_page_response(request)


@app.post("/settings/accounts", dependencies=[Depends(csrf_protect)])
@takes_exclusive_credential_gate
def create_account(
    request: Request,
    display_name: str = Form(...),
    username: str = Form(...),
    role: str = Form(...),
    password: str = Form(...),
    confirm_password: str = Form(...),
    reason: str = Form(...),
    admin: AdminAccount = Depends(require_system_admin),
):
    display_name = display_name.strip()
    username = username.strip()
    reason = reason.strip()
    if not display_name or not username or not reason:
        return RedirectResponse("/settings/accounts?error=missing", status_code=303)
    # Exactly one system administrator exists (the HR manager); new accounts
    # are finance or assistant-manager only.
    if role not in (ROLE_FINANCE, ROLE_ASSISTANT):
        return RedirectResponse("/settings/accounts?error=role", status_code=303)
    if password != confirm_password:
        return RedirectResponse("/settings/accounts?error=mismatch", status_code=303)
    try:
        with SessionLocal.begin() as db:
            take_exclusive_credential_gate(db, expected_epoch=getattr(request.state, "restore_epoch", None))
            existing = db.scalar(select(AdminAccount).where(AdminAccount.username == username))
            if existing is not None:
                return RedirectResponse("/settings/accounts?error=exists", status_code=303)
            account = AdminAccount(
                username=username,
                password_hash=hash_password(password),
                display_name=display_name,
                role=role,
                active=True,
            )
            db.add(account)
            db.flush()
            db.add(AuditLog(
                actor=admin.username,
                action="account_created",
                entity_type="admin_account",
                entity_id=str(account.id),
                old_value=None,
                new_value=f"{display_name} ({username}) - {role}",
                reason=reason,
            ))
    except ValueError:
        return RedirectResponse("/settings/accounts?error=weak", status_code=303)
    return RedirectResponse("/settings/accounts?saved=created", status_code=303)


@app.post("/settings/accounts/{account_id}/deactivate", dependencies=[Depends(csrf_protect)])
@takes_exclusive_credential_gate
def deactivate_account(
    request: Request,
    account_id: int,
    reason: str = Form(...),
    target_username: str = Form(...),
    admin: AdminAccount = Depends(require_system_admin),
):
    reason = reason.strip()
    if not reason:
        return RedirectResponse("/settings/accounts?error=missing", status_code=303)
    with SessionLocal.begin() as db:
        take_exclusive_credential_gate(db, expected_epoch=getattr(request.state, "restore_epoch", None))
        actor = _revalidate_actor(db, admin)
        if actor is None:
            return RedirectResponse("/settings/accounts?error=actor", status_code=303)
        target = db.get(AdminAccount, account_id)
        if target is None:
            return RedirectResponse("/settings/accounts?error=exists", status_code=303)
        if target.username != target_username:
            # The accounts page was rendered against a different database
            # state (a restore finalized meanwhile): this numeric id now
            # names another person, so refuse instead of mutating it.
            return RedirectResponse("/settings/accounts?error=stale", status_code=303)
        if target.id == actor.id:
            return RedirectResponse("/settings/accounts?error=self", status_code=303)
        if target.role == ROLE_SYSTEM_ADMIN and target.active:
            active_admins = db.scalar(
                select(func.count(AdminAccount.id)).where(
                    AdminAccount.role == ROLE_SYSTEM_ADMIN,
                    AdminAccount.active.is_(True),
                )
            ) or 0
            if active_admins <= 1:
                return RedirectResponse("/settings/accounts?error=last_admin", status_code=303)
        target.active = False
        target.session_version += 1
        db.execute(delete(AdminSession).where(AdminSession.admin_account_id == target.id))
        db.add(AuditLog(
            actor=admin.username,
            action="account_deactivated",
            entity_type="admin_account",
            entity_id=str(target.id),
            old_value=f"{target.display_name or target.username} - active",
            new_value="inactive",
            reason=reason,
        ))
    return RedirectResponse("/settings/accounts?saved=deactivated", status_code=303)


@app.post("/settings/accounts/{account_id}/activate", dependencies=[Depends(csrf_protect)])
@takes_exclusive_credential_gate
def activate_account(
    request: Request,
    account_id: int,
    reason: str = Form(...),
    target_username: str = Form(...),
    admin: AdminAccount = Depends(require_system_admin),
):
    reason = reason.strip()
    if not reason:
        return RedirectResponse("/settings/accounts?error=missing", status_code=303)
    with SessionLocal.begin() as db:
        take_exclusive_credential_gate(db, expected_epoch=getattr(request.state, "restore_epoch", None))
        actor = _revalidate_actor(db, admin)
        if actor is None:
            return RedirectResponse("/settings/accounts?error=actor", status_code=303)
        target = db.get(AdminAccount, account_id)
        if target is None:
            return RedirectResponse("/settings/accounts?error=exists", status_code=303)
        if target.username != target_username:
            return RedirectResponse("/settings/accounts?error=stale", status_code=303)
        if target.pending_credential_reset:
            # This account returned from an old archive: its archive-time
            # password hash is still on the row, so plain re-activation would
            # let a stolen old password sign in. It only comes back through
            # the audited reset flow below, which issues a fresh password and
            # destroys the old hash (owner-approved 2026-11-23).
            return RedirectResponse("/settings/accounts?error=reset_required", status_code=303)
        target.active = True
        db.add(AuditLog(
            actor=admin.username,
            action="account_activated",
            entity_type="admin_account",
            entity_id=str(target.id),
            old_value=f"{target.display_name or target.username} - inactive",
            new_value="active",
            reason=reason,
        ))
    return RedirectResponse("/settings/accounts?saved=activated", status_code=303)


_RESET_PASSWORD_ALPHABET = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKMNPQRSTUVWXYZ23456789"


def _generate_temporary_password() -> str:
    """Readable one-time password, three groups of five unambiguous characters."""
    return "-".join(
        "".join(secrets.choice(_RESET_PASSWORD_ALPHABET) for _ in range(5))
        for _ in range(3)
    )


def _summarize_user_agent(user_agent: str | None) -> str:
    """Readable browser/OS label parsed from a stored User-Agent header.

    Presentational only: the header is self-reported request text, so the
    label is an inference, never proof of device identity (the sessions card
    states that explicitly). Unrecognized agents fall back to the raw text.
    """
    ua = (user_agent or "").strip()
    if not ua:
        return "غير معروف"
    # Order matters: Edge/Opera/Chrome all carry a Safari token, and Edge/Opera
    # carry a Chrome token too, so the most specific products are matched first.
    if "Edg/" in ua or "EdgA/" in ua or "EdgiOS/" in ua:
        browser = "Edge"
    elif "OPR/" in ua or "Opera" in ua:
        browser = "Opera"
    elif "Chrome/" in ua or "CriOS/" in ua:
        browser = "Chrome"
    elif "Firefox/" in ua or "FxiOS/" in ua:
        browser = "Firefox"
    elif "Safari/" in ua:
        browser = "Safari"
    else:
        browser = ""
    if "Windows" in ua:
        os_name = "Windows"
    elif "Android" in ua:
        os_name = "Android"
    elif "iPhone" in ua or "iPad" in ua:
        os_name = "iOS"
    elif "Mac OS X" in ua or "Macintosh" in ua:
        os_name = "macOS"
    elif "Linux" in ua:
        os_name = "Linux"
    else:
        os_name = ""
    parts = [part for part in (browser, os_name) if part]
    return " / ".join(parts) if parts else ua[:160]


def _accounts_page_response(request: Request, reset_reveal: dict | None = None):
    with SessionLocal() as db:
        accounts = db.scalars(select(AdminAccount).order_by(AdminAccount.id)).all()
        rows = [
            {
                "id": account.id,
                "username": account.username,
                "display_name": account.display_name or account.username,
                "role": account.role,
                "role_label": ROLE_LABELS.get(account.role, account.role),
                "active": account.active,
                "pending_credential_reset": account.pending_credential_reset,
                "created_at": account.created_at,
            }
            for account in accounts
        ]
    with SessionLocal() as db:
        unused_codes = db.scalar(
            select(func.count())
            .select_from(RecoveryCode)
            .where(RecoveryCode.used_at.is_(None))
        ) or 0
        session_rows = db.scalars(
            select(AdminSession).order_by(AdminSession.created_at.desc())
        ).all()
        account_names = {row["id"]: row["display_name"] for row in rows}
        current_session_id = request.session.get("admin_session_id")
        sessions = [
            {
                "id": row.id,
                "account_name": account_names.get(row.admin_account_id, "؟"),
                "created_at": row.created_at,
                "last_seen_at": row.last_seen_at,
                "user_agent": _summarize_user_agent(row.user_agent),
                "user_agent_raw": row.user_agent or "",
                "ip_address": row.ip_address or "",
                "is_current": row.id == current_session_id,
            }
            for row in session_rows
        ]
        regen_flag = db.get(SystemSetting, _RECOVERY_REGEN_SETTING_KEY)
        regen_required = bool(regen_flag is not None and regen_flag.value)
        regen_reason = (
            "legacy" if regen_flag is not None and regen_flag.value == "legacy_codes" else "restore"
        )
    return templates.TemplateResponse(
        request=request,
        name="accounts.html",
        context={
            "accounts": rows,
            "csrf_token": get_csrf_token(request),
            "error": request.query_params.get("error"),
            "saved": request.query_params.get("saved"),
            "reset_reveal": reset_reveal,
            "unused_recovery_codes": unused_codes,
            "sessions": sessions,
            "regen_required": regen_required,
            "regen_reason": regen_reason,
        },
    )


@app.post("/settings/accounts/sessions/{session_id}/end", dependencies=[Depends(csrf_protect)])
@takes_exclusive_credential_gate
def end_admin_session(request: Request, session_id: str, admin: AdminAccount = Depends(require_system_admin)):
    """Terminate one open session; its cookie dies even if still validly signed."""
    with SessionLocal.begin() as db:
        take_exclusive_credential_gate(db, expected_epoch=getattr(request.state, "restore_epoch", None))
        row = db.get(AdminSession, session_id)
        if row is not None:
            owner = db.get(AdminAccount, row.admin_account_id)
            db.add(AuditLog(
                actor=admin.username,
                action="session_ended",
                entity_type="admin_account",
                entity_id=str(row.admin_account_id),
                old_value=None,
                new_value=(owner.display_name or owner.username) if owner else "؟",
                reason=None,
            ))
            db.delete(row)
    return RedirectResponse("/settings/accounts?saved=1", status_code=303)


@app.post("/settings/accounts/{account_id}/reset-password", dependencies=[Depends(csrf_protect)])
@takes_exclusive_credential_gate
def reset_account_password(
    request: Request,
    account_id: int,
    reason: str = Form(...),
    current_password: str = Form(...),
    target_username: str = Form(...),
    admin: AdminAccount = Depends(require_system_admin),
):
    """The system administrator issues a new one-time password for one account;
    it is shown once, never stored readable, and old sessions are closed."""
    reason = reason.strip()
    if not reason:
        return RedirectResponse("/settings/accounts?error=missing", status_code=303)
    # Reauthentication: whoever holds this session must prove they know the
    # administrator's own password before any account password is reset, so an
    # unlocked session alone cannot take over an account.
    reauth = _sensitive_reauth(admin, current_password)
    if reauth != "ok":
        return RedirectResponse(f"/settings/accounts?error={'auth_locked' if reauth == 'locked' else 'auth'}", status_code=303)
    temporary_password = _generate_temporary_password()
    with SessionLocal.begin() as db:
        take_exclusive_credential_gate(db, expected_epoch=getattr(request.state, "restore_epoch", None))
        actor = _revalidate_actor(db, admin)
        if actor is None:
            return RedirectResponse("/settings/accounts?error=actor", status_code=303)
        target = db.get(AdminAccount, account_id)
        if target is None:
            return RedirectResponse("/settings/accounts?error=exists", status_code=303)
        if target.username != target_username:
            return RedirectResponse("/settings/accounts?error=stale", status_code=303)
        target.password_hash = hash_password(temporary_password)
        target.session_version += 1
        db.execute(delete(AdminSession).where(AdminSession.admin_account_id == target.id))
        target.must_change_password = True
        reactivated = False
        if target.pending_credential_reset:
            # Restore-locked account: the owner-approved re-enable is this
            # reset. The old archive hash is already destroyed above, so the
            # account can safely return to service with the fresh one-time
            # password; its owner still sets a personal password at first
            # sign-in (must_change_password).
            target.pending_credential_reset = False
            if not target.active:
                target.active = True
                reactivated = True
        db.add(AuditLog(
            actor=admin.username,
            action="account_password_reset",
            entity_type="admin_account",
            entity_id=str(target.id),
            old_value=None,
            new_value=f"{target.display_name or target.username}",
            reason=reason,
        ))
        if reactivated:
            db.add(AuditLog(
                actor=admin.username,
                action="account_reenabled_with_reset",
                entity_type="admin_account",
                entity_id=str(target.id),
                old_value="inactive, pending credential reset",
                new_value=f"{target.display_name or target.username} - active with new password",
                reason=reason,
            ))
        reveal = {"name": target.display_name or target.username, "password": temporary_password, "reactivated": reactivated}
    # Rendered directly (never through a redirect) so the one-time password
    # does not appear in URLs, browser history or server logs. The secret is
    # also never cacheable: a later back/forward or reopen must not restore it.
    response = _accounts_page_response(request, reset_reveal=reveal)
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    response.headers["Pragma"] = "no-cache"
    return response


RECOVERY_CODE_COUNT = 10


_RECOVERY_PEPPER_SETTING_KEY = "recovery_lookup_pepper"
_RECOVERY_REGEN_SETTING_KEY = "post_restore_regen_required"


def _recovery_lookup(db, normalized_code: str) -> str:
    """Keyed HMAC of a normalized recovery code: an index that finds the one
    candidate row without running Argon2 against every stored hash. The key is
    a random pepper stored in the database (created on first generation), so
    changing SESSION_SECRET never invalidates existing codes, and a backup
    restore rolls the pepper back together with the codes it indexes."""
    setting = db.get(SystemSetting, _RECOVERY_PEPPER_SETTING_KEY)
    if setting is None or not setting.value:
        setting = SystemSetting(
            key=_RECOVERY_PEPPER_SETTING_KEY,
            value=secrets.token_hex(32),
            updated_by="system",
        )
        db.add(setting)
        db.flush()
    return hmac.new(
        setting.value.encode("utf-8"),
        normalized_code.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


@functools.lru_cache(maxsize=1)
def _dummy_recovery_hash() -> str:
    """One constant Argon2 hash verified on every failed recovery attempt so
    unknown users and wrong codes cost the same work (no existence oracle)."""
    return hash_password("recovery-timing-equalizer")


def _generate_recovery_codes() -> list[str]:
    """Ten readable one-use codes, four groups of four unambiguous characters."""
    return [
        "-".join(
            "".join(secrets.choice(_RESET_PASSWORD_ALPHABET) for _ in range(4))
            for _ in range(4)
        )
        for _ in range(RECOVERY_CODE_COUNT)
    ]


@app.post("/settings/accounts/recovery-codes", dependencies=[Depends(csrf_protect)])
@takes_exclusive_credential_gate
def generate_recovery_codes(
    request: Request,
    current_password: str = Form(...),
    admin: AdminAccount = Depends(require_system_admin),
):
    """Regenerate the system administrator's one-use recovery codes. Requires
    the administrator's own password; all previous codes die immediately."""
    reauth = _sensitive_reauth(admin, current_password)
    if reauth != "ok":
        return RedirectResponse(f"/settings/accounts?error={'auth_locked' if reauth == 'locked' else 'auth'}", status_code=303)
    codes = _generate_recovery_codes()
    with SessionLocal.begin() as db:
        take_exclusive_credential_gate(db, expected_epoch=getattr(request.state, "restore_epoch", None))
        db.query(RecoveryCode).filter(
            RecoveryCode.admin_account_id == admin.id
        ).delete(synchronize_session=False)
        for code in codes:
            db.add(RecoveryCode(admin_account_id=admin.id, code_hash=hash_password(code), code_lookup=_recovery_lookup(db, code)))
        regen_flag = db.get(SystemSetting, _RECOVERY_REGEN_SETTING_KEY)
        if regen_flag is not None:
            regen_flag.value = ""
            regen_flag.updated_by = admin.username
        db.add(AuditLog(
            actor=admin.username,
            action="recovery_codes_generated",
            entity_type="admin_account",
            entity_id=str(admin.id),
            old_value=None,
            new_value=f"{RECOVERY_CODE_COUNT} one-use codes",
            reason=None,
        ))
    # The codes exist in readable form only in this response; it must never
    # be cached, and the hashes alone are stored.
    response = templates.TemplateResponse(
        request=request,
        name="recovery_codes.html",
        context={"codes": codes, "csrf_token": get_csrf_token(request)},
    )
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    response.headers["Pragma"] = "no-cache"
    return response


_RECOVERY_GENERIC_ERROR = "بيانات الاستعادة غير صحيحة."
_RECOVERY_LOCKED_ERROR = "تم إيقاف الاستعادة مؤقتًا بعد كثرة المحاولات. حاول مرة أخرى بعد"


def _render_recover(request: Request, error: str | None, status_code: int = 200,
                    lockout_minutes: int | None = None):
    with SessionLocal() as db:
        remaining = recovery_lockout_remaining(db)
        backup_passphrase_required = _post_restore_passphrase_armed(db)
    if remaining is not None:
        error = _RECOVERY_LOCKED_ERROR
        lockout_minutes = max(1, math.ceil(remaining.total_seconds() / 60))
    return templates.TemplateResponse(
        request=request,
        name="recover.html",
        context={
            "error": error,
            "lockout_minutes": lockout_minutes,
            "backup_passphrase_required": backup_passphrase_required,
            "csrf_token": get_csrf_token(request),
        },
        status_code=status_code,
    )


@app.get("/login/recover", response_class=HTMLResponse)
def recover_page(request: Request):
    return _render_recover(request, None)


@app.post("/login/recover", dependencies=[Depends(csrf_protect)])
@takes_exclusive_credential_gate
def recover_account(
    request: Request,
    username: str = Form(...),
    recovery_code: str = Form(...),
    new_password: str = Form(...),
    confirm_password: str = Form(...),
    backup_passphrase: str = Form(""),
):
    """Offline forgotten-password recovery for the system administrator:
    username + one unused recovery code + a new password. Every failure —
    unknown user, wrong code, inactive account — returns the same generic
    error so the flow cannot enumerate accounts or codes."""
    with SessionLocal() as db:
        if recovery_lockout_remaining(db) is not None:
            return _render_recover(request, _RECOVERY_LOCKED_ERROR, status_code=429)

    if new_password != confirm_password or len(new_password) < _MIN_PASSWORD_LENGTH:
        return _render_recover(request, _RECOVERY_GENERIC_ERROR, status_code=400)

    with SessionLocal() as db:
        # Whole verify+reset runs under the write lock: a recovery code can
        # never be consumed against half-restored credential state.
        take_exclusive_credential_gate(db)
        passphrase_armed = _post_restore_passphrase_armed(db)
        if passphrase_armed:
            # Guesses share the sensitive-action throttle, as on the login gate.
            if reauth_lockout_remaining(db) is not None:
                return _render_recover(request, "أُوقفت هذه العملية مؤقتًا بعد كثرة المحاولات. حاول لاحقًا.", status_code=429)
            from app.recovery_login_proof import verify_login_phrase, clear_proof
            try:
                verify_login_phrase(db, backup_passphrase)
            except Exception:
                record_failed_reauth(db, actor="post_restore_recover")
                return _render_recover(request, "كلمة مرور النسخ الاحتياطية غير صحيحة.", status_code=401)
        account = db.scalar(
            select(AdminAccount).where(
                AdminAccount.username == username.strip(),
                AdminAccount.role == ROLE_SYSTEM_ADMIN,
                AdminAccount.active == True,  # noqa: E712
            )
        )
        # Codes are case-sensitive; only surrounding whitespace is ignored.
        normalized_code = recovery_code.strip()
        matched_id = None
        verified_once = False
        if account is not None:
            candidate = db.scalar(
                select(RecoveryCode).where(
                    RecoveryCode.admin_account_id == account.id,
                    RecoveryCode.used_at.is_(None),
                    RecoveryCode.code_lookup == _recovery_lookup(db, normalized_code),
                )
            )
            if candidate is not None:
                verified_once = True
                if verify_password(normalized_code, candidate.code_hash):
                    matched_id = candidate.id
        if matched_id is None and not verified_once:
            # Rows predating the lookup column still verify one by one. The
            # fallback deliberately scans EVERY unused legacy row regardless of
            # the submitted username (recovery codes only ever belong to the
            # system administrator), so a failed attempt costs the same number
            # of verifications whether or not the account exists — per-account
            # filtering would leak account existence through timing. Only a
            # match that also belongs to the submitted account can recover it.
            legacy = db.scalars(
                select(RecoveryCode).where(
                    RecoveryCode.used_at.is_(None),
                    RecoveryCode.code_lookup.is_(None),
                )
            ).all()
            for candidate in legacy:
                verified_once = True
                if verify_password(normalized_code, candidate.code_hash):
                    if account is not None and candidate.admin_account_id == account.id:
                        matched_id = candidate.id
        if matched_id is None and not verified_once:
            # Equalize failure work: with no legacy rows, unknown user, inactive
            # account and wrong code all pay exactly one Argon2 verification,
            # so response timing does not reveal whether the account exists.
            verify_password(normalized_code, _dummy_recovery_hash())

        if account is None or matched_id is None:
            record_failed_recovery(db, actor="recovery")
            return _render_recover(request, _RECOVERY_GENERIC_ERROR, status_code=401)

        # Consume the code atomically: only the first concurrent request wins.
        consumed = db.execute(
            update(RecoveryCode)
            .where(RecoveryCode.id == matched_id, RecoveryCode.used_at.is_(None))
            .values(used_at=datetime.now(timezone.utc))
        ).rowcount
        if consumed != 1:
            record_failed_recovery(db, actor="recovery")
            return _render_recover(request, _RECOVERY_GENERIC_ERROR, status_code=401)

        account.password_hash = hash_password(new_password)
        account.session_version += 1
        account.must_change_password = False
        db.execute(delete(AdminSession).where(AdminSession.admin_account_id == account.id))
        if passphrase_armed:
            clear_proof(db, actor=account.username)
            clear_reauth_attempts(db, actor="post_restore_recover")
            db.merge(SystemSetting(key="post_restore_passphrase_required", value="", updated_by=account.username))
            db.add(AuditLog(
                actor=account.username,
                action="post_restore_passphrase_verified",
                entity_type="admin_account",
                entity_id=account.username,
                reason="Backup passphrase presented during post-restore account recovery.",
            ))
        db.add(AuditLog(
            actor=account.username,
            action="admin_password_recovered",
            entity_type="admin_account",
            entity_id=str(account.id),
            old_value=None,
            new_value="recovered with one-use code",
            reason=None,
        ))
        clear_recovery_attempts(db, actor="recovery")
        db.commit()
    return RedirectResponse("/login?recovered=1", status_code=303)


AUDIT_PAGE_SIZE = 50


@app.get("/settings/audit", response_class=HTMLResponse)
def audit_log_page(
    request: Request,
    q: str = "",
    entity_type: str = "",
    from_date: str = "",
    to_date: str = "",
    page: int = 1,
    admin: AdminAccount = Depends(require_staff_write),
):
    from app.audit_display import ACTION_LABELS, ENTITY_LABELS

    page = max(1, page)
    with SessionLocal() as db:
        query = select(AuditLog)
        if q.strip():
            pattern = f"%{_escape_like(q.strip())}%"
            query = query.where(
                (AuditLog.action.ilike(pattern, escape="\\"))
                | (AuditLog.entity_id.ilike(pattern, escape="\\"))
                | (AuditLog.reason.ilike(pattern, escape="\\"))
            )
        if entity_type.strip():
            query = query.where(AuditLog.entity_type == entity_type.strip())
        parsed_from = _parse_date(from_date)
        if parsed_from is not None:
            query = query.where(AuditLog.created_at >= datetime.combine(parsed_from, datetime.min.time(), tzinfo=CAIRO_TZ))
        parsed_to = _parse_date(to_date)
        if parsed_to is not None:
            query = query.where(AuditLog.created_at < datetime.combine(parsed_to + timedelta(days=1), datetime.min.time(), tzinfo=CAIRO_TZ))
        total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
        pages = max(1, math.ceil(total / AUDIT_PAGE_SIZE))
        page = min(page, pages)
        entries = db.scalars(
            query.order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
            .offset((page - 1) * AUDIT_PAGE_SIZE)
            .limit(AUDIT_PAGE_SIZE)
        ).all()
        entity_options = sorted(ENTITY_LABELS.items(), key=lambda item: item[1])
        return templates.TemplateResponse(
            request=request,
            name="audit.html",
            context={
                "entries": entries,
                "total": total,
                "page": page,
                "pages": pages,
                "filters": {"q": q, "entity_type": entity_type, "from_date": from_date, "to_date": to_date},
                "entity_options": entity_options,
                "action_labels": ACTION_LABELS,
                "entity_labels": ENTITY_LABELS,
                "csrf_token": get_csrf_token(request),
            },
        )


@app.get("/settings/backup", response_class=HTMLResponse)
def backup_settings_page(
    request: Request,
    admin: AdminAccount = Depends(require_system_admin),
):
    with SessionLocal() as db:
        root = get_backup_root(db)
        target = effective_backup_root(db)
        free_bytes = free_space_bytes(target)
        used_bytes, backup_count = backup_usage(db)
        failure_note = read_restore_failure_note(root) if request.query_params.get("error") == "restore" else None
        runs = db.scalars(
            select(BackupRun).order_by(BackupRun.created_at.desc(), BackupRun.id.desc()).limit(50)
        ).all()
        backup_days = days_since_success(db)
        return templates.TemplateResponse(
            request=request,
            name="backup.html",
            context={
                "backup_root": str(root) if root else "",
                "default_backup_root": str(default_backup_root()),
                "backup_root_fallback": root is None and default_backup_root_fell_back(),
                "database_outside_hotel_folder": database_outside_hotel_folder(db),
                "target_root": str(target),
                "free_space": free_bytes,
                "low_space": is_low_space(free_bytes),
                "backup_bytes": used_bytes,
                "backup_count": backup_count,
                "key_file_name": KEY_FILE_NAME,
                "key_file_present": (target / KEY_FILE_NAME).is_file(),
                "runs": runs,
                "backup_days": backup_days,
                "backup_stale": is_stale(backup_days),
                "encryption_enabled": backup_has_passphrase(db),
                "min_passphrase_length": MIN_PASSPHRASE_LENGTH,
                "restore_failure_note": failure_note,
                "csrf_token": get_csrf_token(request),
                "error": request.query_params.get("error"),
                "success": request.query_params.get("success"),
            },
        )


@app.post("/settings/backup/passphrase", dependencies=[Depends(csrf_protect)])
def update_backup_passphrase_route(
    new_passphrase: str = Form(...),
    confirm_passphrase: str = Form(...),
    current_passphrase: str = Form(""),
    admin: AdminAccount = Depends(require_system_admin),
):
    if new_passphrase != confirm_passphrase:
        return RedirectResponse("/settings/backup?error=passphrase_mismatch", status_code=303)
    try:
        with SessionLocal.begin() as db:
            set_backup_passphrase(
                db,
                new_passphrase,
                admin.username,
                current_passphrase=current_passphrase or None,
            )
            export_key_file(db)
    except WrongPassphraseError:
        return RedirectResponse("/settings/backup?error=passphrase_wrong", status_code=303)
    except ValueError as exc:
        if str(exc) == "passphrase_too_short":
            return RedirectResponse("/settings/backup?error=passphrase_short", status_code=303)
        return RedirectResponse("/settings/backup?error=passphrase_wrong", status_code=303)
    return RedirectResponse("/settings/backup?success=passphrase", status_code=303)


@app.post("/settings/backup/root", dependencies=[Depends(csrf_protect)])
def update_backup_root_route(
    backup_root: str = Form(...),
    admin: AdminAccount = Depends(require_system_admin),
):
    try:
        with SessionLocal.begin() as db:
            save_backup_root(db, backup_root, admin.username)
    except (ValueError, OSError):
        return RedirectResponse("/settings/backup?error=path", status_code=303)
    return RedirectResponse("/settings/backup?success=path", status_code=303)


@app.post("/settings/backup/create", dependencies=[Depends(csrf_protect)])
def create_backup_route(
    backup_type: str = Form("manual"),
    admin: AdminAccount = Depends(require_system_admin),
):
    if backup_type not in {"daily", "weekly", "quarterly", "manual"}:
        return RedirectResponse("/settings/backup?error=type", status_code=303)
    with SessionLocal.begin() as db:
        if not backup_has_passphrase(db):
            return RedirectResponse("/settings/backup?error=passphrase_required", status_code=303)
        run = create_backup(db, backup_type, admin.username)
        run_id = run.id
        status = run.status
    if status != "success":
        return RedirectResponse(f"/settings/backup?error=backup&run={run_id}", status_code=303)
    return RedirectResponse(f"/settings/backup?success=backup&run={run_id}", status_code=303)


@app.post("/settings/backup/export", dependencies=[Depends(csrf_protect)])
def export_backup_route(
    backup_id: int = Form(...),
    destination: str = Form(...),
    admin: AdminAccount = Depends(require_system_admin),
):
    """Copy one archive and its key file into one dated folder on the path the user points at."""
    from urllib.parse import quote

    from app.backup_crypto import EncryptionRecordError, encrypted_archive_accepts_key, is_encrypted_archive, load_data_key
    older_key = False
    try:
        with SessionLocal.begin() as db:
            folder = export_backup_folder(db, backup_id, destination)
            run_row = db.get(BackupRun, backup_id)
            archive_name = Path(run_row.archive_path).name if run_row is not None and run_row.archive_path else None
            copied = folder / archive_name if archive_name else None
            if copied is not None and is_encrypted_archive(copied):
                data_key = load_data_key(db)
                older_key = data_key is None or not encrypted_archive_accepts_key(data_key, copied)
    except EncryptionRecordError:
        # A damaged encryption record is not a generic failure: the export refuses until it is repaired, and saying so
        # by name is the difference between a dead end and a fix (reviewer3 LOW 1, 8 Dec 2026).
        return RedirectResponse("/settings/backup?error=encryption_record", status_code=303)
    except ValueError as exc:
        code = str(exc)
        if code in {"destination_not_absolute", "destination_missing", "destination_not_writable"}:
            return RedirectResponse("/settings/backup?error=export_path", status_code=303)
        if code == "key_file_missing":
            return RedirectResponse("/settings/backup?error=export_key", status_code=303)
        if code == "key_does_not_open_archive":
            return RedirectResponse("/settings/backup?error=export_key_archive", status_code=303)
        return RedirectResponse("/settings/backup?error=archive", status_code=303)
    except (OSError, RuntimeError):
        return RedirectResponse("/settings/backup?error=export", status_code=303)
    notice = "&older_key=1" if older_key else ""
    return RedirectResponse(f"/settings/backup?success=export&folder={quote(str(folder))}{notice}", status_code=303)


@app.post("/settings/backup/delete", dependencies=[Depends(csrf_protect)])
def delete_backup_route(
    backup_id: int = Form(...),
    confirmation: str = Form(""),
    admin: AdminAccount = Depends(require_system_admin),
):
    """Delete one archive, only on a confirmation naming the exact file, and never the newest verified one."""
    try:
        with SessionLocal.begin() as db:
            delete_backup_archive(db, backup_id, confirmation)
    except ValueError as exc:
        code = str(exc)
        if code == "newest_backup":
            return RedirectResponse("/settings/backup?error=delete_newest", status_code=303)
        if code == "newest_restore_copy":
            return RedirectResponse("/settings/backup?error=delete_newest_restore", status_code=303)
        if code == "confirmation_mismatch":
            return RedirectResponse("/settings/backup?error=delete_confirm", status_code=303)
        return RedirectResponse("/settings/backup?error=archive", status_code=303)
    except OSError:
        return RedirectResponse("/settings/backup?error=delete", status_code=303)
    return RedirectResponse("/settings/backup?success=deleted", status_code=303)


@app.get("/settings/backup/restore/preview", response_class=HTMLResponse)
def restore_preview_page(
    request: Request,
    backup_id: int = 0,
    admin: AdminAccount = Depends(require_system_admin),
):
    """The screen Mo approved (5 Dec 2026 00:43): what the restore would take back, then one explicit
    confirmation. Nothing is restored from this page; the POST below still runs every gate."""
    from app.leave_preview_segments import effective_device_role
    from app.restore_preview import restore_loss_preview
    with SessionLocal() as db:
        run = db.get(BackupRun, backup_id) if backup_id else None
        if run is None or run.status != "success" or not run.archive_path or not run.sha256:
            return RedirectResponse("/settings/backup?error=archive", status_code=303)
        preview = restore_loss_preview(db, copy_created_at=run.created_at)
        return templates.TemplateResponse(
            request=request,
            name="restore_preview.html",
            context={
                "run": run,
                "preview": preview,
                "secondary_device": effective_device_role(settings) == "secondary",
                "csrf_token": get_csrf_token(request),
            },
        )


@app.post("/settings/backup/restore", dependencies=[Depends(csrf_protect)])
@takes_exclusive_credential_gate
def restore_backup_route(
    backup_id: int = Form(...),
    lost_acknowledged: str = Form(""),
    reason: str = Form(...),
    passphrase: str = Form(""),
    current_password: str = Form(""),
    db: Session = Depends(get_db),
    admin: AdminAccount = Depends(require_system_admin),
):
    # A restore is the most destructive in-app action, and it runs while the
    # administrator is signed in — so an unlocked session alone must not be
    # enough to trigger it. Same reauth gate as the other sensitive actions.
    reauth = _sensitive_reauth(admin, current_password)
    if reauth == "locked":
        return RedirectResponse("/settings/backup?error=auth_locked", status_code=303)
    if reauth != "ok":
        return RedirectResponse("/settings/backup?error=auth", status_code=303)
    # The second confirmation is the checkbox on the preview screen, not a typed word (Mo, 5 Dec 2026 00:52, through
    # Instinct). A request that skips the preview screen therefore cannot restore anything.
    if lost_acknowledged != "1" or not reason.strip():
        return RedirectResponse("/settings/backup?error=confirm", status_code=303)
    # Every restore begins with a new pre-restore backup, and new backups are
    # always encrypted — so a restore also requires a configured passphrase.
    if not backup_has_passphrase(db):
        return RedirectResponse("/settings/backup?error=passphrase_required", status_code=303)
    run = db.get(BackupRun, backup_id)
    if run is None or run.status != "success" or not run.archive_path or not run.sha256:
        return RedirectResponse("/settings/backup?error=archive", status_code=303)
    archive_path = run.archive_path
    expected_sha256 = run.sha256
    db.close()
    try:
        restore_backup(
            archive_path,
            expected_sha256,
            actor=admin.username,
            reason=reason,
            passphrase=passphrase or None,
        )
    except WrongPassphraseOrArchiveError:
        return RedirectResponse("/settings/backup?error=passphrase_wrong_or_damaged", status_code=303)
    except (PassphraseRequiredError, WrongPassphraseError):
        return RedirectResponse("/settings/backup?error=passphrase_wrong", status_code=303)
    except (ValueError, FileNotFoundError) as error:
        # A damaged archive, a digest that no longer matches, a missing file and a foreign format each have their own
        # sentence and their own next step, so the screen can say which one happened.
        from app.restore_refusal import restore_refusal_code

        code = restore_refusal_code(error)
        if code:
            return RedirectResponse(f"/settings/backup?error={code}", status_code=303)
        return RedirectResponse("/settings/backup?error=restore", status_code=303)
    except Exception:
        return RedirectResponse("/settings/backup?error=restore", status_code=303)
    return RedirectResponse("/login?restored=1", status_code=303)


EMPLOYEES_PER_PAGE = 24
# Paginate the correction-request review list so the page never loads the full
# history while every request stays reachable.
DATA_CHANGE_REQUESTS_PER_PAGE = 20


@app.get("/employees", response_class=HTMLResponse)
def employees_page(
    request: Request,
    q: str = "",
    department_id: int = 0,
    branch_id: int = 0,
    status: str = "",
    page: int = 1,
    req_page: int = 1,
    admin: AdminAccount = Depends(require_employee_read),
):
    with SessionLocal() as db:
        departments = db.scalars(select(Department).where(Department.active.is_(True)).order_by(Department.name)).all()
        branches = db.scalars(select(Branch).where(Branch.active.is_(True)).order_by(Branch.name)).all()
        all_departments = db.scalars(select(Department).order_by(Department.name)).all()
        all_branches = db.scalars(select(Branch).order_by(Branch.name)).all()
        stmt = select(Employee)
        query = q.strip()
        if query:
            like = f"%{_escape_like(query)}%"
            stmt = stmt.where(or_(
                Employee.full_name.ilike(like, escape="\\"),
                Employee.code.ilike(like, escape="\\"),
                Employee.national_id.ilike(like, escape="\\"),
                Employee.phone.ilike(like, escape="\\"),
            ))
        if department_id:
            stmt = stmt.where(Employee.department_id == department_id)
        if branch_id:
            stmt = stmt.where(Employee.branch_id == branch_id)
        # "incomplete" is a filter choice of its own: the default list stays unfiltered and shows
        # everyone, but an incomplete record can be found on purpose instead of only by scanning the whole list.
        if status in ("active", "archived", "incomplete"):
            stmt = stmt.where(Employee.status == status)
        total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
        per_page = EMPLOYEES_PER_PAGE
        pages = max(1, math.ceil(total / per_page))
        page = min(max(1, page), pages)
        employees = db.scalars(
            stmt.order_by(Employee.code).offset((page - 1) * per_page).limit(per_page)
        ).all()

        # Change history renders only inside the visible cards, so load it just
        # for the employees on this page instead of the entire table.
        page_employee_ids = [e.id for e in employees] or [-1]

        # Employee-card summary tiles (approved UI batch): leave balance,
        # current-month recorded attendance, latest net pay, service years.
        # Payroll data is computed only for roles already allowed to see it.
        today = today_cairo()
        month_start = today.replace(day=1)
        card_tiles: dict[int, dict] = {}
        attendance_counts = db.execute(
            select(
                AttendanceDailyRecord.employee_id,
                func.count(),
                func.sum(case((AttendanceDailyRecord.worked_minutes > 0, 1), else_=0)),
            )
            .where(
                AttendanceDailyRecord.employee_id.in_(page_employee_ids),
                AttendanceDailyRecord.work_date >= month_start,
                AttendanceDailyRecord.work_date <= today,
                AttendanceDailyRecord.status == "approved",
            )
            .group_by(AttendanceDailyRecord.employee_id)
        ).all()
        attendance_map = {emp_id: (total or 0, present or 0) for emp_id, total, present in attendance_counts}
        leave_totals: dict[int, Decimal] = {}
        leave_types = db.scalars(select(LeaveType).order_by(LeaveType.id)).all()
        if leave_types:
            from app.leave_ledger_read import grouped_ledger_balances
            from app.leave_exact_amount import exact_sum, display_days
            grouped = grouped_ledger_balances(db, employee_ids=page_employee_ids)
            leave_totals = {emp_id: display_days(exact_sum(value for (owner, _kind), value in grouped.items() if owner == emp_id))
                            for emp_id in {owner for owner, _kind in grouped}}
        can_payroll = admin.role in (ROLE_SYSTEM_ADMIN, ROLE_FINANCE)
        latest_payroll: dict[int, tuple[PayrollItem, PayrollRun]] = {}
        draft_runs: dict[int, int] = {}
        if can_payroll:
            payroll_rows = db.execute(
                select(PayrollItem, PayrollRun)
                .join(PayrollRun, PayrollRun.id == PayrollItem.payroll_run_id)
                .where(PayrollItem.employee_id.in_(page_employee_ids))
                .order_by(PayrollItem.employee_id, PayrollRun.period_start.desc(), PayrollRun.id.desc())
            ).all()
            for item, run in payroll_rows:
                # Decision 6: the card shows the last approved salary only; a draft
                # run is named as a draft instead of passing for a final figure.
                if run.status in ("approved", "closed"):
                    latest_payroll.setdefault(item.employee_id, (item, run))
                elif item.employee_id not in draft_runs:
                    draft_runs[item.employee_id] = run.id
        for e in employees:
            total_days, present_days = attendance_map.get(e.id, (0, 0))
            service_years = None
            if e.hire_date:
                service_years = round((today - e.hire_date).days / 365.25, 1)
            latest = latest_payroll.get(e.id)
            card_tiles[e.id] = {
                "leave_balance": leave_totals.get(e.id, Decimal("0")),
                "att_present": present_days,
                "att_total": total_days,
                "net_pay": latest[0].net_pay if latest else None,
                "payslip_run_id": latest[1].id if latest else None,
                "payslip_item_id": latest[0].id if latest else None,
                "service_years": service_years,
                "draft_run_id": draft_runs.get(e.id),
            }
        employee_changes = db.scalars(
            select(EmployeeChange)
            .where(EmployeeChange.employee_id.in_(page_employee_ids))
            .order_by(EmployeeChange.effective_date.desc(), EmployeeChange.id.desc())
        ).all()
        data_change_total = db.scalar(select(func.count()).select_from(EmployeeDataChangeRequest)) or 0
        req_pages = max(1, math.ceil(data_change_total / DATA_CHANGE_REQUESTS_PER_PAGE))
        req_page = min(max(1, req_page), req_pages)
        data_change_requests = db.scalars(
            select(EmployeeDataChangeRequest)
            .order_by(EmployeeDataChangeRequest.recorded_at.desc())
            .offset((req_page - 1) * DATA_CHANGE_REQUESTS_PER_PAGE)
            .limit(DATA_CHANGE_REQUESTS_PER_PAGE)
        ).all()

        def page_url(target: int) -> str:
            params = {"q": query, "department_id": department_id, "branch_id": branch_id, "status": status, "page": target}
            if req_page > 1:
                params["req_page"] = req_page
            return "/employees?" + urlencode({k: v for k, v in params.items() if v not in ("", 0)})

        def req_page_url(target: int) -> str:
            params = {"q": query, "department_id": department_id, "branch_id": branch_id, "status": status, "req_page": target}
            if page > 1:
                params["page"] = page
            return "/employees?" + urlencode({k: v for k, v in params.items() if v not in ("", 0)})

        return templates.TemplateResponse(
            request=request, name="employees.html",
            context={"upload_limit": upload_limit_parts(EMPLOYEE_PHOTO_MAX_BYTES), "departments": departments, "branches": branches, "all_departments": all_departments, "all_branches": all_branches, "employee_changes": employee_changes, "card_tiles": card_tiles, "can_payroll": can_payroll, "data_change_requests": data_change_requests, "employees": employees, "csrf_token": get_csrf_token(request), "submission_key": uuid4().hex, "q": query, "filter_department_id": department_id, "filter_branch_id": branch_id, "filter_status": status, "filters_active": bool(query or department_id or branch_id or status), "page": page, "pages": pages, "total": total, "page_url": page_url, "req_page": req_page, "req_pages": req_pages, "req_page_url": req_page_url, "today": today_cairo().isoformat()},
        )


_DUPLICATE_FIELD_AR = {"national_id": "الرقم القومي", "fingerprint_id": "رقم البصمة", "passport_number": "رقم الباسبور"}


@app.post("/employees", dependencies=[Depends(csrf_protect)])
def create_employee(
    request: Request,
    full_name: str = Form(...),
    full_name_latin: str = Form(""),
    national_id: str = Form(""),
    nationality: str = Form("egyptian"),
    passport_number: str = Form(""),
    phone: str = Form(""),
    address: str = Form(""),
    department_id: int = Form(...),
    branch_id: int | None = Form(None),
    position: str = Form(...),
    position_en: str = Form(""),
    position_zh: str = Form(""),
    hire_date: date = Form(...),
    probation_start_date: date | None = Form(None),
    probation_end_date: date | None = Form(None),
    previous_service_years: str = Form(""),
    previous_service_as_of: str = Form(""),
    basic_salary: Decimal = Form(...),
    daily_hours: Decimal = Form(...),
    fingerprint_id: str = Form(""),
    photo: UploadFile | None = File(None),
    submission_key: str = Form(""),
    admin: AdminAccount = Depends(require_staff_write),
):
    if basic_salary_out_of_range(basic_salary) or daily_hours.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP) <= 0 or daily_hours > 24:
        return HTMLResponse("بيانات الراتب أو ساعات العمل غير صحيحة.", status_code=400)
    if probation_start_date and probation_end_date and probation_end_date < probation_start_date:
        raise HTTPException(status_code=400, detail="نهاية فترة الاختبار لا يمكن أن تسبق بدايتها.")
    try:
        check_hire_date(hire_date)
    except HireDateInFuture as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    previous_years, previous_as_of = _previous_service(previous_service_years, previous_service_as_of)
    full_name = full_name.strip()
    position = position.strip()
    if not arabic_name_ok(full_name):
        raise HTTPException(status_code=400, detail=NAME_ARABIC_ONLY)
    if full_name_latin.strip() and not latin_name_ok(full_name_latin):
        raise HTTPException(status_code=400, detail=NAME_LATIN_FAILED)
    # No save-time fill (Mo, 2 Dec 21:56): the form suggests the Latin spelling and the user approves or edits it.
    if not english_text_ok(position):
        raise HTTPException(status_code=400, detail=NAME_ENGLISH_ONLY)
    # What HR typed is what is stored (item L): the English and the Chinese job title used to be
    # thrown away here, so the ZH report and the ZH receipt printed the Arabic title with no message.
    position_en = (position_en or "").strip() or position
    position_zh = (position_zh or "").strip() or None
    national_id = national_id.strip() or None
    fingerprint_id = canonical_id(fingerprint_id) or None
    nationality = nationality.strip() or "egyptian"
    if nationality not in ("egyptian", "foreign"):
        raise HTTPException(status_code=400, detail="الجنسية يجب أن تكون مصري أو أجنبي.")
    passport_number = passport_number.strip() or None
    if nationality == "foreign" and not passport_number:
        raise HTTPException(status_code=400, detail="رقم الباسبور مطلوب للموظف الأجنبي.")
    if nationality == "egyptian":
        passport_number = None
        if national_id and not is_valid_egyptian_national_id(national_id):
            raise HTTPException(status_code=400, detail=NATIONAL_ID_ERROR)
    if not full_name or not position:
        raise HTTPException(status_code=400, detail="اسم الموظف والمسمى الوظيفي مطلوبان.")
    # The same length checks the edit form runs (reviewer 3, 8 Dec 2026): the create path stored a value
    # longer than its column and failed at the database instead of at the form.
    for _name, _value in (("full_name", full_name), ("position", position), ("national_id", national_id),
                          ("phone", phone.strip()), ("address", address.strip())):
        _check_value_length(_name, _value or "")
    submission_key = submission_key.strip()
    if submission_key and not 32 <= len(submission_key) <= 80:
        raise HTTPException(status_code=400, detail="مفتاح إرسال غير صالح.")
    with SessionLocal.begin() as db:
        if submission_key:
            # One form, one employee: a double click or a re-sent form carries the
            # same key, and the second attempt finds the first already accepted.
            already = db.scalar(
                select(AuditLog.id).where(
                    AuditLog.action == "employee_submission_accepted",
                    AuditLog.entity_type == "employee_submission",
                    AuditLog.entity_id == submission_key,
                ).limit(1)
            )
            if already is not None:
                return RedirectResponse("/employees", status_code=303)
        department = db.get(Department, department_id)
        if department is None or not department.active:
            raise HTTPException(status_code=400, detail="القسم المحدد غير متاح.")
        branch = db.get(Branch, branch_id) if branch_id is not None else None
        if branch_id is not None and (branch is None or not branch.active or branch.department_id != department_id):
            raise HTTPException(status_code=400, detail="الفرع المحدد غير تابع للقسم المختار أو غير متاح.")
        for field_name, value in (("national_id", national_id), ("fingerprint_id", fingerprint_id), ("passport_number", passport_number)):
            if value is not None and db.scalar(
                select(Employee.id).where(getattr(Employee, field_name) == value).limit(1)
            ) is not None:
                raise HTTPException(status_code=409, detail=f"القيمة المدخلة في {_DUPLICATE_FIELD_AR[field_name]} مستخدمة لموظف آخر.")
        if fingerprint_clash(db, fingerprint_id) is not None:
            raise HTTPException(status_code=409, detail=f"القيمة المدخلة في {_DUPLICATE_FIELD_AR['fingerprint_id']} مستخدمة لموظف آخر.")
        employee = Employee(
            code=allocate_employee_code(db), full_name=full_name, full_name_latin=full_name_latin.strip(),
            national_id=national_id, nationality=nationality, passport_number=passport_number,
            phone=phone.strip() or None,
            address=address.strip() or None, department_id=department_id,
            branch_id=branch_id, position=position, position_en=position_en, position_zh=position_zh, hire_date=hire_date,
            probation_start_date=probation_start_date, probation_end_date=probation_end_date,
            previous_service_years=previous_years, previous_service_as_of=previous_as_of,
            basic_salary=basic_salary, daily_hours=daily_hours,
            fingerprint_id=fingerprint_id, photo_path=None, status="active",
        )
        db.add(employee)
        # The photo file is written only after the row exists: a create that failed on a duplicate or a bad value used
        # to leave the uploaded image behind with no employee pointing at it (reviewer 3, 8 Dec 2026).
        db.flush()
        if photo is not None:
            employee.photo_path = _store_employee_photo(photo)
        db.add(EmployeeServicePeriod(employee_id=employee.id, start_date=hire_date, start_reason="Initial employment"))
        db.add(AuditLog(
            actor=admin.username, action="employee_created",
            entity_type="employee", entity_id=str(employee.id),
            new_value=f"code={employee.code}; full_name={employee.full_name}; department_id={department_id}; branch_id={branch_id}",
            reason="Initial employee record created",
        ))
        if submission_key:
            db.add(AuditLog(
                actor=admin.username, action="employee_submission_accepted",
                entity_type="employee_submission", entity_id=submission_key,
                new_value=str(employee.id),
                reason="This form submission created the employee once.",
            ))
    return RedirectResponse("/employees", status_code=303)


@app.post("/employees/{employee_id}/edit", dependencies=[Depends(csrf_protect)])
def edit_employee(
    employee_id: int,
    full_name: str = Form(...),
    full_name_latin: str | None = Form(None),
    national_id: str = Form(""),
    nationality: str = Form("egyptian"),
    passport_number: str = Form(""),
    phone: str = Form(""),
    address: str = Form(""),
    department_id: int = Form(...),
    branch_id: int | None = Form(None),
    position: str = Form(...),
    position_en: str | None = Form(None),
    position_zh: str | None = Form(None),
    basic_salary: Decimal = Form(...),
    daily_hours: Decimal = Form(...),
    fingerprint_id: str = Form(""),
    probation_start_date: date | None = Form(None),
    probation_end_date: date | None = Form(None),
    previous_service_years: str = Form(""),
    previous_service_as_of: str = Form(""),
    effective_date: date = Form(...),
    reason: str = Form(...),
    admin: AdminAccount = Depends(require_staff_write),
):
    reason = reason.strip()
    full_name = full_name.strip()
    position = position.strip()
    if not reason or not full_name or not position:
        raise HTTPException(status_code=400, detail="الاسم والمسمى وسبب التعديل حقول مطلوبة.")
    if basic_salary_out_of_range(basic_salary) or daily_hours.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP) <= 0 or daily_hours > 24:
        raise HTTPException(status_code=400, detail="بيانات الراتب أو ساعات العمل غير صحيحة.")
    if probation_start_date and probation_end_date and probation_end_date < probation_start_date:
        raise HTTPException(status_code=400, detail="نهاية فترة الاختبار لا يمكن أن تسبق بدايتها.")
    if effective_date > today_cairo():
        raise HTTPException(
            status_code=400,
            detail="تاريخ سريان تعديل بيانات الموظف لا يمكن أن يكون في المستقبل.",
        )
    previous_years, previous_as_of = _previous_service(previous_service_years, previous_service_as_of)

    with SessionLocal.begin() as db:
        employee = db.get(Employee, employee_id)
        if employee is None:
            raise HTTPException(status_code=404, detail="الموظف غير موجود.")
        if effective_date < employee.hire_date:
            raise HTTPException(status_code=400, detail="تاريخ سريان التعديل لا يمكن أن يسبق تاريخ تعيين الموظف.")
        department = db.get(Department, department_id)
        if department is None or not department.active:
            raise HTTPException(status_code=400, detail="القسم المحدد غير متاح.")
        if branch_id is not None:
            branch = db.get(Branch, branch_id)
            if branch is None or not branch.active or branch.department_id != department_id:
                raise HTTPException(status_code=400, detail="الفرع المحدد غير تابع للقسم المختار أو غير متاح.")

        # An omitted field keeps the stored value; a posted blank clears it only where the rule allows.
        if full_name_latin is None:
            full_name_latin = employee.full_name_latin or ""
        if position_en is None:
            position_en = employee.position_en or ""
        if position_zh is None:
            position_zh = employee.position_zh or ""
        if full_name != employee.full_name and not arabic_name_ok(full_name):  # a legacy name is not re-validated until it is changed
            raise HTTPException(status_code=400, detail=NAME_ARABIC_ONLY)
        if full_name_latin.strip() and full_name_latin.strip() != (employee.full_name_latin or "") and not latin_name_ok(full_name_latin):
            raise HTTPException(status_code=400, detail=NAME_LATIN_FAILED)
        shown_position = (employee.position_en or employee.position or "").strip()
        if position != shown_position and not english_text_ok(position):
            raise HTTPException(status_code=400, detail=NAME_ENGLISH_ONLY)
        if position != shown_position:
            position_en, position_zh = position, ""  # a new title drops the old Chinese one, same as the correction path
        else:
            position, position_en, position_zh = employee.position, (employee.position_en or ""), (employee.position_zh or "")
        nationality = nationality.strip() or "egyptian"
        if nationality not in ("egyptian", "foreign"):
            raise HTTPException(status_code=400, detail="الجنسية يجب أن تكون مصري أو أجنبي.")
        passport_number = passport_number.strip() or None
        if nationality == "foreign" and not passport_number:
            raise HTTPException(status_code=400, detail="رقم الباسبور مطلوب للموظف الأجنبي.")
        if nationality == "egyptian":
            passport_number = None
        normalized_national_id = national_id.strip() or None
        # Validate only when the Egyptian ID is actually changing; stored
        # legacy values are never revalidated.
        if (
            nationality == "egyptian"
            and normalized_national_id is not None
            and normalized_national_id != employee.national_id
            and not is_valid_egyptian_national_id(normalized_national_id)
        ):
            raise HTTPException(status_code=400, detail=NATIONAL_ID_ERROR)
        for _name, _value in (("full_name", full_name), ("position", position), ("national_id", normalized_national_id),
                              ("phone", phone.strip()), ("address", address.strip())):
            _check_value_length(_name, _value or "")
        normalized = {
            "full_name": full_name,
            "full_name_latin": full_name_latin.strip() or None,
            "national_id": normalized_national_id,
            "nationality": nationality,
            "passport_number": passport_number,
            "phone": phone.strip() or None,
            "address": address.strip() or None,
            "department_id": department_id,
            "branch_id": branch_id,
            "position": position,
            "position_en": position_en.strip() or None,
            "position_zh": position_zh.strip() or None,
            "basic_salary": basic_salary,
            "daily_hours": daily_hours,
            "fingerprint_id": canonical_id(fingerprint_id) or None,
            "probation_start_date": probation_start_date,
            "probation_end_date": probation_end_date,
            "previous_service_years": previous_years,
            "previous_service_as_of": previous_as_of,
        }
        for field_name in ("national_id", "fingerprint_id", "passport_number"):
            value = normalized[field_name]
            if value is None:
                continue
            duplicate = db.scalar(
                select(Employee.id).where(
                    getattr(Employee, field_name) == value,
                    Employee.id != employee.id,
                ).limit(1)
            )
            if duplicate is not None:
                raise HTTPException(status_code=409, detail=f"القيمة المدخلة في {_DUPLICATE_FIELD_AR[field_name]} مستخدمة لموظف آخر.")
        if normalized["fingerprint_id"] != employee.fingerprint_id and fingerprint_clash(db, normalized["fingerprint_id"], exclude_employee_id=employee.id) is not None:
            raise HTTPException(status_code=409, detail=f"القيمة المدخلة في {_DUPLICATE_FIELD_AR['fingerprint_id']} مستخدمة لموظف آخر.")

        changes = []
        for field_name, new_value in normalized.items():
            old_value = getattr(employee, field_name)
            if old_value != new_value:
                changes.append((field_name, old_value, new_value))
        if any(name == "basic_salary" for name, _, _ in changes) and salary_change_blocked(db, effective_date):
            raise HTTPException(status_code=400, detail=SALARY_CHANGE_CLOSED_MONTH_MESSAGE)
        for field_name, old_value, new_value in changes:
            setattr(employee, field_name, new_value)
            db.add(EmployeeChange(
                employee_id=employee.id,
                field_name=field_name,
                old_value=str(old_value) if old_value is not None else None,
                new_value=str(new_value) if new_value is not None else None,
                effective_date=effective_date,
                reason=reason,
            ))
        if any(name == "basic_salary" for name, _, _ in changes):
            from app.salary_notices import add_notice
            _old_salary = next(old for name, old, _ in changes if name == "basic_salary")
            add_notice(db, employee, _old_salary, basic_salary, effective_date, reason,
                       actor_role=admin.role, actor_label=admin.username, status="applied")
        if changes:
            db.add(AuditLog(
                actor=admin.username,
                action="employee_updated",
                entity_type="employee",
                entity_id=str(employee.id),
                # An identifier is recorded as changed, never by value: this log is immutable and finance reads it.
                old_value=audit_change_text(changes, "old"),
                new_value=audit_change_text(changes, "new"),
                reason=reason,
            ))
    return RedirectResponse("/employees", status_code=303)





def _flag(value: str) -> bool:
    """A checkbox posts nothing when it is clear and its own value when it is ticked."""
    return (value or "").strip().lower() in {"1", "on", "true", "yes"}


_PREVIOUS_SERVICE_YEARS_REQUIRED = "سنوات الخدمة السابقة لازم تكون عدد سنوات كاملة، صفر أو أكتر."
_PREVIOUS_SERVICE_DATE_REQUIRED = "لازم تسجّل تاريخ سنوات الخدمة السابقة مع عدد السنوات."
_PREVIOUS_SERVICE_DATE_INVALID = "تاريخ سنوات الخدمة السابقة غير صالح."
# New sentence, flagged to Instinct for Mo's approval: the archive now asks for the real last working day, and a future one
# would date the end of service before it happened.
LAST_WORK_DAY_FUTURE = "تاريخ آخر يوم عمل لا يمكن أن يكون في المستقبل."


def _previous_service(years_text: str, date_text: str) -> tuple[int | None, date | None]:
    """The optional previous-service record on the employee file.

    Blank means none recorded and stores nothing, which leaves every calculation as it was. Whole years only, never
    negative, and the date they were recorded travels with the years because a bare number cannot be checked later.
    """
    years_text = (years_text or "").strip()
    date_text = (date_text or "").strip()
    if not years_text and not date_text:
        return None, None
    try:
        years = int(years_text)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail=_PREVIOUS_SERVICE_YEARS_REQUIRED) from None
    if years < 0 or str(years) != years_text:
        raise HTTPException(status_code=400, detail=_PREVIOUS_SERVICE_YEARS_REQUIRED)
    if not date_text:
        raise HTTPException(status_code=400, detail=_PREVIOUS_SERVICE_DATE_REQUIRED)
    try:
        as_of = date.fromisoformat(date_text)
    except ValueError:
        raise HTTPException(status_code=400, detail=_PREVIOUS_SERVICE_DATE_INVALID) from None
    return years, as_of


_CORRECTION_MAX_LENGTH = {"phone": 30, "national_id": 20}


def _check_value_length(field_name: str, value: str) -> None:
    """One length rule for the correction path and the employee edit form (Mo 23:28): phone 30, national id 20, otherwise 500."""
    if len(value or "") > _CORRECTION_MAX_LENGTH.get(field_name, 500):
        raise HTTPException(status_code=400, detail="القيمة المدخلة أطول من الحد المسموح.")


def _check_correction_value(field_name: str, value: str) -> None:
    """Same entry rules as the employee form (Mo, 1 Dec): Arabic-only name, English-only title, and the column lengths."""
    if field_name == "full_name" and not arabic_name_ok(value):
        raise HTTPException(status_code=400, detail=NAME_ARABIC_ONLY)
    if field_name == "position" and not english_text_ok(value):
        raise HTTPException(status_code=400, detail=NAME_ENGLISH_ONLY)
    _check_value_length(field_name, value)


@app.post("/employees/{employee_id}/data-change-requests", dependencies=[Depends(csrf_protect)])
def create_employee_data_change_request(
    employee_id: int,
    field_name: str = Form(...),
    requested_value: str = Form(...),
    request_reason: str = Form(...),
    admin: AdminAccount = Depends(require_staff_write),
):
    requested_value = requested_value.strip()
    request_reason = request_reason.strip()
    if field_name not in EMPLOYEE_PHOTO_FIELDS:
        raise HTTPException(status_code=400, detail="نوع البيانات المطلوب تغييره غير مسموح.")
    if not requested_value or not request_reason:
        raise HTTPException(status_code=400, detail="القيمة المطلوبة وسبب الطلب مطلوبان.")
    _check_correction_value(field_name, requested_value)
    with SessionLocal.begin() as db:
        employee = db.get(Employee, employee_id)
        if employee is None:
            raise HTTPException(status_code=404, detail="الموظف غير موجود.")
        db.add(EmployeeDataChangeRequest(
            employee_id=employee_id, field_name=field_name,
            requested_value=requested_value, request_reason=request_reason,
            status="pending",
        ))
        db.add(AuditLog(
            actor=admin.username, action="employee_data_change_requested",
            entity_type="employee", entity_id=str(employee_id),
            # The requested value may be a national ID, a passport number or a fingerprint ID: the log records that
            # the field is requested to change, never the value itself.
            new_value=f"{field_name}={audit_value(field_name, requested_value)}", reason=request_reason,
        ))
    return RedirectResponse("/employees", status_code=303)


@app.post("/employee-data-change-requests/{request_id}/review", dependencies=[Depends(csrf_protect)])
def review_employee_data_change_request(
    request_id: int,
    decision: str = Form(...),
    decision_reason: str = Form(...),
    effective_date: date | None = Form(None),
    admin: AdminAccount = Depends(require_staff_write),
):
    decision_reason = decision_reason.strip()
    if decision not in {"apply", "reject"} or not decision_reason:
        raise HTTPException(status_code=400, detail="قرار المراجعة وسببه مطلوبان.")
    with SessionLocal.begin() as db:
        change_request = db.get(EmployeeDataChangeRequest, request_id)
        if change_request is None:
            raise HTTPException(status_code=404, detail="طلب التعديل غير موجود.")
        if change_request.status != "pending":
            raise HTTPException(status_code=409, detail="تمت مراجعة هذا الطلب من قبل.")
        employee = db.get(Employee, change_request.employee_id)
        if employee is None:
            raise HTTPException(status_code=404, detail="الموظف المرتبط بالطلب غير موجود.")
        old_value = None
        new_value = None
        if decision == "apply":
            if effective_date is None:
                raise HTTPException(status_code=400, detail="تاريخ سريان التعديل مطلوب عند الموافقة.")
            if effective_date < employee.hire_date:
                # Same rule as the edit form and the transfer: no effect before the hire date.
                raise HTTPException(status_code=400, detail="تاريخ سريان التعديل لا يمكن أن يسبق تاريخ تعيين الموظف.")
            if effective_date > today_cairo():
                # Same rule as the edit form and the transfer (reviewer 3, 8 Dec 2026): this review path
                # accepted a future effective date while the other two refused it.
                raise HTTPException(status_code=400, detail="تاريخ سريان تعديل بيانات الموظف لا يمكن أن يكون في المستقبل.")
            if change_request.field_name not in EMPLOYEE_PHOTO_FIELDS:
                raise HTTPException(status_code=400, detail="حقل التعديل غير مسموح.")
            old_value = getattr(employee, change_request.field_name)
            new_value = change_request.requested_value
            _check_correction_value(change_request.field_name, new_value)  # requests stored before the rules existed
            if change_request.field_name == "national_id":
                duplicate = db.scalar(select(Employee.id).where(
                    Employee.national_id == new_value, Employee.id != employee.id
                ).limit(1))
                if duplicate is not None:
                    raise HTTPException(status_code=409, detail="الرقم القومي مستخدم لموظف آخر.")
                if (
                    employee.nationality == "egyptian"
                    and new_value
                    and not is_valid_egyptian_national_id(new_value)
                ):
                    raise HTTPException(status_code=400, detail=NATIONAL_ID_ERROR)
            setattr(employee, change_request.field_name, new_value)
            derived = []   # (field, old, new) for each derived field this correction really changes
            if change_request.field_name == "position":
                derived = [("position_en", employee.position_en, new_value),  # the English title is the title; keep the stored copy in step
                           ("position_zh", employee.position_zh, None)]      # a new title drops the old Chinese one, as the create form leaves it empty
            elif change_request.field_name == "full_name":
                # A suggestion only fills an empty Latin name; a stored (hand-entered) one is never overwritten, and with
                # no suggestion it is kept, never wiped.
                suggested = "" if (employee.full_name_latin or "").strip() else fill_latin(new_value, "")[0]
                if suggested:
                    derived = [("full_name_latin", employee.full_name_latin, suggested)]
            derived = [item for item in derived if item[1] != item[2]]
            for field_name, derived_old, derived_new in derived:
                setattr(employee, field_name, derived_new)
            db.add(EmployeeChange(
                employee_id=employee.id, field_name=change_request.field_name,
                old_value=str(old_value) if old_value is not None else None,
                new_value=new_value, effective_date=effective_date,
                reason=f"Approved request #{request_id}: {decision_reason}",
            ))
            for field_name, derived_old, derived_new in derived:   # separate rows, like the edit form
                db.add(EmployeeChange(
                    employee_id=employee.id, field_name=field_name,
                    old_value=str(derived_old) if derived_old is not None else None,
                    new_value=str(derived_new) if derived_new is not None else None,
                    effective_date=effective_date,
                    reason=f"Approved request #{request_id}: {decision_reason}",
                ))
            if derived:
                db.add(AuditLog(
                    actor=admin.username, action="employee_updated", entity_type="employee", entity_id=str(employee.id),
                    old_value=audit_change_text(derived, "old"),
                    new_value=audit_change_text(derived, "new"),
                    reason=f"Approved request #{request_id}: {decision_reason}",
                ))
            change_request.status = "applied"
            change_request.effective_date = effective_date
        else:
            change_request.status = "rejected"
        change_request.decision_reason = decision_reason
        change_request.reviewed_at = datetime.now(timezone.utc)
        change_request.reviewed_by = admin.username
        db.add(AuditLog(
            actor=admin.username, action=f"employee_data_change_{change_request.status}",
            entity_type="employee_data_change_request", entity_id=str(request_id),
            old_value=audit_change_text([(change_request.field_name, old_value, new_value)], "old"),
            new_value=audit_change_text([(change_request.field_name, old_value, new_value)], "new"),
            reason=decision_reason,
        ))
    return RedirectResponse("/employees", status_code=303)


@app.post("/employees/{employee_id}/transfer", dependencies=[Depends(csrf_protect)])
def transfer_employee(
    employee_id: int,
    department_id: int = Form(...),
    branch_id: int | None = Form(None),
    effective_date: date = Form(...),
    reason: str = Form(...),
    admin: AdminAccount = Depends(require_staff_write),
):
    reason = reason.strip()
    if not reason:
        raise HTTPException(status_code=400, detail="سبب النقل مطلوب.")
    if effective_date > today_cairo():
        raise HTTPException(
            status_code=400,
            detail="تاريخ سريان نقل الموظف لا يمكن أن يكون في المستقبل.",
        )
    with SessionLocal.begin() as db:
        employee = db.get(Employee, employee_id)
        if employee is None:
            raise HTTPException(status_code=404, detail="الموظف غير موجود.")
        if employee.status != "active":
            raise HTTPException(status_code=409, detail="لا يمكن نقل موظف غير نشط.")
        department = db.get(Department, department_id)
        if department is None or not department.active:
            raise HTTPException(status_code=400, detail="القسم الجديد غير متاح.")
        branch = db.get(Branch, branch_id) if branch_id is not None else None
        if branch_id is not None and (branch is None or not branch.active or branch.department_id != department_id):
            raise HTTPException(status_code=400, detail="الفرع الجديد غير تابع للقسم المختار أو غير متاح.")
        old_department_id, old_branch_id = employee.department_id, employee.branch_id
        if old_department_id == department_id and old_branch_id == branch_id:
            raise HTTPException(status_code=409, detail="الموظف موجود بالفعل في القسم والفرع المحددين.")
        if effective_date < employee.hire_date:
            raise HTTPException(status_code=400, detail="تاريخ النقل لا يمكن أن يسبق تاريخ تعيين الموظف.")
        # A month whose payroll is approved or closed is history: a transfer dated inside it would re-price days that
        # were already paid (reviewer 3, 8 Dec 2026).
        closed_month = db.scalar(
            select(PayrollRun.period_start).where(
                PayrollRun.period_start <= effective_date,
                PayrollRun.period_end >= effective_date,
                PayrollRun.status.in_(("approved", "closed")),
            ).limit(1)
        )
        if closed_month is not None:
            raise HTTPException(
                status_code=409,
                detail="لا يمكن نقل الموظف بتاريخ سريان داخل شهر رواتب معتمد أو مغلق.",
            )
        changes = [
            ("department_id", old_department_id, department_id),
            ("branch_id", old_branch_id, branch_id),
        ]
        employee.department_id = department_id
        employee.branch_id = branch_id
        for field_name, old_value, new_value in changes:
            if old_value != new_value:
                db.add(EmployeeChange(
                    employee_id=employee.id, field_name=field_name,
                    old_value=str(old_value) if old_value is not None else None,
                    new_value=str(new_value) if new_value is not None else None,
                    effective_date=effective_date, reason=reason,
                ))
        db.add(AuditLog(
            actor=admin.username, action="employee_transferred",
            entity_type="employee", entity_id=str(employee.id),
            old_value=f"department_id={old_department_id}; branch_id={old_branch_id}",
            new_value=f"department_id={department_id}; branch_id={branch_id}",
            reason=reason,
        ))
        # The overtime rate divides by the department's divisor, taken from the department on the 1st. A month that
        # starts on or after the transfer date follows the new department; a month already running keeps the divisor
        # it was priced with, and a closed one never changes (Mo's rule, 5 Dec 2026).
        from app.overtime_divisor import nine_hour_department_ids
        from app.payroll_workflow import recompute_payroll_item
        divisor = 9 if department_id in set(nine_hour_department_ids(db)) else 8
        month_start = effective_date.replace(day=1)
        open_items = db.scalars(
            select(PayrollItem).join(PayrollRun, PayrollRun.id == PayrollItem.payroll_run_id).where(
                PayrollItem.employee_id == employee.id,
                PayrollRun.status.in_(("draft", "reopened")),
                PayrollRun.period_start >= month_start,
            )
        ).all()
        for item in open_items:
            if item.overtime_divisor_hours == divisor:
                continue
            item.overtime_divisor_hours = divisor
            recompute_payroll_item(item, db.get(PayrollRun, item.payroll_run_id))
    return RedirectResponse("/employees", status_code=303)


@app.post("/employees/{employee_id}/archive", dependencies=[Depends(csrf_protect)])
def archive_employee(
    employee_id: int,
    reason: str = Form(...),
    last_work_day: date | None = Form(None),
    admin: AdminAccount = Depends(require_staff_write),
):
    """Archive an employee on the day the service actually ended.

    The recorded rule is that service runs from the hire date to the last working day, and the clearance, the payroll
    days and the leave balance all read that end date. Archiving used to close the period on the day the clerk pressed
    the button, so a resignation recorded a week later moved the end of service, the final month's pay and the leave
    balance with it (reviewer 3, 8 Dec 2026). Blank keeps today, which is the common case.
    """
    reason = reason.strip()
    if not reason:
        raise HTTPException(status_code=400, detail="سبب الأرشفة مطلوب.")
    with SessionLocal.begin() as db:
        employee = db.get(Employee, employee_id)
        if employee is None:
            raise HTTPException(status_code=404, detail="الموظف غير موجود.")
        if employee.status != "active":
            raise HTTPException(status_code=409, detail="الموظف ليس على رأس العمل.")
        period = db.scalar(
            select(EmployeeServicePeriod).where(
                EmployeeServicePeriod.employee_id == employee.id,
                EmployeeServicePeriod.end_date.is_(None),
            )
        )
        if period is None:
            raise HTTPException(status_code=409, detail="لا توجد فترة خدمة مفتوحة لهذا الموظف.")
        today = today_cairo()
        end = last_work_day or today
        if end < period.start_date:
            raise HTTPException(status_code=400, detail="لا يمكن إنهاء فترة خدمة قبل تاريخ بدايتها.")
        if end > today:
            raise HTTPException(status_code=400, detail=LAST_WORK_DAY_FUTURE)
        # EMP-1 (the decision, 8 Dec 2026): an open advance installment on an employee who has no salary left to
        # deduct it from disappears silently, so archiving is refused while one exists. Debt does not block: the hotel
        # never writes off a departed employee's debt, it stays on the record. Leave settlement belongs to the
        # clearance screens (item 9), which are not built yet.
        open_installments = db.execute(
            select(AdvanceInstallment.installment_number, AdvanceInstallment.amount,
                   AdvanceInstallment.payroll_month, AdvanceRequest.id)
            .join(AdvanceRequest, AdvanceRequest.id == AdvanceInstallment.advance_request_id)
            .where(
                AdvanceRequest.employee_id == employee.id,
                AdvanceInstallment.status == "scheduled",
                AdvanceInstallment.applied_payroll_run_id.is_(None),
            )
            .order_by(AdvanceInstallment.payroll_month)
        ).all()
        if open_installments:
            details = "، ".join(
                f"سلفة {request_id}: قسط {amount} لشهر {month.strftime('%m/%Y')}"
                for _number, amount, month, request_id in open_installments
            )
            raise HTTPException(
                status_code=409,
                detail="لا يمكن أرشفة الموظف وعليه أقساط سلفة مفتوحة: " + details
                       + ". سدّدها أو حوّلها إلى دين على الموظف أولًا.",
            )
        period.end_date = end
        period.end_reason = reason
        employee.status = "archived"
        db.add(AuditLog(
            actor=admin.username, action="employee_archived",
            entity_type="employee", entity_id=str(employee.id),
            old_value="active",
            new_value=f"archived; last_work_day={end.isoformat()}; open_advance_installments=none; debt=reviewed",
            reason=reason,
        ))
    return RedirectResponse("/employees", status_code=303)


@app.post("/employees/{employee_id}/rehire", dependencies=[Depends(csrf_protect)])
def rehire_employee(
    employee_id: int,
    new_hire_date: date = Form(...),
    reason: str = Form(...),
    admin: AdminAccount = Depends(require_staff_write),
):
    reason = reason.strip()
    if not reason:
        raise HTTPException(status_code=400, detail="سبب إعادة التعيين مطلوب.")
    with SessionLocal.begin() as db:
        employee = db.get(Employee, employee_id)
        if employee is None:
            raise HTTPException(status_code=404, detail="الموظف غير موجود.")
        if employee.status != "archived":
            raise HTTPException(status_code=409, detail="لا يمكن إعادة توظيف موظف غير مؤرشف.")
        previous_period = db.scalar(
            select(EmployeeServicePeriod)
            .where(EmployeeServicePeriod.employee_id == employee.id)
            .order_by(EmployeeServicePeriod.id.desc())
            .limit(1)
        )
        if previous_period is None or previous_period.end_date is None:
            raise HTTPException(status_code=409, detail="سجل فترة الخدمة السابقة غير مكتمل؛ راجع بيانات الأرشفة أولاً.")
        # A rehire may start on the day the previous service ended: item 55 rejects a future
        # hire date, so a same-day archive and rehire would otherwise be impossible
        # (the decision, 5 Dec 2026 01:40, pending Mo's morning confirmation).
        if new_hire_date < previous_period.end_date:
            raise HTTPException(status_code=400, detail="تاريخ إعادة التعيين يجب أن يكون في يوم انتهاء فترة الخدمة السابقة أو بعده.")
        try:
            check_hire_date(new_hire_date)
        except HireDateInFuture as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        employee.status = "active"
        # The original hire date is kept in the change log before it is overwritten: a rehire starts a new service
        # period and the old one keeps its own dates, but the employee file no longer shows where service began
        # (reviewer 3, 8 Dec 2026).
        original_hire_date = employee.hire_date
        db.add(EmployeeChange(
            employee_id=employee.id, field_name="hire_date",
            old_value=original_hire_date.isoformat() if original_hire_date else None,
            new_value=new_hire_date.isoformat(), effective_date=new_hire_date,
            reason=f"Rehire: {reason}",
        ))
        employee.hire_date = new_hire_date
        db.add(EmployeeServicePeriod(
            employee_id=employee.id, start_date=new_hire_date, start_reason=reason,
        ))
        db.add(AuditLog(
            actor=admin.username, action="employee_rehired",
            entity_type="employee", entity_id=str(employee.id),
            old_value=f"archived; hire_date={original_hire_date.isoformat() if original_hire_date else ''}",
            new_value=f"active; hire_date={new_hire_date.isoformat()}", reason=reason,
        ))
    return RedirectResponse("/employees", status_code=303)


# Owner-selected overtime day-list preparation, no payroll mutation.
app.include_router(overtime_preparation_router(templates))

app.include_router(leave_workbench_router(templates))
app.include_router(manual_opening_router(templates))

app.include_router(department_workflow_router(templates))
app.include_router(policy_editor_router(templates))
app.include_router(policy_impact_router(templates))
app.include_router(balance_explanation_router(templates))
from app.deduction_detail import deduction_router
app.include_router(deduction_router(templates))
app.include_router(pay_basis_router(templates))

from app.shift_day_routes import shift_day_router
app.include_router(shift_day_router(templates))

from app.attendance_punch_review_routes import punch_review_router
app.include_router(punch_review_router(templates))

# Device sync stage 1: registered only when SYNC_ENABLED is true (default false).
from app.sync_status_routes import register_sync_routes
from app.salary_notice_routes import register_salary_notice_routes
register_salary_notice_routes(app, templates, settings)
def _salary_notice_badge(role):
    from app.salary_notices import unseen_count
    with SessionLocal() as _db:
        return unseen_count(_db, role)
templates.env.globals["salary_notice_badge"] = _salary_notice_badge
register_sync_routes(app, templates, enabled=settings.sync_enabled, role=settings.sync_device_role)
from app.direct_print_routes import register_direct_print_routes
register_direct_print_routes(app, templates, settings)
from app.sync_now_routes import register_sync_now_routes
register_sync_now_routes(app, templates, settings, SYNC_RUNNER)
# Stage 3: pairing endpoints and device credential (JSON only), same switch, main device only.
from app.sync_pull_routes import register_sync_pull_routes, serves_devices
from app.sync_pairing_routes import register_sync_pairing_routes
register_sync_pairing_routes(app, enabled=serves_devices(settings), main_device_id=settings.sync_device_id,
                             templates=templates)
# Stage 4a: pull endpoint (main to device), same switch, main device only.
register_sync_pull_routes(app, enabled=serves_devices(settings), main_device_id=settings.sync_device_id)
# Rebaseline info for a device refused after a restore (JSON only), same switch, main device only.
from app.sync_rebaseline_routes import register_sync_rebaseline_routes
register_sync_rebaseline_routes(app, enabled=serves_devices(settings))
# Stage 4b: push endpoint (device to main), same switch, main device only.
from app.sync_push_routes import register_sync_push_routes
register_sync_push_routes(app, enabled=serves_devices(settings), main_device_id=settings.sync_device_id)
from app.sync_refused_routes import register_sync_refused_routes
register_sync_refused_routes(app, templates, settings)
from app.sync_device_pair_routes import register_sync_device_pair_routes
register_sync_device_pair_routes(app, templates, settings)

from app.leave_month_review_routes import monthly_review_router
app.include_router(monthly_review_router(templates))
from app.leave_month_earning_routes import monthly_earning_router
app.include_router(monthly_earning_router(templates))

from app.forms_routes import forms_router
app.include_router(forms_router(templates))
from app.leave_cash_out_routes import cash_out_router
app.include_router(cash_out_router(templates))
from app.job_application_blank_routes import blank_form_router
app.include_router(blank_form_router())
from app.advance_form_routes import advance_form_router
app.include_router(advance_form_router())

from app.leave_reconciliation_editor_routes import reconciliation_editor_router
app.include_router(reconciliation_editor_router(templates))

from app.insurance_years_routes import insurance_years_router
app.include_router(insurance_years_router(templates))
from app.leave_tier_recalc_routes import leave_tier_recalc_router
app.include_router(leave_tier_recalc_router(templates))

from app.leave_payroll_day_routes import payroll_day_handoff_router
app.include_router(payroll_day_handoff_router(templates))

from app.overtime_day_routes import overtime_day_router
app.include_router(overtime_day_router(templates))

from app.lateness_permission_routes import lateness_permission_router
app.include_router(lateness_permission_router(templates))
from app.attendance_excel_only_routes import attendance_excel_only_router
app.include_router(attendance_excel_only_router(templates))

from app.absence_weight_routes import absence_weight_router
app.include_router(absence_weight_router(templates))

from app.leave_annual_settlement_routes import annual_settlement_router
app.include_router(annual_settlement_router(templates))

from app.leave_exact_adjustment_routes import adjustment_router
app.include_router(adjustment_router(templates))

from app.leave_carry_grant_routes import carry_grant_router
app.include_router(carry_grant_router(templates))
from app.leave_month_preview_routes import month_preview_router
app.include_router(month_preview_router(templates))
from app.leave_late_year_routes import late_year_router
app.include_router(late_year_router(templates))
from app.leave_termination_routes import termination_router
app.include_router(termination_router(templates))
from app.leave_legacy_import_routes import legacy_import_router
app.include_router(legacy_import_router(templates))

from app.leave_carry_consumption_routes import carry_consumption_router
app.include_router(carry_consumption_router(templates))

from app.leave_carry_expiry_routes import carry_expiry_router
app.include_router(carry_expiry_router(templates))

from app.leave_opening_rebind_routes import opening_rebind_router
app.include_router(opening_rebind_router(templates))

from app.leave_zero_decision_routes import zero_decision_router
app.include_router(zero_decision_router(templates))

from app.allowance_routes import allowance_router
app.include_router(allowance_router(templates))

from app.salary_certificate_routes import certificate_router
app.include_router(certificate_router(templates))
from app.experience_certificate_routes import certificate_router as experience_certificate_router
app.include_router(experience_certificate_router(templates))
from app.advance_policy_routes import advance_policy_router
app.include_router(advance_policy_router(templates))


from app.threeway_plugins import register_plugins
register_plugins(app, templates)


# Build-time gate declaration: a route that reaches the exclusive credential gate without declaring it must stop the
# application from starting, not answer 500 to the first clerk who uses it (10 Dec 2026). This runs after every
# router is included, so it sees the routes the app actually serves.
from app.restore_lock import assert_gate_routes_declared

assert_gate_routes_declared(app)
