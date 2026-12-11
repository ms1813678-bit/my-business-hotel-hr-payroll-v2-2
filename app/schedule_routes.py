# ruff: noqa: B008
"""Weekly schedule screens (U4): hand out an empty week, take the filled week back, show what came back wrong.

Decision this screen serves (Mo, 4 Dec 2026 18:10, wamid ...QTVDQ0IxQUUzNkM5Q0Q5MTQxNTg2OUVCMEU1RDNDMkMA): the shift
schedule is the second attendance source. Housekeeping and Reception get one week from Saturday to Friday, exported empty and
returned filled; Security is monthly (U5); management has no schedule. The system never creates shifts: it links, verifies and
reviews. This screen moves the file and shows what came back. It creates no shift, changes no attendance and no money.

Permission: the routes open under require_schedule_access (system_admin, finance, assistant_manager), a bundle of its own
so require_staff_write does not open the assistant elsewhere. Decision: Mo, 4 Dec 2026 18:10 and 18:20 (5 Dec):
the week goes out empty and comes back filled, and the assistant enters the returned schedule, so the screen is not HR alone.
Accounts, passwords and backup stay with the system administrator. The screen shows no salary and no leave balance. The body
applies app.write_guards.schedule_write_guard with the same three roles, so the screen follows the roles when it runs. The
read is gated with the writes because Mo's rule of 3 Dec 2026 22:58:13 is that whoever can open a screen can save on it.

Wording: TEXT below is keyed by the Arabic sentence, the shape app/threeway_plugins.py expects. The route resolves it for the
request language and the template prints the resolved text, so every page is pure in its language without editing app/i18n.py.
Sentences that already exist in the app catalog are not repeated in TEXT; _text() reads those from app/i18n. Issue and refusal
codes are worded by the shared catalog (app/attendance_reasons.py, U9), never invented here: an unknown code shows its token.

Seams to the units that are not merged at U4 time. If a sibling lands a different name or argument, change only these three
functions and nothing else:
  app.schedule_workbook.build_empty_week_workbook(db, *, department_id: int, week_start: date, export_id: int) -> bytes
      the empty week workbook, for the export number already stored on the week row
  app.schedule_return.parse_returned_week(db, payload: bytes) -> object
      whose .issues is a sequence of mappings (or objects) with the neutral keys row, date, employee_code, cell, code; the
      workbook itself names the department and the week, so the screen passes neither. Optional .week_start is shown on the
      issues page when the parse knows it.
  app.schedule_return.store_returned_week(db, parsed, actor: str) -> object
      the caller owns the session and the commit; the function must not start its own transaction. A refusal is a ValueError
      whose message is the refusal code (or whose .code is).
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Any, Mapping

from fastapi import APIRouter, Depends, File, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.attendance_reasons import attendance_reason
from app.upload_limits import upload_limit_parts
from app.csrf import csrf_protect, get_csrf_token
from app.db import get_db
from app.dependencies import require_schedule_access
from app.i18n import translate_text
from app.models import (AdminAccount, AuditLog, Department, ScheduleExportCounter, ScheduleExportIssue,
                        ScheduleWeek)
from app.open_month import today_cairo
from app.schedule_models import WEEKLY_DEPARTMENT_NAMES, is_week_start, weekly_department_key
from app.restore_lock import takes_exclusive_credential_gate

# The two departments with a weekly Saturday-to-Friday schedule (Mo, 4 Dec 2026). English in every language.
WEEKLY_DEPARTMENTS: tuple[str, ...] = ("Housekeeping", "Reception")

XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
# The bound the department-file return already uses. Row, column and cell limits belong to the parse, not to this screen.
MAX_RETURN_BYTES = 10000000
EXPORT_COUNTER_ID = 1
DASH = "—"
HR_ONLY_DETAIL = "هذا الجزء غير متاح لصلاحية حسابك."
CODE_TOKEN = re.compile(r"[a-z0-9_]{1,80}")

# slug -> the Arabic sentence this screen shows. Reused sentences are resolved from the app catalog by _text().
_LABELS: dict[str, str] = {
    "title": "جدول الورديات",
    "export_heading": "تنزيل نموذج أسبوع فارغ",
    "export_intro": "الأسبوع من السبت إلى الجمعة. نزّل الملف وأرسله إلى مدير القسم، ثم ارفع الملف الذي يعود منه.",
    "return_heading": "استلام أسبوع معبأ",
    "issues_title": "ملاحظات ملف الأسبوع",
    "issues_intro": "لم يُحفظ الأسبوع. صحّح الملف ثم ارفعه مرة أخرى.",
    "stored": "تم استلام الأسبوع وحفظه.",
    "week": "الأسبوع",
    "export": "تصدير",
    "upload": "رفع الملف",
    "not_exported": "لم يُصدَّر بعد",
    "exported": "مُصدَّر",
    "returned": "مستلم",
    "approved": "معتمد",
    "row": "الصف",
    "cell": "الخلية",
    # Reused, already approved app sentences:
    "department": "القسم",
    "status": "الحالة",
    "date": "التاريخ",
    "employee": "الموظف",
    "note": "ملاحظة",
    "month": "الشهر",
    "search": "بحث",
    "back": "رجوع",
    "home": "الرئيسية",
    "no_data": "لا توجد بيانات",
    "error": "تعذر إكمال العملية.",
}

TEXT: dict[str, dict[str, str]] = {
    "en": {
        "جدول الورديات": "Shift schedule",
        "تنزيل نموذج أسبوع فارغ": "Download an empty week form",
        "الأسبوع من السبت إلى الجمعة. نزّل الملف وأرسله إلى مدير القسم، ثم ارفع الملف الذي يعود منه.":
            "The week runs from Saturday to Friday. Download the file and send it to the department manager, then upload the file that comes back.",
        "استلام أسبوع معبأ": "Take back a filled week",
        "ملاحظات ملف الأسبوع": "Notes on the week file",
        "لم يُحفظ الأسبوع. صحّح الملف ثم ارفعه مرة أخرى.":
            "The week was not stored. Fix the file and upload it again.",
        "تم استلام الأسبوع وحفظه.": "The week was received and stored.",
        "الأسبوع": "Week",
        "تصدير": "Export",
        "رفع الملف": "Upload the file",
        "لم يُصدَّر بعد": "Not exported yet",
        "مُصدَّر": "Exported",
        "مستلم": "Received",
        "الصف": "Row",
        "الخلية": "Cell",
        # The screen's generic error label (it was missing from both tables and stayed Arabic).
        "تعذر إكمال العملية.": "The operation could not be completed.",
    },
    "zh": {
        "جدول الورديات": "排班表",
        "تنزيل نموذج أسبوع فارغ": "下载空白周表格",
        "الأسبوع من السبت إلى الجمعة. نزّل الملف وأرسله إلى مدير القسم، ثم ارفع الملف الذي يعود منه.":
            "一周从周六到周五。下载文件并发送给部门经理，然后上传返回的文件。",
        "استلام أسبوع معبأ": "接收已填写的周",
        "ملاحظات ملف الأسبوع": "周文件备注",
        "لم يُحفظ الأسبوع. صحّح الملف ثم ارفعه مرة أخرى.":
            "未保存该周。请修正文件后重新上传。",
        "تم استلام الأسبوع وحفظه.": "已接收并保存该周。",
        "الأسبوع": "周",
        "تصدير": "导出",
        "رفع الملف": "上传文件",
        "لم يُصدَّر بعد": "尚未导出",
        "مُصدَّر": "已导出",
        "مستلم": "已接收",
        "الصف": "行",
        "الخلية": "单元格",
        "تعذر إكمال العملية.": "无法完成该操作。",
    },
}

# ScheduleWeek.status -> the label slug that shows it. An unknown status shows its own neutral token.
_STATUS_SLUGS: dict[str, str] = {"draft": "exported", "returned": "returned", "approved": "approved"}


def _text(language: str) -> dict[str, str]:
    """Resolve every label this screen prints, in the page's own language."""
    table = TEXT["en"] if language == "en" else TEXT["zh"] if language == "zh" else {}
    return {slug: arabic if language == "ar" else (table.get(arabic) or translate_text(arabic, language))
            for slug, arabic in _LABELS.items()}


