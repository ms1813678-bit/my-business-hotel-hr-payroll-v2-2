# ruff: noqa: B008
"""Absence day weights screen: the recorded absence days (U) of a month with a 1 or 2 deduction day choice.
HR manager and assistant manager only. Absence days themselves are never created here."""
from datetime import date

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import absence_weight_service as svc
from app.csrf import csrf_protect, get_csrf_token
from app.db import get_db
from app.dependencies import require_attendance_write
from app.lateness_permission_service import month_bounds
from app.models import AbsenceDayWeight, AdminAccount, Employee, LeaveRegisterEntry
from app.open_month import today_cairo


def absence_weight_router(templates):
    router = APIRouter()

    def parse_month(value):
        try:
            return date.fromisoformat(f"{value}-01") if value else None
        except ValueError:
            return None

    def render(request, db, admin, error=None, status_code=200, month=None):
        first = month or today_cairo().replace(day=1)
        start, end = month_bounds(first)
        rows = db.execute(
            select(LeaveRegisterEntry, Employee).join(Employee, Employee.id == LeaveRegisterEntry.employee_id)
            .where(LeaveRegisterEntry.code == "U", LeaveRegisterEntry.work_date >= start,
                   LeaveRegisterEntry.work_date <= end)
            .order_by(LeaveRegisterEntry.work_date, Employee.code)).all()
        heavy = {(w.employee_id, w.work_date) for w in db.scalars(select(AbsenceDayWeight).where(
            AbsenceDayWeight.work_date >= start, AbsenceDayWeight.work_date <= end)).all()}
        days = [{"entry": e, "employee": emp, "weight": 2 if (e.employee_id, e.work_date) in heavy else 1}
                for e, emp in rows]
        response = templates.TemplateResponse(
            request=request, name="absence_weights.html", status_code=status_code,
            context={"admin": admin.display_name or admin.username, "csrf_token": get_csrf_token(request),
                     "error": error, "days": days, "month": first})
        response.headers["Cache-Control"] = "no-store"
        return response

    @router.get("/attendance/absence-weights", response_class=HTMLResponse)
    def page(request: Request, month: str | None = None, db: Session = Depends(get_db),
             admin: AdminAccount = Depends(require_attendance_write)):
        return render(request, db, admin, month=parse_month(month))

    @router.post("/attendance/absence-weights", response_class=HTMLResponse, dependencies=[Depends(csrf_protect)])
    async def save(request: Request, db: Session = Depends(get_db),
                   admin: AdminAccount = Depends(require_attendance_write)):
        form = await request.form()
        try:
            day = date.fromisoformat(str(form.get("work_date", "")))
            svc.set_weight(db, actor=admin, employee_id=int(form.get("employee_id", "")), work_date=day,
                           weight=int(form.get("weight", "")), reason=form.get("reason"))
            db.commit()
        except svc.WeightRefused as exc:
            return render(request, db, admin, str(exc), 400)
        except ValueError:
            return render(request, db, admin, "بيانات وزن الغياب غير مكتملة.", 400)
        return RedirectResponse(f"/attendance/absence-weights?month={day:%Y-%m}", status_code=303)

    return router
