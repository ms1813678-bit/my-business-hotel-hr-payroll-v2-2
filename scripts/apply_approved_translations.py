"""Fill the EN/ZH names of departments and employee job titles from the list Mo approved (1 Dec 2026).

Idempotent and data-only: it matches the stored Arabic text exactly and fills only empty EN/ZH fields.
Run once per database: DATABASE_URL=... python -m scripts.apply_approved_translations [--dry-run]
Unknown names are left alone and listed, so new names get entered by hand.
"""
from __future__ import annotations

import sys

from sqlalchemy import select

DEPARTMENTS = {
    "الاستقبال": ("Reception", "前台"),
    "الحسابات": ("Accounts", "财务"),
    "الموارد البشرية": ("Human Resources", "人力资源"),
    "الإشراف الداخلي (الهاوس كيبينج)": ("Housekeeping", "客房部"),
    "المطعم": ("Restaurant", "餐厅"),
    "المطبخ": ("Kitchen", "厨房"),
    "الصيانة": ("Maintenance", "工程维修"),
    "الأمن": ("Security", "安保"),
    "المشتريات": ("Purchasing", "采购"),
}
TITLES = {
    "موظف استقبال": ("Receptionist", "前台接待员"),
    "محاسبة": ("Accountant", "会计"),
    "محاسب": ("Accountant", "会计"),
    "مشرف وردية": ("Shift Supervisor", "班次主管"),
    "مدير الموارد البشرية": ("HR Manager", "人力资源经理"),
    "مدير مالي": ("Finance Manager", "财务经理"),
    "مدير عام": ("General Manager", "总经理"),
    "عامل نظافة": ("Cleaner", "清洁员"),
    "عامل صيانة": ("Maintenance Technician", "维修技工"),
    "فرد أمن": ("Security Guard", "保安"),
    "طاهٍ": ("Cook", "厨师"),
    "ويتر": ("Waiter", "服务员"),
    "نادل": ("Waiter", "服务员"),
}


def apply(db, dry_run: bool = False) -> dict:
    from app.models import AuditLog, Department, Employee
    ACTOR = "system:approved-translations"
    done = {"departments": 0, "employees": 0}
    unknown = {"departments": set(), "titles": set()}
    for d in db.scalars(select(Department)):
        pair = DEPARTMENTS.get((d.name or "").strip())
        if pair is None:
            unknown["departments"].add(d.name)
            continue
        if not d.name_en or not d.name_zh:
            old = f"name_en={d.name_en or ''}; name_zh={d.name_zh or ''}"
            d.name_en = d.name_en or pair[0]
            d.name_zh = d.name_zh or pair[1]
            db.add(AuditLog(actor=ACTOR, action="department_translation_backfill", entity_type="department", entity_id=str(d.id),
                            old_value=old, new_value=f"name_en={d.name_en}; name_zh={d.name_zh}",
                            reason="Approved translation list (Mo, 1 Dec 2026)"))
            done["departments"] += 1
    for e in db.scalars(select(Employee)):
        pair = TITLES.get((e.position or "").strip())
        if pair is None:
            unknown["titles"].add(e.position)
            continue
        if not e.position_en or not e.position_zh:
            old = f"position_en={e.position_en or ''}; position_zh={e.position_zh or ''}"
            e.position_en = e.position_en or pair[0]
            e.position_zh = e.position_zh or pair[1]
            db.add(AuditLog(actor=ACTOR, action="employee_title_translation_backfill", entity_type="employee", entity_id=str(e.id),
                            old_value=old, new_value=f"position_en={e.position_en}; position_zh={e.position_zh}",
                            reason="Approved translation list (Mo, 1 Dec 2026)"))
            done["employees"] += 1
    if dry_run:
        db.rollback()
    else:
        db.commit()
    return {"filled": done, "unknown": {k: sorted(v) for k, v in unknown.items()}}


if __name__ == "__main__":
    from app.db import SessionLocal
    with SessionLocal() as session:
        print(apply(session, "--dry-run" in sys.argv))