def _language(request: Request) -> str:
    return getattr(request.state, "language", "ar")


def _require_hr(request: Request, db: Session, admin: AdminAccount) -> None:
    """HR, finance and the assistant (require_schedule_access roles), checked before any read or write here.

    schedule_write_guard takes the exclusive credential advisory lock. The restore read gate holds a shared lock on the same
    key for the whole request, so every route that calls this guard must be listed in GATE_EXEMPT_EXACT in
    app/restore_lock.py (and in the pin in tests/test_restore_read_gate.py), or the request waits on itself.
    """
    from app.write_guards import schedule_write_guard
    schedule_write_guard(db, actor_id=admin.id, session_id=request.session.get("admin_session_id"),
                   session_version=request.session.get("admin_session_version"),
                   expected_epoch=request.state.restore_epoch)


def _strict_month(value: str | None) -> date:
    """The first day of a month written YYYY-MM. Anything else (empty, 2026-13, ../x) is refused, never replaced by today."""
    match = re.fullmatch(r"([0-9]{4})-(0[1-9]|1[0-2])", (value or "").strip())
    if not match:
        raise ValueError("The month must be written YYYY-MM.")
    return date(int(match.group(1)), int(match.group(2)), 1)


def _month_start(value: str | None) -> date:
    match = re.fullmatch(r"([0-9]{4})-(0[1-9]|1[0-2])", (value or "").strip())
    if match:
        return date(int(match.group(1)), int(match.group(2)), 1)
    today = today_cairo()
    return date(today.year, today.month, 1)


