# ruff: noqa: B008
"""Lateness permissions screen (إذن تأخير وانصراف): HR manager and assistant manager assign P15 or P120 to one late
arrival or early leave. Rules live in app/lateness_permission_service.py; money in app/lateness_rules.py."""
from datetime import date

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import lateness_permission_service as svc
from app.csrf import csrf_protect, get_csrf_token
from app.db import get_db
from app.dependencies import require_attendance_write
from app.models import AdminAccount, Employee, LatenessPermission, LatenessWaiver
from app.open_month import today_cairo


def lateness_permission_router(templates):
    router = APIRouter()

    def render(request, db, admin, error=None, status_code=200, month=None):
        today = today_cairo()
        first = month or today.replace(day=1)
        start, end = svc.month_bounds(first)
        rows = db.execute(
            select(LatenessPermission, Employee).join(Employee, Employee.id == LatenessPermission.employee_id)
            .where(LatenessPermission.work_date >= start, LatenessPermission.work_date <= end)
            .order_by(LatenessPermission.work_date, Employee.code)).all()
        waivers = db.execute(
            select(LatenessWaiver, Employee).join(Employee, Employee.id == LatenessWaiver.employee_id)
            .where(LatenessWaiver.month_start == start)
            .order_by(LatenessWaiver.work_date, Employee.code)).all()
        employees = db.scalars(select(Employee).order_by(Employee.code)).all()
        response = templates.TemplateResponse(
            request=request, name="lateness_permissions.html", status_code=status_code,
            context={"admin": admin.display_name or admin.username, "csrf_token": get_csrf_token(request),
                     "error": error, "rows": rows, "waivers": waivers, "employees": employees, "month": first})
        response.headers["Cache-Control"] = "no-store"
        return response

    def parse_month(value):
        try:
            return date.fromisoformat(f"{value}-01") if value else None
        except ValueError:
            return None

    @router.get("/attendance/lateness-permissions", response_class=HTMLResponse)
    def page(request: Request, month: str | None = None, db: Session = Depends(get_db),
             admin: AdminAccount = Depends(require_attendance_write)):
        return render(request, db, admin, month=parse_month(month))

    @router.post("/attendance/lateness-permissions", response_class=HTMLResponse, dependencies=[Depends(csrf_protect)])
    async def assign(request: Request, db: Session = Depends(get_db),
                     admin: AdminAccount = Depends(require_attendance_write)):
        form = await request.form()
        try:
            day = date.fromisoformat(str(form.get("work_date", "")))
            svc.assign(db, actor=admin, employee_id=int(form.get("employee_id", "")), work_date=day,
                       kind=str(form.get("kind", "")), code=str(form.get("code", "")), reason=form.get("reason"))
        except svc.PermissionRefused as exc:
            return render(request, db, admin, str(exc), 400)
        except ValueError:
            return render(request, db, admin, "بيانات الإذن غير مكتملة.", 400)
        return RedirectResponse(f"/attendance/lateness-permissions?month={day:%Y-%m}", status_code=303)

    @router.post("/attendance/lateness-permissions/{permission_id}/remove", response_class=HTMLResponse,
                 dependencies=[Depends(csrf_protect)])
    def remove(permission_id: int, request: Request, db: Session = Depends(get_db),
               admin: AdminAccount = Depends(require_attendance_write)):
        try:
            svc.remove(db, actor=admin, permission_id=permission_id)
        except svc.PermissionRefused as exc:
            return render(request, db, admin, str(exc), 400)
        return RedirectResponse("/attendance/lateness-permissions", status_code=303)

    @router.post("/attendance/lateness-permissions/waive-day", response_class=HTMLResponse,
                 dependencies=[Depends(csrf_protect)])
    async def waive_day(request: Request, db: Session = Depends(get_db),
                        admin: AdminAccount = Depends(require_attendance_write)):
        form = await request.form()
        try:
            day = date.fromisoformat(str(form.get("work_date", "")))
            svc.waive_day(db, actor=admin, employee_id=int(form.get("employee_id", "")), work_date=day,
                          reason=form.get("reason"))
        except svc.PermissionRefused as exc:
            return render(request, db, admin, str(exc), 400)
        except ValueError:
            return render(request, db, admin, "بيانات الإذن غير مكتملة.", 400)
        return RedirectResponse(f"/attendance/lateness-permissions?month={day:%Y-%m}", status_code=303)

    @router.post("/attendance/lateness-permissions/waive-month", response_class=HTMLResponse,
                 dependencies=[Depends(csrf_protect)])
    async def waive_month(request: Request, db: Session = Depends(get_db),
                          admin: AdminAccount = Depends(require_attendance_write)):
        form = await request.form()
        try:
            first = date.fromisoformat(f"{form.get('month', '')}-01")
            svc.waive_month(db, actor=admin, employee_id=int(form.get("employee_id", "")), month_start=first,
                            reason=form.get("reason"))
        except svc.PermissionRefused as exc:
            return render(request, db, admin, str(exc), 400)
        except ValueError:
            return render(request, db, admin, "بيانات الإذن غير مكتملة.", 400)
        return RedirectResponse(f"/attendance/lateness-permissions?month={first:%Y-%m}", status_code=303)

    @router.post("/attendance/lateness-permissions/waivers/{waiver_id}/remove", response_class=HTMLResponse,
                 dependencies=[Depends(csrf_protect)])
    def remove_waiver(waiver_id: int, request: Request, db: Session = Depends(get_db),
                      admin: AdminAccount = Depends(require_attendance_write)):
        try:
            svc.remove_waiver(db, actor=admin, waiver_id=waiver_id)
        except svc.PermissionRefused as exc:
            return render(request, db, admin, str(exc), 400)
        return RedirectResponse("/attendance/lateness-permissions", status_code=303)

    return router
