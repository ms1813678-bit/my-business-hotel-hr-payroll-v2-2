# ruff: noqa: B008
"""Where a deduction on the payroll run came from: the minutes, the rate and the arithmetic.

The financial manager opens the run, sees 21.88 beside an employee and has nowhere to press: the card links to the pay
basis, the payslip, the Excel and the allowance table, and the edit panel shows the same figure in a bare number box.
The minutes and the rate are stored (the item's late_minutes and one rate row per charged day), so the sheet can show
the sum instead of asking for trust (10 Dec 2026: «المدير المالي بيسأل ليه ده ٢١٫٨٨ وملوش مكان يدوس فيه»).

Read-only. Nothing here changes a figure, approves, or pays.
"""
from __future__ import annotations

from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.csrf import get_csrf_token
from app.db import SessionLocal
from app.dependencies import require_staff_write
from app.models import AdminAccount, PayrollItem, PayrollItemDayRate, PayrollRun
from app.payroll_math import money

KIND_LABELS = {
    "lateness": ("تأخير", "Lateness", "迟到"),
    "early_leave": ("انصراف مبكر", "Early leave", "早退"),
    "absence": ("غياب", "Absence", "缺勤"),
}


def deduction_lines(db, item: PayrollItem, *, days_in_month: int, daily_hours: Decimal) -> list[dict]:
    """One line per charged day, with the rate in force on it and the money it produced.

    The rate column holds the month's basic for that day, so a minute costs rate / (daily hours x 30 x 60) - the
    divisor the payroll itself uses - while an absence day costs rate / the month's days. `quantity` is minutes for
    lateness and early leave, days for absence.
    """
    rows = db.scalars(
        select(PayrollItemDayRate).where(PayrollItemDayRate.payroll_item_id == item.id)
        .order_by(PayrollItemDayRate.kind, PayrollItemDayRate.work_date)
    ).all()
    lines = []
    for row in rows:
        rate = Decimal(str(row.rate))
        quantity = Decimal(str(row.quantity))
        if row.kind == "absence":
            amount = money(rate * quantity / Decimal(days_in_month)) if days_in_month else Decimal("0.00")
            unit = "days"
        else:
            # The payroll prices a late minute over 30 days, not over the month's own length: the engine divides by
            # daily hours x 30 x 60, so the page must use the same divisor or it explains a figure nobody charged.
            divisor = Decimal(daily_hours) * Decimal(30) * Decimal(60) if daily_hours else Decimal(0)
            amount = money(rate * quantity / divisor) if divisor else Decimal("0.00")
            unit = "minutes"
        lines.append({"work_date": row.work_date, "kind": row.kind, "quantity": quantity, "rate": rate,
                      "amount": amount, "unit": unit})
    return lines


# Lateness and early departure are charged into one stored figure (item.lateness_deduction), so the page shows them
# as one block with one stored amount beside them: it used to print a hard 0.00 for early leave next to early-leave
# lines that carried money, and a financial manager reads a zero as "nothing was charged" (10 Dec 2026).
MERGED_LABEL = ("تأخير وانصراف مبكر", "Lateness and early leave", "迟到与早退")


def deduction_blocks(item, lines) -> dict:
    """The page's blocks: the merged lateness + early-departure block, then absence, each with its own difference.

    `difference` is stored minus the sum of the printed lines. The lines round each day and the engine rounds the
    month, so the two can differ by a piastre: that difference is shown as its own line instead of being hidden.
    """
    stored_lateness = money(Decimal(str(item.lateness_deduction or 0)))
    stored_absence = money(Decimal(str(item.absence_deduction or 0)))
    merged_lines = sorted((line for line in lines if line["kind"] in ("lateness", "early_leave")),
                          key=lambda line: (line["work_date"], line["kind"]))
    absence_lines = [line for line in lines if line["kind"] == "absence"]
    merged = {
        "label": MERGED_LABEL,
        "lines": merged_lines,
        "minutes": sum((line["quantity"] for line in merged_lines if line["unit"] == "minutes"), Decimal(0)),
        "days": Decimal(0),
        "parts": {
            "lateness": sum((line["quantity"] for line in merged_lines if line["kind"] == "lateness"), Decimal(0)),
            "early_leave": sum((line["quantity"] for line in merged_lines if line["kind"] == "early_leave"), Decimal(0)),
        },
        "from_lines": sum((line["amount"] for line in merged_lines), Decimal(0)),
        "stored": stored_lateness,
        "difference": stored_lateness - sum((line["amount"] for line in merged_lines), Decimal(0)),
    }
    absence = {
        "label": KIND_LABELS["absence"],
        "lines": absence_lines,
        "minutes": Decimal(0),
        "days": sum((line["quantity"] for line in absence_lines), Decimal(0)),
        "parts": {},
        "from_lines": sum((line["amount"] for line in absence_lines), Decimal(0)),
        "stored": stored_absence,
        "difference": stored_absence - sum((line["amount"] for line in absence_lines), Decimal(0)),
    }
    return {"lateness_and_early": merged, "absence": absence}


def deduction_router(templates):
    router = APIRouter()

    @router.get("/payroll/items/{item_id}/deduction-detail", response_class=HTMLResponse)
    def page(request: Request, item_id: int, admin: AdminAccount = Depends(require_staff_write)):
        try:
            with SessionLocal() as db:
                item = db.get(PayrollItem, item_id, populate_existing=True)
                if item is None:
                    raise ValueError("saved payroll item missing")
                run = db.get(PayrollRun, item.payroll_run_id)
                if run is None:
                    raise ValueError("saved payroll run missing")
                days_in_month = (run.period_end - run.period_start).days + 1
                daily_hours = Decimal(str(item.daily_hours or 8))
                lines = deduction_lines(db, item, days_in_month=days_in_month, daily_hours=daily_hours)
                shown = deduction_blocks(item, lines)
                # The footer used to say "the card's total deductions" and add up lateness and absence only, so it
                # named a figure the card never showed. It now prints every line the card adds, each with its own
                # name, and the total is the card's own: the same deduction_line_amounts the card sums, printed
                # whole-pound row by row so the rows above the total add up to it exactly (11 Dec 2026).
                from app.payroll_workflow import deduction_line_amounts
                from app.payslip import deduction_entries
                from app.print_amounts import printed_pounds, printed_total

                amounts = deduction_line_amounts(item)
                components = [{"label": row["label"], "amount": printed_pounds(row["amount"])}
                              for row in deduction_entries(item, lambda text: text)]
                context = {
                    "admin": admin.username,
                    "csrf_token": get_csrf_token(request),
                    "item": item,
                    "run": run,
                    "days_in_month": days_in_month,
                    "daily_hours": daily_hours,
                    "minutes_rate": (Decimal(str(item.salary_basis)) / (Decimal(30) * daily_hours * 60))
                    if daily_hours else Decimal(0),
                    "kinds": shown,
                    "deduction_components": components,
                    "card_deductions": printed_total(amounts.values()),
                    "late_minutes": item.late_minutes,
                    "early_minutes": item.early_minutes,
                }
                response = templates.TemplateResponse(request=request, name="deduction_detail.html", context=context)
                response.headers["Cache-Control"] = "no-store"
                return response
        except (ValueError, SQLAlchemyError) as exc:
            raise HTTPException(status_code=404, detail="تعذر عرض تفصيل الخصم.",
                                headers={"Cache-Control": "no-store"}) from exc

    return router