def _month_week_starts(month_start: date) -> list[date]:
    """Every Saturday whose Saturday-to-Friday week touches this month, oldest first."""
    first = month_start - timedelta(days=(month_start.weekday() - 5) % 7)
    next_month = date(month_start.year + (month_start.month == 12), month_start.month % 12 + 1, 1)
    last = next_month - timedelta(days=1)
    starts: list[date] = []
    current = first
    while current <= last:
        starts.append(current)
        current += timedelta(days=7)
    return starts


def _weekly_departments(db: Session) -> list[Department]:
    """The weekly departments, matched the same way the workbook matches them (SCH-5, 9 Dec 2026)."""
    found: list[tuple[int, str, Department]] = []
    for department in db.scalars(select(Department)).all():
        key = weekly_department_key(department)
        if key is not None:
            found.append((WEEKLY_DEPARTMENT_NAMES.index(key), (department.name_en or department.name or ""), department))
    # Every row the workbook would accept is listed, so the screen never hides a department the export path allows.
    return [department for _, _, department in sorted(found, key=lambda row: (row[0], row[1]))]


def _weekly_department(db: Session, value: Any) -> Department:
    try:
        department_id = int(str(value).strip())
    except (TypeError, ValueError):
        raise ValueError("A weekly department is required.")
    if department_id < 1:
        raise ValueError("A weekly department is required.")
    department = db.get(Department, department_id)
    if department is None or weekly_department_key(department) is None:
        raise ValueError("A weekly department is required.")
    return department


def _week_start(value: Any) -> date:
    day = date.fromisoformat(str(value).strip())
    if not is_week_start(day):
        raise ValueError("week_start must be a Saturday")
    return day


