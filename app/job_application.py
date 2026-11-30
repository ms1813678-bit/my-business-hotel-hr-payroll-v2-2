"""Job application / Personal History Form (استمارة التوظيف), ledger item 11: pure data rules and the Word form.

No database, no network. Applicant data is personal: this module never sends it anywhere, and no AI module may
import it (a test enforces that). Tests use obviously fake data only.

WRITER DEFAULTS (not Mo's decisions, each can change after he sees the screen):
- row limits: 4 qualifications, 4 courses, 5 experience rows, 3 skills, 4 languages, 3 contact persons;
- required: first name, father's name, mobile; every other field may stay empty;
- marital status choices: single, married, divorced, widowed; language levels: weak, average, good;
- a row that is partly filled must carry its key field (qualification, course, employer, language, contact name).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from app import form_engine

TEMPLATE_PATH = Path(__file__).resolve().parent / "templates" / "forms" / "job_application.docx"

MARITAL = ("single", "married", "divorced", "widowed")
LEVELS = ("weak", "average", "good")
STATUSES = ("new", "reviewing", "accepted", "rejected")

# section -> (field names in form order, key field, max rows)
SECTIONS = {
    "education": (("qualification", "institution", "year"), "qualification", 4),
    "courses": (("course", "provider", "year"), "course", 4),
    "experience": (("employer", "job_title", "from_date", "to_date", "leaving_reason"), "employer", 5),
    "languages": (("language", "speak", "write", "read"), "language", 4),
    "contacts": (("name", "relation", "phone"), "name", 3),
}
MAX_SKILLS = 3
TEXT_FIELDS = ("first_name", "father_name", "marital_status", "religion", "permanent_address",
               "mobile", "work_phone", "home_phone", "email", "position_applied", "start_date")
REQUIRED = ("first_name", "father_name", "mobile")
MAX_TEXT = 200
MAX_ADDRESS = 400
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_PHONE = re.compile(r"^[0-9+\-() ]{5,30}$")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_FILENAME_UNSAFE = re.compile(r'[/\\:*?"<>|\r\n]')
LABELS_AR = {
    "first_name": "الاسم الأول", "father_name": "اسم الأب", "mobile": "الجوال",
    "work_phone": "هاتف العمل", "home_phone": "هاتف المنزل", "email": "البريد الإلكتروني",
    "marital_status": "الحالة الاجتماعية", "religion": "الديانة", "permanent_address": "العنوان الدائم",
    "position_applied": "الوظيفة المتقدم لها", "start_date": "التاريخ المتاح لبدء العمل",
    "qualification": "المؤهل", "course": "الدورة", "employer": "جهة العمل", "language": "اللغة",
    "name": "الاسم", "speak": "التحدث", "write": "الكتابة", "read": "القراءة",
}


class ApplicationDataError(ValueError):
    """The application data is incomplete or invalid. The message is Arabic and safe to show."""


@dataclass(frozen=True)
class ApplicationData:
    first_name: str
    father_name: str
    mobile: str
    marital_status: str = ""
    religion: str = ""
    permanent_address: str = ""
    work_phone: str = ""
    home_phone: str = ""
    email: str = ""
    position_applied: str = ""
    start_date: str = ""
    education: tuple = field(default_factory=tuple)
    courses: tuple = field(default_factory=tuple)
    experience: tuple = field(default_factory=tuple)
    skills: tuple = field(default_factory=tuple)
    languages: tuple = field(default_factory=tuple)
    contacts: tuple = field(default_factory=tuple)

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.father_name}".strip()


def _clean(value, limit: int, label: str) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ApplicationDataError(f"قيمة «{label}» يجب أن تكون نصًا.")
    text = value.strip()
    if _CONTROL.search(text):
        raise ApplicationDataError(f"«{label}» يحتوي على رموز غير مسموحة.")
    if len(text) > limit:
        raise ApplicationDataError(f"«{label}» أطول من الحد المسموح ({limit} حرفًا).")
    return text


def _phone(value: str, label: str) -> str:
    if value and not _PHONE.match(value):
        raise ApplicationDataError(f"«{label}» يجب أن يحتوي أرقامًا فقط (يُسمح بـ + - ( ) ومسافة).")
    return value


def _rows(name: str, raw) -> tuple:
    fields, key, limit = SECTIONS[name]
    if raw is None:
        return ()
    if not isinstance(raw, (list, tuple)):
        raise ApplicationDataError("بيانات الجدول غير صالحة.")
    rows = []
    for item in raw:
        if not isinstance(item, dict) or set(item) - set(fields):
            raise ApplicationDataError("بيانات الجدول غير صالحة.")
        row = {f: _clean(item.get(f), MAX_TEXT, LABELS_AR.get(f, f)) for f in fields}
        if not any(row.values()):
            continue  # an untouched blank row is dropped
        if not row[key]:
            raise ApplicationDataError(f"صف ناقص في جدول {name}: «{LABELS_AR.get(key, key)}» مطلوب.")
        if name == "languages":
            for level in ("speak", "write", "read"):
                if row[level] not in LEVELS + ("",):
                    raise ApplicationDataError("مستوى اللغة يجب أن يكون ضعيف أو متوسط أو جيد.")
        if name == "contacts":
            _phone(row["phone"], "هاتف الشخص")
        rows.append(row)
    if len(rows) > limit:
        raise ApplicationDataError(f"عدد صفوف جدول {name} أكبر من الحد ({limit}).")
    return tuple(tuple(r[f] for f in fields) for r in rows)


def validate(raw: dict) -> ApplicationData:
    """Turn a plain dict (form or stored JSON) into validated ApplicationData."""
    if not isinstance(raw, dict):
        raise ApplicationDataError("بيانات الطلب غير صالحة.")
    allowed = set(TEXT_FIELDS) | set(SECTIONS) | {"skills"}
    if set(raw) - allowed:
        raise ApplicationDataError("حقول غير معروفة في الطلب.")
    text = {}
    for name in TEXT_FIELDS:
        limit = MAX_ADDRESS if name == "permanent_address" else MAX_TEXT
        text[name] = _clean(raw.get(name), limit, LABELS_AR[name])
    missing = [LABELS_AR[n] for n in REQUIRED if not text[n]]
    if missing:
        raise ApplicationDataError("بيانات ناقصة: " + "، ".join(missing))
    if text["marital_status"] not in MARITAL + ("",):
        raise ApplicationDataError("الحالة الاجتماعية غير صالحة.")
    for name, label in (("mobile", "الجوال"), ("work_phone", "هاتف العمل"), ("home_phone", "هاتف المنزل")):
        _phone(text[name], label)
    if text["email"] and not _EMAIL.match(text["email"]):
        raise ApplicationDataError("البريد الإلكتروني غير صالح.")
    skills_raw = raw.get("skills") or []
    if not isinstance(skills_raw, (list, tuple)):
        raise ApplicationDataError("المهارات غير صالحة.")
    skills = tuple(s for s in (_clean(v, MAX_TEXT, "المهارة") for v in skills_raw) if s)
    if len(skills) > MAX_SKILLS:
        raise ApplicationDataError(f"المهارات لا تزيد عن {MAX_SKILLS}.")
    return ApplicationData(**text, skills=skills, **{n: _rows(n, raw.get(n)) for n in SECTIONS})


def to_storage(data: ApplicationData) -> dict:
    """JSON-safe dict, rows as lists of strings in field order. validate(from_storage(x)) is the identity."""
    out = {n: getattr(data, n) for n in TEXT_FIELDS}
    out["skills"] = list(data.skills)
    for name in SECTIONS:
        out[name] = [list(r) for r in getattr(data, name)]
    return out


def from_storage(stored: dict) -> ApplicationData:
    if not isinstance(stored, dict):
        raise ApplicationDataError("بيانات الطلب المخزنة غير صالحة.")
    raw = dict(stored)
    for name, (fields, _key, _limit) in SECTIONS.items():
        raw[name] = [dict(zip(fields, r)) for r in stored.get(name, [])]
    return validate(raw)


def from_form(form) -> ApplicationData:
    """Build from a Starlette-style form (getlist/get). Repeated fields are `<section>_<field>` lists."""
    raw = {n: form.get(n, "") for n in TEXT_FIELDS}
    raw["skills"] = [v for v in form.getlist("skills")]
    for name, (fields, _key, limit) in SECTIONS.items():
        columns = {f: form.getlist(f"{name}_{f}") for f in fields}
        count = max((len(c) for c in columns.values()), default=0)
        if count > limit + 4:
            raise ApplicationDataError("عدد الصفوف المرسلة أكبر من المسموح.")
        raw[name] = [{f: (columns[f][i] if i < len(columns[f]) else "") for f in fields} for i in range(count)]
    return validate(raw)


PRINT_LABELS = {
    "single": "أعزب / Single", "married": "متزوج / Married", "divorced": "مطلق / Divorced", "widowed": "أرمل / Widowed",
    "weak": "ضعيف / Weak", "average": "متوسط / Average", "good": "جيد / Good",
}


def placeholder_values(data: ApplicationData) -> dict[str, str]:
    """Every placeholder of the Word template, with empty strings for unused rows."""
    values = {n: getattr(data, n) for n in TEXT_FIELDS}
    values["marital_status"] = PRINT_LABELS.get(data.marital_status, "")
    values["full_name"] = data.full_name
    for i in range(MAX_SKILLS):
        values[f"skill_{i + 1}"] = data.skills[i] if i < len(data.skills) else ""
    for name, (fields, _key, limit) in SECTIONS.items():
        rows = getattr(data, name)
        for i in range(limit):
            for j, f in enumerate(fields):
                values[f"{name}_{i + 1}_{f}"] = PRINT_LABELS.get(rows[i][j], rows[i][j]) if i < len(rows) else ""
    return values


def expected_placeholders() -> set[str]:
    return set(placeholder_values(ApplicationData("a", "b", "11111")))


def render_docx(data: ApplicationData, template_path: Path = TEMPLATE_PATH) -> bytes:
    return form_engine.fill_template(Path(template_path).read_bytes(), placeholder_values(data))


def render_blank_docx(template_path: Path = TEMPLATE_PATH) -> bytes:
    """The same Word form with every field empty, to print and fill in by hand (Mo, WhatsApp 2026-11-29 00:20)."""
    blanks = {key: "" for key in expected_placeholders()}
    return form_engine.fill_template(Path(template_path).read_bytes(), blanks)


def filename(data: ApplicationData) -> str:
    name = _FILENAME_UNSAFE.sub("-", data.full_name) or "متقدم"
    return f"استمارة توظيف - {name}.docx"


BLANK_FILENAME = "استمارة توظيف - نموذج فارغ.docx"


def dummy_data() -> ApplicationData:
    """Obviously fake sample for tests and mockups. Never real data."""
    return validate({
        "first_name": "متقدم", "father_name": "تجريبي", "mobile": "0000000000", "marital_status": "single",
        "religion": "تجريبي", "permanent_address": "عنوان تجريبي", "email": "test@example.invalid",
        "education": [{"qualification": "مؤهل تجريبي", "institution": "جهة تجريبية", "year": "2000"}],
        "courses": [{"course": "دورة تجريبية", "provider": "جهة تجريبية", "year": "2001"}],
        "experience": [{"employer": "شركة تجريبية", "job_title": "وظيفة تجريبية", "from_date": "2001-01",
                        "to_date": "2002-01", "leaving_reason": "تجريبي"}],
        "skills": ["مهارة 1", "مهارة 2", "مهارة 3"],
        "languages": [{"language": "لغة تجريبية", "speak": "good", "write": "average", "read": "weak"}],
        "contacts": [{"name": "شخص تجريبي", "relation": "قريب", "phone": "0000000000"}],
    })


__all__ = ["ApplicationData", "ApplicationDataError", "validate", "from_form", "from_storage", "to_storage",
           "render_docx", "filename", "placeholder_values", "expected_placeholders", "dummy_data"]
