# ruff: noqa: B008
"""Salary change notices: the list, the read mark and the finance manager's salary form (Mo, 30 Nov 2026, option 1, mockup 8).

HR manager and finance manager only; the assistant is refused (salary is hidden from that role). CSRF on every POST.
The finance form works on the main computer (applies at once) and on a finance device (saves a pending notice that main
applies at the next sync; the salary on the device changes only when main answers). The HR manager edits through the
existing employee edit screen, which now also writes the notice."""
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.csrf import csrf_protect, get_csrf_token
from app.db import get_db
from app.dependencies import ROLE_LABELS, require_payroll_access
from app.models import AdminAccount, Employee, SalaryChangeNotice
from app.open_month import today_cairo
from app.salary_notices import (ADMIN, FINANCE, add_notice, apply_salary_change, problem_detail,
                                problem_message, salary_change_problem,
                                seen_column, unseen_count)

SHOW = 200


def salary_notice_router(templates, settings):
    router = APIRouter()
    def is_device():
        return bool(getattr(settings, "sync_enabled", False)) and getattr(settings, "sync_device_role", "main") == "secondary"

    def _rows(db, role):
        other = ADMIN if role == FINANCE else FINANCE
        col = seen_column(role)
        out = []
        for n in db.scalars(select(SalaryChangeNotice).order_by(SalaryChangeNotice.created_at.desc(),
                                                                SalaryChangeNotice.id.desc()).limit(SHOW)).all():
            emp = db.get(Employee, n.employee_id)
            out.append(dict(uid=n.sync_uid, employee=f"{emp.full_name} ({emp.code})" if emp else "-", old=n.old_salary,
                            new=n.new_salary, effective=n.effective_date, reason=n.reason, status=n.status,
                            who=ROLE_LABELS.get(n.actor_role, n.actor_role), device=n.actor_label,
                            when=n.created_at, mine=n.actor_role == role,
                            unread=n.actor_role == other and n.status == "applied" and getattr(n, col) is None,
                            seen_by=n.hr_seen_by if role == FINANCE else n.finance_seen_by))
        return out

    def _page(request, db, admin, error=None, done=None, status_code=200, error_detail=None):
        employees = []
        if admin.role == FINANCE:
            employees = db.scalars(select(Employee).where(Employee.status == "active").order_by(Employee.code)).all()
        response = templates.TemplateResponse(request=request, name="salary_notices.html", status_code=status_code, context=dict(
            admin=admin.username, role=admin.role, csrf_token=get_csrf_token(request), rows=_rows(db, admin.role),
            unread=unseen_count(db, admin.role), employees=employees, error=error, error_detail=error_detail,
            done=done, on_device=is_device(),
            today=today_cairo().isoformat()))
        response.headers["Cache-Control"] = "no-store"
        return response

    @router.get("/salary-notices")
    def notices(request: Request, done: str | None = None, db: Session = Depends(get_db),
                admin: AdminAccount = Depends(require_payroll_access)):
        return _page(request, db, admin, done=done if done in ("applied", "pending") else None)

    @router.post("/salary-notices/{uid}/seen", dependencies=[Depends(csrf_protect)])
    def mark_seen(uid: str, db: Session = Depends(get_db), admin: AdminAccount = Depends(require_payroll_access)):
        n = db.scalar(select(SalaryChangeNotice).where(SalaryChangeNotice.sync_uid == uid))
        if n is None:
            raise HTTPException(status_code=404, detail="الإشعار غير موجود.")
        col = seen_column(admin.role)
        if getattr(n, col) is None:
            setattr(n, col, datetime.now(timezone.utc))
            setattr(n, col.replace("_at", "_by"), admin.username)
            db.commit()
        return RedirectResponse("/salary-notices", status_code=303)

    @router.post("/salary-notices/new", dependencies=[Depends(csrf_protect)])
    def new_salary(request: Request, employee_id: int = Form(...), new_salary: str = Form(...),
                   effective_date: date = Form(...), reason: str = Form(...), db: Session = Depends(get_db),
                   admin: AdminAccount = Depends(require_payroll_access)):
        if admin.role != FINANCE:   # the HR manager edits through the employee edit screen
            raise HTTPException(status_code=403, detail="هذا الجزء غير متاح لصلاحية حسابك.")
        emp = db.get(Employee, employee_id)
        reason = reason.strip()
        try:
            new = Decimal(new_salary.strip())
        except InvalidOperation:
            new = None
        problem = "amount_invalid" if new is None else salary_change_problem(db, emp, new, reason, effective_date)
        if problem:
            return _page(request, db, admin, error=problem_message(db, emp, problem), status_code=400,
                         error_detail=problem_detail(db, emp, problem,
                                                     getattr(request.state, 'language', 'ar')))
        if is_device():   # main applies it at the next sync; nothing about the salary changes here
            add_notice(db, emp, None, new, effective_date, reason, actor_role=FINANCE, actor_label=admin.username,
                       status="pending")
            done = "pending"
        else:
            apply_salary_change(db, emp, new, effective_date, reason, actor_role=FINANCE, actor_label=admin.username,
                                audit_actor=admin.username)
            done = "applied"
        db.commit()
        return RedirectResponse(f"/salary-notices?done={done}", status_code=303)

    return router


def register_salary_notice_routes(app, templates, settings):
    app.include_router(salary_notice_router(templates, settings))