def _registered_weeks(db: Session, departments: list[Department], week_starts: list[date]) -> dict[tuple[int, date], str]:
    """(department_id, week_start) -> stored status, from the schedule week register (U1)."""
    if not departments or not week_starts:
        return {}
    rows = db.execute(
        select(ScheduleWeek.department_id, ScheduleWeek.week_start, ScheduleWeek.status)
        .where(ScheduleWeek.department_id.in_([department.id for department in departments]),
               ScheduleWeek.week_start >= week_starts[0], ScheduleWeek.week_start <= week_starts[-1])
    ).all()
    return {(row.department_id, row.week_start): row.status for row in rows}


# The month as the owner reads it, never the machine's "2026-12". Chinese puts the year first.
_MONTH_NAMES: dict[str, tuple[str, ...]] = {
    "ar": ("يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو",
           "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"),
    "en": ("January", "February", "March", "April", "May", "June",
           "July", "August", "September", "October", "November", "December"),
    "zh": ("1月", "2月", "3月", "4月", "5月", "6月", "7月", "8月", "9月", "10月", "11月", "12月"),
}


def _month_label(month_start: date, language: str) -> str:
    """The month and year in the page's own language and word order."""
    names = _MONTH_NAMES.get(language, _MONTH_NAMES["ar"])
    name = names[month_start.month - 1]
    return f"{month_start.year}年{name}" if language == "zh" else f"{name} {month_start.year}"


def _status_text(status: str | None, text: Mapping[str, str]) -> str:
    if status is None:
        return text["not_exported"]
    slug = _STATUS_SLUGS.get(status)
    return text[slug] if slug else status


def _field(item: Any, name: str) -> Any:
    if isinstance(item, Mapping):
        return item.get(name)
    return getattr(item, name, None)


def _shown_date(value: Any) -> str:
    if value is None or value == "":
        return DASH
    if isinstance(value, (datetime, date)):
        return value.strftime("%d/%m/%Y")
    try:
        return date.fromisoformat(str(value).strip()).strftime("%d/%m/%Y")
    except ValueError:
        return str(value)


def _shown(value: Any) -> str:
    return DASH if value is None or value == "" else str(value)


# The sentence a page shows when a code has no catalog entry yet (SCH-3, 9 Dec 2026). A raw English code inside an
# Arabic or Chinese page is not something a person can act on, so the page says what to do instead of naming the code.
UNKNOWN_ISSUE = {
    "ar": "مشكلة في الملف. نزّل الأسبوع من الشاشة من جديد وارفعه.",
    "en": "A problem in the file. Download the week from the screen again and upload it.",
    "zh": "文件有问题。请从页面重新下载该周后重新上传。",
}


def _code_text(value: Any, language: str) -> str:
    """A machine code in the page's language: the catalog's sentence, never the raw code."""
    if value is None or value == "":
        return DASH
    code = str(value).strip()
    if not CODE_TOKEN.fullmatch(code):
        return DASH
    # This page answers for its own codes. The attendance module's generic sentence tells the reader to download the
    # week again and upload it, which is not what this screen says to do, and `reason_text` now returns that sentence
    # for any code it does not know - so its answer can no longer be compared with the code to detect the miss.
    shown = attendance_reason(ValueError(code), language)
    return shown or UNKNOWN_ISSUE.get(language, UNKNOWN_ISSUE["ar"])


def _cell_row(cell: Any) -> Any:
    """The sheet row a cell reference points at: D9 is row 9."""
    match = re.search(r"(\d+)$", str(cell or ""))
    return int(match.group(1)) if match else None


def _employee_codes(db: Any, parsed: Any) -> dict[int, str]:
    """The codes of the employees an issue names, so the screen shows the code and not an internal id."""
    from app.models import Employee

    ids = {_field(issue, "employee_id") for issue in (_field(parsed, "issues") or ())}
    ids = {item for item in ids if isinstance(item, int)}
    if not ids:
        return {}
    return dict(db.execute(select(Employee.id, Employee.code).where(Employee.id.in_(ids))).all())


