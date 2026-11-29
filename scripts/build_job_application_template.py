"""Builds app/templates/forms/job_application.docx (stdlib only): the bilingual Personal History Form
(نموذج السيرة الذاتية / Personal History Form) with {{placeholders}} for app.form_engine.

This is the writer's layout from the ledger sections, NOT a copy of Mo's Word file (that file was not available to the
builder). Re-run after changing app/job_application.py:  python scripts/build_job_application_template.py
"""
import sys
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app.job_application import SECTIONS, MAX_SKILLS  # noqa: E402

OUT = ROOT / "app" / "templates" / "forms" / "job_application.docx"
NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
HEAD = {
    "qualification": "المؤهل / Qualification", "institution": "الجهة / Institution", "year": "السنة / Year",
    "course": "الدورة / Course", "provider": "الجهة / Provider",
    "employer": "جهة العمل / Employer", "job_title": "الوظيفة / Job title", "from_date": "من / From",
    "to_date": "إلى / To", "leaving_reason": "سبب الترك / Reason for leaving",
    "language": "اللغة / Language", "speak": "تحدث / Speak", "write": "كتابة / Write", "read": "قراءة / Read",
    "name": "الاسم / Name", "relation": "صلة القرابة / Relation", "phone": "الهاتف / Phone",
}
TITLES = {
    "education": "المؤهلات العلمية / Education", "courses": "الدورات التدريبية / Training courses",
    "experience": "الخبرة العملية / Work experience", "languages": "اللغات / Languages",
    "contacts": "الأشخاص للاتصال عند الضرورة / Emergency contacts",
}


def run(text, bold=False):
    props = "<w:rPr>%s<w:rtl/></w:rPr>" % ("<w:b/>" if bold else "")
    return f'<w:r>{props}<w:t xml:space="preserve">{escape(text)}</w:t></w:r>'


def para(text, bold=False):
    return f'<w:p><w:pPr><w:bidi/></w:pPr>{run(text, bold)}</w:p>'


def cell(text, bold=False):
    return f'<w:tc><w:tcPr><w:tcBorders><w:top w:val="single" w:sz="4"/><w:left w:val="single" w:sz="4"/><w:bottom w:val="single" w:sz="4"/><w:right w:val="single" w:sz="4"/></w:tcBorders></w:tcPr>{para(text, bold)}</w:tc>'


def table(rows):
    body = "".join("<w:tr>" + "".join(cell(t, b) for t, b in r) + "</w:tr>" for r in rows)
    return f'<w:tbl><w:tblPr><w:tblW w:w="5000" w:type="pct"/><w:bidiVisual/></w:tblPr>{body}</w:tbl>'


def build():
    parts = [para("نموذج السيرة الذاتية / Personal History Form", True), para("{{full_name}}", True)]
    personal = [("first_name", "الاسم الأول / First name"), ("father_name", "اسم الأب / Father's name"),
                ("marital_status", "الحالة الاجتماعية / Marital status"), ("religion", "الديانة / Religion"),
                ("permanent_address", "العنوان الدائم / Permanent address"), ("mobile", "الجوال / Mobile"),
                ("work_phone", "هاتف العمل / Work phone"), ("home_phone", "هاتف المنزل / Home phone"),
                ("email", "البريد الإلكتروني / Email")]
    parts.append(para("المعلومات الشخصية / Personal information", True))
    parts.append(table([[(label, True), ("{{%s}}" % key, False)] for key, label in personal]))
    for name, (fields, _key, limit) in SECTIONS.items():
        parts.append(para(TITLES[name], True))
        rows = [[(HEAD[f], True) for f in fields]]
        rows += [[("{{%s_%d_%s}}" % (name, i + 1, f), False) for f in fields] for i in range(limit)]
        parts.append(table(rows))
        if name == "experience":
            parts.append(para("المهارات / Skills", True))
            parts.append(table([[("{{skill_%d}}" % (i + 1), False)] for i in range(MAX_SKILLS)]))
    doc = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {NS}><w:body>{"".join(parts)}<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="720" w:right="720" w:bottom="720" w:left="720"/></w:sectPr></w:body></w:document>'
    types = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>'
    rels = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>'
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in (("[Content_Types].xml", types), ("_rels/.rels", rels), ("word/document.xml", doc)):
            info = zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0))  # fixed time: the build is reproducible
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, data)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scripts.docx_logo import add_application_logo  # the form carries the transparent logo
    add_application_logo(OUT)


if __name__ == "__main__":
    build()
