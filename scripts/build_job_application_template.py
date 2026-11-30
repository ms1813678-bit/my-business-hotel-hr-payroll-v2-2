"""Builds app/templates/forms/job_application.docx (stdlib only): the bilingual Personal History Form
(نموذج السيرة الذاتية / Personal History Form) with {{placeholders}} for app.form_engine.

This is the writer's layout from the ledger sections, NOT a copy of Mo's Word file (that file was not available to the
builder). Re-run after changing app/job_application.py:  python scripts/build_job_application_template.py

One A4 page (Mo, 30 Nov 2026: the blank form must print on one sheet): 0.88 cm (500 twip) top/bottom margins,
10 pt text, compact paragraph spacing, at-least row heights, and the personal-information fields laid out as two
label/value pairs per row. Rows use hRule=atLeast (writer default, 30 Nov 2026: never lose entered text): long text
grows its row instead of being clipped, so the blank form and normal filled forms stay on one page while a very long
entry may flow to a second. estimated_height_twips() sums the same minimum-height constants so a test can pin the fit.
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
PERSONAL = [("first_name", "الاسم الأول / First name"), ("father_name", "اسم الأب / Father's name"),
            ("marital_status", "الحالة الاجتماعية / Marital status"), ("religion", "الديانة / Religion"),
            ("permanent_address", "العنوان الدائم / Permanent address"), ("mobile", "الجوال / Mobile"),
            ("work_phone", "هاتف العمل / Work phone"), ("home_phone", "هاتف المنزل / Home phone"),
            ("email", "البريد الإلكتروني / Email"),
            ("position_applied", "الوظيفة المتقدم لها / Position applied for"),
            ("start_date", "التاريخ المتاح لبدء العمل / Available start date")]

# One-page budget (twips): A4 is 16838 high; 1 cm (567) top and bottom margins.
PAGE_H, MARGIN_V = 16838, 500
CONTENT_H = PAGE_H - 2 * MARGIN_V
LOGO_H = 737            # scripts.docx_logo HEIGHT_EMU (468000 EMU) / 635 EMU per twip, rounded up
TITLE_H, PARA_H = 320, 260   # title line 280 + after 40; section lines 220 + after 40
ROW_H, HEAD_ROW_H = 330, 280  # minimum row heights, hRule=atLeast (5.8 mm value rows: writable by hand)
PERSONAL_ROW_H = 480           # personal rows: two-line bilingual label (2 x 220) plus padding
HEAD_TALL = {"experience": 440}  # 5 narrow columns: two-line bilingual column headers need more height
TRAILING_PARA_H = 240        # Word appends an empty paragraph after the last table


def estimated_height_twips() -> int:
    """The fixed vertical cost of the whole form, from the constants the builder actually emits."""
    personal_rows = -(-len(PERSONAL) // 2)  # two label/value pairs per row
    total = LOGO_H + TITLE_H + 2 * PARA_H + TRAILING_PARA_H  # logo, doc title, name line, section title
    total += personal_rows * PERSONAL_ROW_H
    for name, (_fields, _key, limit) in SECTIONS.items():
        total += HEAD_TALL.get(name, HEAD_ROW_H) + limit * ROW_H
        if name == "experience":
            total += PARA_H + MAX_SKILLS * ROW_H  # the skills block follows experience
    return total


def run(text, bold=False, size=20):
    bold_tag = "<w:b/>" if bold else ""
    return f'<w:r><w:rPr>{bold_tag}<w:sz w:val="{size}"/><w:rtl/></w:rPr><w:t xml:space="preserve">{escape(text)}</w:t></w:r>'


def para(text, bold=False, size=20, line=220, after=40):
    ppr = f'<w:pPr><w:bidi/><w:spacing w:before="0" w:after="{after}" w:line="{line}" w:lineRule="exact"/></w:pPr>'
    return f"<w:p>{ppr}{run(text, bold, size)}</w:p>"


def cell(text, bold=False):
    ppr = '<w:pPr><w:bidi/><w:spacing w:before="0" w:after="0" w:line="220" w:lineRule="exact"/></w:pPr>'
    borders = ('<w:tcPr><w:tcBorders><w:top w:val="single" w:sz="4"/><w:left w:val="single" w:sz="4"/>'
               '<w:bottom w:val="single" w:sz="4"/><w:right w:val="single" w:sz="4"/></w:tcBorders></w:tcPr>')
    return f"<w:tc>{borders}<w:p>{ppr}{run(text, bold)}</w:p></w:tc>"


def table(rows):
    body = ""
    for height, r in rows:
        body += f'<w:tr><w:trPr><w:trHeight w:val="{height}" w:hRule="atLeast"/></w:trPr>' + \
            "".join(cell(t, b) for t, b in r) + "</w:tr>"
    return f'<w:tbl><w:tblPr><w:tblW w:w="5000" w:type="pct"/><w:bidiVisual/></w:tblPr>{body}</w:tbl>'


def build():
    parts = [para("نموذج السيرة الذاتية / Personal History Form", True, 24, 280, 40),
             # exact one-line pitch (220): a very long name wraps to extra lines, each still one pitch tall
             para("{{full_name}}", True, 20, 220, 40)]
    personal_rows = []
    for i in range(0, len(PERSONAL), 2):
        row = []
        for key, label in PERSONAL[i:i + 2]:
            row.append((label, True))
            row.append(("{{%s}}" % key, False))
        if len(row) == 2:  # an odd tail field still gets its (empty) second pair
            row += [("", False), ("", False)]
        personal_rows.append((PERSONAL_ROW_H, row))
    parts.append(para("المعلومات الشخصية / Personal information", True, 22))
    parts.append(table(personal_rows))
    for name, (fields, _key, limit) in SECTIONS.items():
        parts.append(para(TITLES[name], True, 22))
        rows = [(HEAD_TALL.get(name, HEAD_ROW_H), [(HEAD[f], True) for f in fields])]
        rows += [(ROW_H, [("{{%s_%d_%s}}" % (name, i + 1, f), False) for f in fields]) for i in range(limit)]
        parts.append(table(rows))
        if name == "experience":
            parts.append(para("المهارات / Skills", True, 22))
            parts.append(table([(ROW_H, [("{{skill_%d}}" % (i + 1), False)]) for i in range(MAX_SKILLS)]))
    doc = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {NS}><w:body>{"".join(parts)}'
           f'<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
           f'<w:pgMar w:top="{MARGIN_V}" w:right="720" w:bottom="{MARGIN_V}" w:left="720"/></w:sectPr>'
           '</w:body></w:document>')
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