def _issues(parsed: Any, language: str, employee_codes: dict[int, str] | None = None) -> list[dict[str, str]]:
    """The parse's issues, in the neutral columns this screen prints.

    The parse hands back ReturnIssue(code, employee_id, work_date, sheet, cell, raw), so reading the screen's own
    column names off it produced a dash in the row, date and employee columns of every real issue while the cell and
    the note printed (review, 10 Dec 2026). The neutral names are still read first for callers that build dicts.
    """
    codes = employee_codes or {}
    rows: list[dict[str, str]] = []
    for issue in _field(parsed, "issues") or ():
        row_number = _field(issue, "row")
        if row_number is None:
            row_number = _cell_row(_field(issue, "cell"))
        work_date = _field(issue, "date")
        if work_date is None:
            work_date = _field(issue, "work_date")
        employee_code = _field(issue, "employee_code")
        if employee_code is None:
            employee_code = codes.get(_field(issue, "employee_id"))
        rows.append({
            "row": _shown(row_number),
            "date": _shown_date(work_date),
            "employee_code": _shown(employee_code),
            "cell": _shown(_field(issue, "cell")),
            "note": _code_text(_field(issue, "code"), language),
        })
    return rows


def _refusal(code: Any, language: str) -> list[dict[str, str]]:
    """One row for a refusal: the file was not stored, and the code says why."""
    return [{"row": DASH, "date": DASH, "employee_code": DASH, "cell": DASH,
             "note": _code_text(code, language)}]


def _refusal_code(error: Exception) -> Any:
    return getattr(error, "code", None) or str(error)


def _filename_part(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "-", value).strip("-") or "week"


def _reserve_export_id(db: Session) -> int:
    """A fresh positive export number, handed out under a real lock (SCH-1, 9 Dec 2026).

    schedule_weeks.export_id has no sequence of its own, and the number used to be `max(export_id) + 1` read with no
    lock: two exports opened at the same moment took the same number, the returned file then resolved to whichever row
    the database returned first, and a valid file could be refused as another week's. The counter row is locked with
    SELECT ... FOR UPDATE for the rest of the transaction, so the second export waits and takes the next number. The
    unique constraint on schedule_weeks.export_id (migration 0135) refuses a duplicate even if a future path forgets
    this lock. The register's maximum is still read under the lock, so a counter that ever drifted cannot reissue a
    number a week row already carries.
    """
    counter = _locked_counter(db)
    if counter is None:
        # A database built from the models rather than by the migration: seed the row from the register. A concurrent
        # first export inserts it once through a savepoint instead of failing the request.
        highest = db.scalar(select(func.max(ScheduleWeek.export_id))) or 0
        try:
            with db.begin_nested():
                db.add(ScheduleExportCounter(id=EXPORT_COUNTER_ID, last_export_id=highest))
        except IntegrityError:
            pass
        counter = _locked_counter(db)
        if counter is None:
            raise ValueError("The schedule export counter could not be read.")
    highest = db.scalar(select(func.max(ScheduleWeek.export_id))) or 0
    counter.last_export_id = max(counter.last_export_id, highest) + 1
    db.flush()
    return counter.last_export_id


def _locked_counter(db: Session) -> ScheduleExportCounter | None:
    return db.scalar(select(ScheduleExportCounter)
                     .where(ScheduleExportCounter.id == EXPORT_COUNTER_ID)
                     .with_for_update())


def _week_row(db: Session, *, department_id: int, week_start: date, export_id: int, actor: str) -> ScheduleWeek:
    """The register row for this department and week, carrying the export number the workbook is built with."""
    row = db.scalar(select(ScheduleWeek)
                    .where(ScheduleWeek.department_id == department_id, ScheduleWeek.week_start == week_start)
                    .with_for_update())
    if row is None:
        row = ScheduleWeek(department_id=department_id, week_start=week_start, status="draft",
                           export_id=export_id, created_by=actor)
        db.add(row)
    else:
        row.export_id = export_id
    db.flush()
    _record_export_issue(db, row, export_id)
    return row


