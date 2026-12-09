# ruff: noqa: B008
"""Excel-only attendance screen: HR manager and assistant manager choose the employees whose attendance is approved
from the department Excel only. Rules live in app/attendance_excel_only.py."""
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import attendance_excel_only as svc
from app.csrf import csrf_protect, get_csrf_token
from app.db import get_db
from app.dependencies import require_excel_only_write
from app.models import AdminAccount, AttendanceExcelOnly, Employee


def attendance_excel_only_router(templates):
    router = APIRouter()

    def render(request, db, admin, error=None, status_code=200):
        rows = db.execute(select(AttendanceExcelOnly, Employee).join(Employee, Employee.id == AttendanceExcelOnly.employee_id)
                          .where(AttendanceExcelOnly.cleared_on.is_(None))
                          .order_by(Employee.code)).all()
        flagged = {r.employee_id for r, _ in rows}
        employees = [e for e in db.scalars(select(Employee).order_by(Employee.code)).all() if e.id not in flagged]
        response = templates.TemplateResponse(
            request=request, name="attendance_excel_only.html", status_code=status_code,
            context={"admin": admin.display_name or admin.username, "csrf_token": get_csrf_token(request),
                     "error": error, "rows": rows, "employees": employees})
        response.headers["Cache-Control"] = "no-store"
        return response

    @router.get("/attendance/excel-only", response_class=HTMLResponse)
    def page(request: Request, db: Session = Depends(get_db), admin: AdminAccount = Depends(require_excel_only_write)):
        return render(request, db, admin)

    @router.post("/attendance/excel-only", response_class=HTMLResponse, dependencies=[Depends(csrf_protect)])
    async def add(request: Request, db: Session = Depends(get_db), admin: AdminAccount = Depends(require_excel_only_write)):
        form = await request.form()
        try:
            svc.set_flag(db, actor=admin, employee_id=int(form.get("employee_id", "")), reason=form.get("reason"))
            db.commit()
        except svc.ExcelOnlyRefused as exc:
            return render(request, db, admin, str(exc), 400)
        except ValueError:
            return render(request, db, admin, "بيانات غير مكتملة.", 400)
        return RedirectResponse("/attendance/excel-only", status_code=303)

    @router.post("/attendance/excel-only/{employee_id}/clear", response_class=HTMLResponse,
                 dependencies=[Depends(csrf_protect)])
    async def clear(employee_id: int, request: Request, db: Session = Depends(get_db),
                    admin: AdminAccount = Depends(require_excel_only_write)):
        form = await request.form()
        try:
            svc.clear_flag(db, actor=admin, employee_id=employee_id, reason=form.get("reason"))
            db.commit()
        except svc.ExcelOnlyRefused as exc:
            return render(request, db, admin, str(exc), 400)
        return RedirectResponse("/attendance/excel-only", status_code=303)

    return router
