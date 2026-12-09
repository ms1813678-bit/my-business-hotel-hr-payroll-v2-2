# ruff: noqa: B008
"""Read-only legacy department workbook review. Original bytes preserved; import disabled."""
import re
from pathlib import Path
from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from app.csrf import csrf_protect, get_csrf_token
from app.db import SessionLocal
from app.dependencies import require_staff_write
from app.legacy_department_evidence import parse_legacy_department, prepare_import_review
from app.leave_identity_preview import EmployeeIdentity
from app.models import AdminAccount, Employee

LEGACY_EVIDENCE_DIR = Path('var') / 'legacy_leave_evidence'
MAX_BYTES = 10_000_000

# Register day-code readings shown for normalized host codes.
DAY_READINGS = {
    '': 'حضور (وفق قاعدة ملفات الأقسام المعتمدة)',
    'A': 'سنوي', 'S': 'مرضي', 'U': 'غياب', 'W': 'راحة أسبوعية', 'H': 'عطلة رسمية',
}
ISSUE_READINGS = {
    'unknown_day_code': 'كود يوم غير معروف',
    'employee_code_not_found': 'الكود غير موجود بالنظام',
    'duplicate_employee_code': 'كود مكرر — يُحسم يدويا',
    'employee_code_name_conflict': 'الكود والاسم غير متطابقين',
    'duplicate_employee_name': 'اسم مكرر — يُحسم يدويا',
    'missing_employee_identity': 'هوية الموظف غير موجودة في الملف',
}


def legacy_import_router(templates):
    router = APIRouter()

    def render(request, actor, status=200, **values):
        context = dict(admin=actor, csrf_token=get_csrf_token(request), review=None,
            evidence=None, error=None, year='', open_items=0, quality_issues=(),
            matched=(), days=(), days_total=0, truncated=False, DAY_READINGS=DAY_READINGS,
            ISSUE_READINGS=ISSUE_READINGS)
        context.update(values)
        response = templates.TemplateResponse(request=request,
            name='leave_legacy_import.html', context=context, status_code=status)
        response.headers['Cache-Control'] = 'no-store'
        return response

    @router.get('/leave/legacy-import')
    def page(request: Request, admin: AdminAccount = Depends(require_staff_write)):
        return render(request, admin.username)

    @router.post('/leave/legacy-import', dependencies=[Depends(csrf_protect)])
    def review(request: Request, file: UploadFile = File(None), year: str = Form(''),
               admin: AdminAccount = Depends(require_staff_write)):
        try:
            if file is None or not (file.filename or '').strip():
                return render(request, admin.username, 400, error='الملف مطلوب.')
            if re.fullmatch('[0-9]{4}', year or '') is None:
                return render(request, admin.username, 400,
                    error='سنة المصدر الصريحة مطلوبة.', year=year)
            raw = file.file.read(MAX_BYTES + 1)
            if not raw:
                return render(request, admin.username, 400, error='الملف فارغ.', year=year)
            if len(raw) > MAX_BYTES:
                return render(request, admin.username, 400,
                    error='حجم الملف يتجاوز الحد.', year=year)
            source_identity = file.filename.strip()
            evidence = parse_legacy_department(raw, source_identity=source_identity,
                year=int(year))
            # The original bytes are preserved exactly, keyed by their digest,
            # before any review is presented. Same digest → same preserved file.
            LEGACY_EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
            preserved = LEGACY_EVIDENCE_DIR / (evidence.source_sha256 + '.xlsx')
            if not preserved.exists():
                preserved.write_bytes(evidence.original_bytes)
            with SessionLocal() as db, db.no_autoflush:
                identities = tuple(EmployeeIdentity(employee_id=e.id, code=e.code,
                    name=e.full_name) for e in db.scalars(select(Employee)).all())
            review_bundle = prepare_import_review(evidence, identities=identities)
            open_items = (len(review_bundle.unresolved_employees)
                + len(review_bundle.unresolved_days))
            days = review_bundle.days[:200]
            return render(request, admin.username, evidence=evidence,
                review=review_bundle, year=year, open_items=open_items,
                quality_issues=evidence.issues[:200], matched=review_bundle.identities,
                days=days, days_total=len(review_bundle.days),
                truncated=len(review_bundle.days) > 200)
        # Preserving the original bytes can fail on the host (read-only tree, permissions, full disk); that is a
        # refused upload the user can act on, not a server error.
        # KeyError and IndexError are here so a shape the parser did not expect still reads as a refused file
        # rather than a server error (reviewer, 9 Dec 2026).
        except (ValueError, TypeError, KeyError, IndexError, SQLAlchemyError, OSError):
            return render(request, admin.username, 400,
                error='تعذرت قراءة ملف السجل القديم. راجع الملف والسنة.', year=year)
    return router