def _record_export_issue(db: Session, week: ScheduleWeek, export_id: int) -> None:
    """Keep the number this export was issued under, so a file printed before a re-export still names its week."""
    exists = db.scalar(select(ScheduleExportIssue.id)
                       .where(ScheduleExportIssue.week_id == week.id,
                              ScheduleExportIssue.export_id == export_id))
    if exists is None:
        db.add(ScheduleExportIssue(week_id=week.id, export_id=export_id))


def _build_week_workbook(db: Session, *, department_id: int, week_start: date, export_id: int) -> bytes:
    """Seam to U2 (app/schedule_workbook)."""
    from app.schedule_workbook import build_empty_week_workbook
    return build_empty_week_workbook(db, department_id=department_id, week_start=week_start, export_id=export_id)


def _parse_returned_week(db: Session, payload: bytes) -> Any:
    """Seam to U3 (app/schedule_return)."""
    from app.schedule_return import parse_returned_week
    return parse_returned_week(db, payload)


def _store_returned_week(db: Session, parsed: Any, *, actor: str) -> Any:
    """Seam to U3 (app/schedule_return)."""
    from app.schedule_return import store_returned_week
    return store_returned_week(db, parsed, actor=actor)


def _issues_page(templates, request: Request, admin: AdminAccount, language: str, issues: list[dict[str, str]],
                 parsed: Any = None):
    """The issues page: what came back wrong, and that nothing was stored."""
    week_start = _field(parsed, "week_start") if parsed is not None else None
    known = week_start if isinstance(week_start, date) else None
    return templates.TemplateResponse(request=request, name="schedule_return_issues.html", context=dict(
        admin=admin.display_name or admin.username, csrf_token=get_csrf_token(request), t=_text(language),
        issues=issues, month=(known or _month_start("")).strftime("%Y-%m"),
        week_start=known, week_end=known + timedelta(days=6) if known else None))


