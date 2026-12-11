"""Which department is Security: the stored department id first, the name only as a fallback.

Mo's decision (9 Dec 2026, D-O1): match the security department by its stable id, with the name kept as a
fallback. The roster, the monthly coverage check, the two three-way adapters and the alias loader each looked the
literal name "Security" up, so renaming the department silently took all of them out - the roster refused with
security_department_not_configured while the guards were still standing there.

The id is remembered the first time the department resolves, so the stable match exists without anyone configuring it,
and a database that never resolves it keeps working exactly as before on the name.
"""
import re
import unicodedata

from sqlalchemy import select

from app.models import Department, SystemSetting

SETTING_KEY = "security_department_id"
# The word itself, in the two languages the app is used in, after the normalisation below. A department named
# "الأمن" was refused as unconfigured (11 Dec 2026), and so was one named "Security Dept" (same day): the roster,
# the coverage check and the adapters all stopped on a database that had a security department all along.
SECURITY_WORDS = ("security", "الامن", "امن")
# The words a hotel adds to say "the department of": they carry no other meaning, so they are dropped before the
# remaining word is compared. Anything else ("Security Guards") leaves the name unmatched on purpose.
DEPARTMENT_QUALIFIERS = ("dept", "department", "section", "division", "اداره", "قسم", "وحده")
_ARABIC_MARKS = re.compile("[\u0617-\u061a\u064b-\u0652\u0670\u06d6-\u06ed]")
_ALEF_FORMS = (("\u0623", "\u0627"), ("\u0625", "\u0627"), ("\u0622", "\u0627"), ("\u0671", "\u0627"),
               ("\u0629", "\u0647"), ("\u0649", "\u064a"))


def _name_words(name) -> list[str]:
    """The name as comparable words: no case, no diacritics, one alef, and punctuation turned into separators."""
    text = unicodedata.normalize("NFKC", str(name or "")).casefold()
    # U+0640 is the tatweel: a filler stretched inside a word («الأمـن»), so it is removed, not turned into a space.
    text = _ARABIC_MARKS.sub("", text).replace("\u0640", "")
    for source, target in _ALEF_FORMS:
        text = text.replace(source, target)
    return [word for word in re.split(r"[^0-9a-z\u0600-\u06ff]+", text) if word]


def is_security_name(name) -> bool:
    """Whether a department name means Security, wherever the word sits inside it.

    "Security", "Security Dept", "Security Department", "Security-Dept", «الأمن», «أمن», «إدارة الأمن» and
    «قسم الأمن» are all the security department; a name that carries another word ("Security Guards") is not, so a
    department nobody confirmed is Security cannot make the roster guard refuse a month.
    """
    words = [word for word in _name_words(name) if word not in DEPARTMENT_QUALIFIERS]
    return len(words) == 1 and words[0] in SECURITY_WORDS


def configured_id(db) -> int | None:
    """The remembered department id, or None when nothing is stored or the stored value is not a number."""
    row = db.get(SystemSetting, SETTING_KEY)
    raw = str(getattr(row, "value", "") or "").strip()
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def remember_security_department(db, department) -> None:
    """Record the department's id so a later rename cannot take it out of the security paths."""
    if department is None:
        return
    if configured_id(db) == department.id:
        return
    row = db.get(SystemSetting, SETTING_KEY)
    if row is None:
        db.add(SystemSetting(key=SETTING_KEY, value=str(department.id),
                             updated_by="security-department-resolver"))
    else:
        row.value = str(department.id)
        row.updated_by = "security-department-resolver"
    db.flush()


def resolve_security_department(db, *, lock: bool = False):
    """The active Security department, by the remembered id first and the name as the fallback."""
    department_id = configured_id(db)
    if department_id is not None:
        query = select(Department).where(Department.id == department_id, Department.active.is_(True))
        department = db.scalar(query.with_for_update() if lock else query)
        if department is not None:
            return department
    # One rule for the name in both places: the lookup asks is_security_name rather than a second SQL comparison, so a
    # name that resolves in one path resolves in the other ("Security Dept" did not, 11 Dec 2026).
    query = select(Department).where(Department.active.is_(True)).order_by(Department.id)
    department = next((row for row in db.scalars(query.with_for_update() if lock else query).all()
                       if is_security_name(row.name)), None)
    if department is not None:
        remember_security_department(db, department)
    return department
