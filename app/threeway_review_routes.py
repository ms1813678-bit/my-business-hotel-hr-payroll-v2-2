# ruff: noqa: B008
"""Three-source review screen (U10): list the differing days and let HR pass one with a reason.

The comparison itself and the wording of each issue code belong to other units (U8, U9); this module only shows what the
store persisted and performs the pass. HR only: the pass approves an attendance day, so the account rule is the one the
attendance approvals use (the HR manager). Every new Arabic sentence here is drafted for Mo's approval.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from app import threeway_review_store as store
from app.csrf import csrf_protect, get_csrf_token
from app.db import get_db
from app.dependencies import require_system_admin
from app.models import CAIRO_TZ, AdminAccount

TEXT = {
    "en": {
        "مراجعة المصادر الثلاثة": "Three-source review",
        "البصمة أولاً، ثم جدول الشيفت، ثم ملف القسم. اليوم المتطابق يُعتمد تلقائياً، والاختلاف يُعرض هنا مع السبب والفرق.":
            "Fingerprint first, then the shift schedule, then the department file. A day the sources agree on is "
            "approved automatically; a difference is listed here with its reason and the difference.",
        "تشغيل المقارنة": "Run the comparison",
        "الأيام المفتوحة": "Open days",
        "لا توجد أيام مفتوحة في هذا الشهر.": "No open days in this month.",
        "آخر تشغيل": "Last run",
        "تلقائي": "Automatic",
        "تم تشغيل المقارنة.": "The comparison has run.",
        "تم اعتماد البند.": "The item has been passed.",
        "اكتب سبب الاعتماد أولاً.": "Write the reason for passing this day first.",
        "هذا البند معتمد أو محسوم من قبل.": "This item is already passed or resolved.",
        "لا توجد بصمة دخول وخروج لهذا اليوم.": "This day has no fingerprint in and out to approve.",
        "الشهر مغلق أو معتمد ولا يمكن مراجعته.": "The month is closed or approved and cannot be reviewed.",
        "المقارنة بين المصادر الثلاثة غير متاحة في هذه النسخة بعد.":
            "The comparison of the three sources is not available in this version yet.",
        "لم يتم حفظ التغيير. أعد المحاولة.": "The change was not saved. Try again.",
        "اعتماد تلقائي: المصادر متطابقة": "Automatic approval: the sources match",
    },
    "zh": {
        "مراجعة المصادر الثلاثة": "三来源审核",
        "البصمة أولاً، ثم جدول الشيفت، ثم ملف القسم. اليوم المتطابق يُعتمد تلقائياً، والاختلاف يُعرض هنا مع السبب والفرق.":
            "先看指纹，再看班表，最后看部门文件。三个来源一致的日期自动批准，有差异的日期在这里列出原因和差异。",
        "تشغيل المقارنة": "运行比对",
        "الأيام المفتوحة": "未处理的天数",
        "لا توجد أيام مفتوحة في هذا الشهر.": "本月没有未处理的天数。",
        "آخر تشغيل": "上次运行",
        "تلقائي": "自动",
        "تم تشغيل المقارنة.": "已完成比对。",
        "تم اعتماد البند.": "已批准该条目。",
        "اكتب سبب الاعتماد أولاً.": "请先填写批准原因。",
        "هذا البند معتمد أو محسوم من قبل.": "该条目已批准或已处理。",
        "لا توجد بصمة دخول وخروج لهذا اليوم.": "该日期没有可用于批准的指纹上下班时间。",
        "الشهر مغلق أو معتمد ولا يمكن مراجعته.": "该月份已关闭或已批准，无法审核。",
        "المقارنة بين المصادر الثلاثة غير متاحة في هذه النسخة بعد.": "此版本尚不支持三个来源的比对。",
        "لم يتم حفظ التغيير. أعد المحاولة.": "未保存更改，请重试。",
        "اعتماد تلقائي: المصادر متطابقة": "自动批准：来源一致",
    },
}

ERROR_KEYS = {
    "threeway_review_pass_reason_required": "reason",
    "threeway_review_item_not_found": "missing",
    "threeway_review_item_already_passed": "passed",
    "threeway_review_day_already_resolved": "passed",
    "threeway_review_day_not_reviewable": "passed",
    "threeway_review_day_without_fingerprint_times": "no_times",
    "threeway_review_month_locked": "locked",
    "threeway_review_unavailable": "unavailable",
}

ERROR_TEXT = {
    "reason": "اكتب سبب الاعتماد أولاً.",
    "missing": "السجل المطلوب غير موجود.",
    "passed": "هذا البند معتمد أو محسوم من قبل.",
    "no_times": "لا توجد بصمة دخول وخروج لهذا اليوم.",
    "locked": "الشهر مغلق أو معتمد ولا يمكن مراجعته.",
    "unavailable": "المقارنة بين المصادر الثلاثة غير متاحة في هذه النسخة بعد.",
    "generic": "لم يتم حفظ التغيير. أعد المحاولة.",
}

DONE_TEXT = {"run": "تم تشغيل المقارنة.", "passed": "تم اعتماد البند."}


def month_period(year, month):
    first = date(year, month, 1)
    following = (first + timedelta(days=32)).replace(day=1)
    return first, following - timedelta(days=1)


def current_month():
    today = datetime.now(CAIRO_TZ).date()
    return today.year, today.month


def _error_text(key):
    return ERROR_TEXT.get(key or "", None)


def _error_key(exc):
    return ERROR_KEYS.get(str(exc), "generic")


def _latin_employee_names(db, items, language):
    """The name an English or Chinese page carries: the Latin spelling, generated when HR stored none.

    Mo, 1 Dec 2026: names are entered in Arabic and the Latin spelling appears in the English and Chinese pages; a
    name HR typed in Latin is never overwritten. app/ar_translit.latin_name is the one function that decides, so this
    screen calls it instead of spelling a name its own way (Main, 10 Dec 2026).
    """
    if language not in ("en", "zh") or not items:
        return
    from sqlalchemy import select

    from app.ar_translit import latin_name
    from app.models import Employee

    ids = {item["employee_id"] for item in items if isinstance(item.get("employee_id"), int)}
    if not ids:
        return
    people = {person.id: person for person in db.scalars(select(Employee).where(Employee.id.in_(ids))).all()}
    for item in items:
        person = people.get(item["employee_id"])
        if person is not None:
            item["employee_name"] = latin_name(person) or person.full_name


def router(templates):
    api = APIRouter()

    def render(request, admin, db, *, year, month, status_code=200, error=None, done=None):
        period_start, period_end = month_period(year, month)
        items = store.list_review_days(db, period_start=period_start, period_end=period_end)
        _latin_employee_names(db, items, getattr(getattr(request, "state", None), "language", "ar") or "ar")
        response = templates.TemplateResponse(
            request=request, name="threeway_review.html", status_code=status_code,
            context={"admin": admin.display_name or admin.username, "csrf_token": get_csrf_token(request),
                     "year": year, "month": month, "items": items, "open_count": len(items),
                     "run": store.last_run(db, period_start, period_end),
                     "error": error, "done": done})
        response.headers["Cache-Control"] = "no-store"
        return response

    def back(year, month, *, error=None, done=None):
        query = f"year={year}&month={month}"
        if error:
            query += f"&error={error}"
        if done:
            query += f"&done={done}"
        return RedirectResponse(f"/attendance/threeway-review?{query}", status_code=303)

    @api.get("/attendance/threeway-review", response_class=HTMLResponse)
    def page(request: Request, year: int | None = None, month: int | None = None,
             admin: AdminAccount = Depends(require_system_admin), db: Session = Depends(get_db)):
        default_year, default_month = current_month()
        chosen_year = year if year and 2000 <= year <= 2100 else default_year
        chosen_month = month if month and 1 <= month <= 12 else default_month
        return render(request, admin, db, year=chosen_year, month=chosen_month,
                      error=_error_text(request.query_params.get("error")),
                      done=DONE_TEXT.get(request.query_params.get("done", "")))

    @api.post("/attendance/threeway-review/run", dependencies=[Depends(csrf_protect)])
    def run(year: int = Form(...), month: int = Form(...), admin: AdminAccount = Depends(require_system_admin),
            db: Session = Depends(get_db)):
        if not 2000 <= year <= 2100 or not 1 <= month <= 12:
            return back(*current_month(), error="generic")
        period_start, period_end = month_period(year, month)
        try:
            store.run_month_review(db, period_start=period_start, period_end=period_end, actor=admin.username)
            db.commit()
        except ValueError as exc:
            db.rollback()
            return back(year, month, error=_error_key(exc))
        return back(year, month, done="run")

    @api.post("/attendance/threeway-review/{item_id}/pass", dependencies=[Depends(csrf_protect)])
    def pass_item(item_id: int, reason: str = Form(""), year: int = Form(...), month: int = Form(...),
                  admin: AdminAccount = Depends(require_system_admin), db: Session = Depends(get_db)):
        if not 2000 <= year <= 2100 or not 1 <= month <= 12:
            return back(*current_month(), error="generic")
        try:
            store.pass_review_item(db, item_id=item_id, reason=reason, actor=admin.username)
            db.commit()
        except ValueError as exc:
            db.rollback()
            return back(year, month, error=_error_key(exc))
        return back(year, month, done="passed")

    return api