def router(templates):
    router = APIRouter()

    @router.get("/schedules", response_class=HTMLResponse)
    @takes_exclusive_credential_gate
    def weeks(request: Request, month: str = "", db: Session = Depends(get_db),
              admin: AdminAccount = Depends(require_schedule_access)):
        _require_hr(request, db, admin)
        text = _text(_language(request))
        target = _month_start(month)
        departments = _weekly_departments(db)
        week_starts = _month_week_starts(target)
        registered = _registered_weeks(db, departments, week_starts)
        groups = [dict(department_id=department.id, department_name=department.name,
                       rows=[dict(week_start=start, week_end=start + timedelta(days=6),
                                  status=_status_text(registered.get((department.id, start)), text))
                             for start in week_starts])
                  for department in departments]
        return templates.TemplateResponse(request=request, name="schedule_weeks.html", context=dict(
            admin=admin.display_name or admin.username, csrf_token=get_csrf_token(request), t=text,
            month=target.strftime("%Y-%m"), month_label=_month_label(target, _language(request)), groups=groups,
            stored=request.query_params.get("stored") == "1",
            upload_limit=upload_limit_parts(MAX_RETURN_BYTES),
            error=request.query_params.get("error") in ("export", "return")))

    @router.post("/schedules/export", dependencies=[Depends(csrf_protect)])
    @takes_exclusive_credential_gate
    async def export(request: Request, db: Session = Depends(get_db),
                     admin: AdminAccount = Depends(require_schedule_access)):
        _require_hr(request, db, admin)
        form = await request.form()
        target = _month_start(str(form.get("month", "")))
        try:
            department = _weekly_department(db, form.get("department_id"))
            week_start = _week_start(form.get("week_start"))
            export_id = _reserve_export_id(db)
            _week_row(db, department_id=department.id, week_start=week_start, export_id=export_id,
                      actor=admin.username)
            # The export number is on the week row before the file is built, so no file can leave carrying a number the
            # database never took.
            db.flush()
            payload = _build_week_workbook(db, department_id=department.id, week_start=week_start,
                                           export_id=export_id)
            if not isinstance(payload, (bytes, bytearray)) or not payload:
                raise ValueError("The week workbook is empty.")
        except (ValueError, KeyError, TypeError):
            db.rollback()
            return RedirectResponse("/schedules?error=export&month=" + target.strftime("%Y-%m"), status_code=303)
        db.commit()
        return Response(bytes(payload), media_type=XLSX_MEDIA_TYPE,
                        headers={"Content-Disposition": 'attachment; filename="schedule-%s-%s.xlsx"'
                                 % (_filename_part(department.name), week_start.isoformat())})

    @router.post("/schedules/security-export", dependencies=[Depends(csrf_protect)])
    @takes_exclusive_credential_gate
    async def security_export(request: Request, db: Session = Depends(get_db),
                              admin: AdminAccount = Depends(require_schedule_access)):
        """The monthly Security sheet, empty, day 1 to the end of the month (Mo, 4 Dec 2026 18:20). Stores nothing."""
        _require_hr(request, db, admin)
        form = await request.form()
        try:
            target = _strict_month(str(form.get("month", "")))
        except ValueError:
            db.rollback()
            return RedirectResponse("/schedules?error=export", status_code=303)
        try:
            from app.security_month_workbook import build_empty_month_workbook
            payload = build_empty_month_workbook(db, target, language=_language(request))
        except (ValueError, KeyError, TypeError):
            db.rollback()
            return RedirectResponse("/schedules?error=export&month=" + target.strftime("%Y-%m"), status_code=303)
        db.add(AuditLog(actor=admin.username, action="schedule_security_month_exported", entity_type="schedule_security_month",
                        entity_id=target.strftime("%Y-%m"), new_value="empty_month_sheet_exported"))
        db.commit()
        return Response(payload, media_type=XLSX_MEDIA_TYPE,
                        headers={"Content-Disposition": 'attachment; filename="schedule-Security-%s.xlsx"'
                                 % target.strftime("%Y-%m")})

    @router.post("/schedules/return", dependencies=[Depends(csrf_protect)])
    @takes_exclusive_credential_gate
    async def returned(request: Request, workbook: UploadFile = File(...), db: Session = Depends(get_db),
                       admin: AdminAccount = Depends(require_schedule_access)):
        _require_hr(request, db, admin)
        language = _language(request)
        payload = await workbook.read(MAX_RETURN_BYTES + 1)
        if not payload:
            return _issues_page(templates, request, admin, language, _refusal("empty_file", language))
        if len(payload) > MAX_RETURN_BYTES:
            return _issues_page(templates, request, admin, language, _refusal("file_too_large", language))
        try:
            parsed = _parse_returned_week(db, payload)
        except (ValueError, KeyError) as refusal:
            db.rollback()
            return _issues_page(templates, request, admin, language, _refusal(_refusal_code(refusal), language))
        issues = _issues(parsed, language, _employee_codes(db, parsed))
        if not issues:
            try:
                _store_returned_week(db, parsed, actor=admin.username)
            except (ValueError, KeyError) as refusal:
                db.rollback()
                return _issues_page(templates, request, admin, language,
                                    _refusal(_refusal_code(refusal), language))
            db.commit()
            week_start = _field(parsed, "week_start")
            month = week_start.strftime("%Y-%m") if isinstance(week_start, date) else _month_start("").strftime("%Y-%m")
            return RedirectResponse("/schedules?stored=1&month=" + month, status_code=303)
        return _issues_page(templates, request, admin, language, issues, parsed)

    return router
