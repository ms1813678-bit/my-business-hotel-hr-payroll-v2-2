"""Printable blank job application form (item 11): one A4 page, print only.

Generates an empty .docx the applicant fills in by hand. It is NOT connected
to the system: no data entry, no stored applicant data, no validation, no
required fields, no role rules. Standard library only, no database and no
web framework. The form is printed in ONE language (ar, en or zh), never a
mix; the hotel name line is English in all three, as the owner asked.

PROVISIONAL FIELD LIST: the owner's blank Word form could not be read, so the
fields below are an assumed standard hotel application. When the real form
is read, only ``SECTIONS`` changes.
"""
from __future__ import annotations

import struct
import zipfile
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

LANGUAGES = ("ar", "en", "zh")

@dataclass(frozen=True)
class Field:
    label: dict[str, str]
    choices: tuple[str, ...] = ()  # printed as check boxes, labels in CHOICE_LABELS


@dataclass(frozen=True)
class Table:
    """A block of empty write-in rows under column headings."""
    columns: tuple[Field, ...]
    rows: int


@dataclass(frozen=True)
class Section:
    number: int
    key: str
    title: dict[str, str]
    fields: tuple[Field, ...] = ()
    tables: tuple[Table, ...] = ()


def _f(ar, en, zh, choices=()):
    return Field({"ar": ar, "en": en, "zh": zh}, tuple(choices))


CHOICE_LABELS = {
    "male": {"ar": "ذكر", "en": "Male", "zh": "男"},
    "female": {"ar": "أنثى", "en": "Female", "zh": "女"},
    "single": {"ar": "أعزب", "en": "Single", "zh": "未婚"},
    "married": {"ar": "متزوج", "en": "Married", "zh": "已婚"},
    "other": {"ar": "أخرى", "en": "Other", "zh": "其他"},
    "egyptian": {"ar": "مصري", "en": "Egyptian", "zh": "埃及籍"},
    "foreign": {"ar": "أجنبي", "en": "Foreign", "zh": "外籍"},
    "completed": {"ar": "أدّى الخدمة", "en": "Completed", "zh": "已服役"},
    "exempt": {"ar": "معفى", "en": "Exempt", "zh": "免服"},
    "postponed": {"ar": "مؤجل", "en": "Postponed", "zh": "缓服"},
    "not_applicable": {"ar": "لا ينطبق", "en": "Not applicable", "zh": "不适用"},
}

SECTIONS = (
    Section(1, "personal", {"ar": "البيانات الشخصية", "en": "Personal details", "zh": "个人信息"}, fields=(
        _f("الاسم بالعربية", "Name in Arabic", "阿拉伯文姓名"),
        _f("الاسم بالإنجليزية", "Name in English", "英文姓名"),
        _f("تاريخ الميلاد", "Date of birth", "出生日期"),
        _f("الجنسية", "Nationality", "国籍", ("egyptian", "foreign")),
        _f("الرقم القومي / رقم جواز السفر", "National ID / passport no.", "身份证 / 护照号码"),
        _f("النوع", "Gender", "性别", ("male", "female")),
        _f("الحالة الاجتماعية", "Marital status", "婚姻状况", ("single", "married", "other")),
        _f("الموقف من التجنيد", "Military service", "兵役情况", ("completed", "exempt", "postponed", "not_applicable")),
        _f("الهاتف", "Phone", "电话"),
        _f("البريد الإلكتروني", "Email", "电子邮箱"),
        _f("العنوان", "Address", "地址"),
    )),
    Section(2, "position", {"ar": "الوظيفة والمؤهل", "en": "Position and education", "zh": "应聘职位与学历"}, fields=(
        _f("الوظيفة المطلوبة", "Position applied for", "应聘职位"),
        _f("القسم", "Department", "部门"),
        _f("الراتب المتوقع", "Expected salary", "期望薪资"),
        _f("تاريخ إمكانية البدء", "Available from", "可到岗日期"),
        _f("المؤهل الدراسي", "Qualification", "学历"),
        _f("الجامعة / المعهد", "University / institute", "毕业院校"),
        _f("سنة التخرج", "Graduation year", "毕业年份"),
        _f("اللغات", "Languages", "语言能力"),
        _f("المهارات", "Skills", "技能"),
    )),
    Section(3, "experience", {"ar": "الخبرات السابقة", "en": "Previous experience", "zh": "工作经历"}, tables=(
        Table((
            _f("جهة العمل", "Employer", "工作单位"),
            _f("المسمى الوظيفي", "Job title", "职位"),
            _f("من", "From", "起始"),
            _f("إلى", "To", "截止"),
            _f("الراتب السابق", "Previous salary", "上一份薪资"),
            _f("سبب ترك العمل", "Reason for leaving", "离职原因"),
        ), rows=4),
    )),
    Section(4, "references", {"ar": "المراجع وجهة الطوارئ", "en": "References and emergency contact", "zh": "推荐人与紧急联系人"}, tables=(
        Table((
            _f("الاسم", "Name", "姓名"),
            _f("الصلة", "Relation", "关系"),
            _f("الهاتف", "Phone", "电话"),
        ), rows=2),
    ), fields=(
        _f("اسم جهة اتصال الطوارئ", "Emergency contact name", "紧急联系人姓名"),
        _f("صلة القرابة", "Relationship", "与本人关系"),
        _f("هاتف الطوارئ", "Emergency phone", "紧急联系电话"),
    )),
)


def label(item, language: str) -> str:
    return item.label[language]


LOGO_PATH = Path(__file__).resolve().parent / "static" / "hotel-logo-print-approved.png"
BRAND = "M.Y. Business Hotel"
TITLES = {"ar": "استمارة طلب توظيف", "en": "Job Application Form", "zh": "求职申请表"}
SIGN = {
    "ar": ("توقيع المتقدم", "التاريخ"),
    "en": ("Applicant signature", "Date"),
    "zh": ("申请人签名", "日期"),
}
# Page: A4, 1 cm margins. Content width in twips (A4 11906 - 2*567).
PAGE_W, PAGE_H, MARGIN = 11906, 16838, 567
CONTENT_W = PAGE_W - 2 * MARGIN
FONT_PT = 9  # label size in points
LABEL_FILL = "FAF3E3"
GOLD = "A8791F"
SECTION_FILL = "10213A"
ROW_H = 580  # twips, enough to write one line by hand

_NS = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
       'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
       'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
       'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
       'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture"')


def _run(text: str, language: str, *, bold=False, size=FONT_PT, color: str | None = None) -> str:
    rtl = "<w:rtl/>" if language == "ar" else ""
    fonts = ('<w:rFonts w:ascii="Segoe UI" w:hAnsi="Segoe UI" w:cs="Tahoma" '
             'w:eastAsia="Microsoft YaHei"/>')
    b = "<w:b/><w:bCs/>" if bold else ""
    c = f'<w:color w:val="{color}"/>' if color else ""
    sz = f'<w:sz w:val="{size * 2}"/><w:szCs w:val="{size * 2}"/>'
    return f'<w:r><w:rPr>{fonts}{b}{c}{sz}{rtl}</w:rPr><w:t xml:space="preserve">{escape(text)}</w:t></w:r>'


def _para(inner: str, language: str, *, align: str | None = None, after=0) -> str:
    bidi = "<w:bidi/>" if language == "ar" else ""
    if align is None:
        align = "left" if language != "ar" else "left"  # bidi flips "left" to the start edge
    return (f'<w:p><w:pPr>{bidi}<w:spacing w:before="0" w:after="{after}" w:line="240" w:lineRule="auto"/>'
            f'<w:jc w:val="{align}"/></w:pPr>{inner}</w:p>')


def _cell(width: int, content: str, *, fill: str | None = None, span: int = 1, valign="center") -> str:
    shade = f'<w:shd w:val="clear" w:color="auto" w:fill="{fill}"/>' if fill else ""
    gs = f'<w:gridSpan w:val="{span}"/>' if span > 1 else ""
    return (f'<w:tc><w:tcPr><w:tcW w:w="{width}" w:type="dxa"/>{gs}{shade}'
            f'<w:tcMar><w:left w:w="70" w:type="dxa"/><w:right w:w="70" w:type="dxa"/></w:tcMar>'
            f'<w:vAlign w:val="{valign}"/></w:tcPr>{content}</w:tc>')


def _row(cells: str, height=ROW_H) -> str:
    return f'<w:tr><w:trPr><w:cantSplit/><w:trHeight w:val="{height}" w:hRule="atLeast"/></w:trPr>{cells}</w:tr>'


def _table(rows: str, widths: list[int], language: str) -> str:
    grid = "".join(f'<w:gridCol w:w="{w}"/>' for w in widths)
    border = f'w:val="single" w:sz="4" w:space="0" w:color="{GOLD}"'
    bidi = "<w:bidiVisual/>" if language == "ar" else ""
    return (f'<w:tbl><w:tblPr><w:tblW w:w="{sum(widths)}" w:type="dxa"/>{bidi}<w:tblLayout w:type="fixed"/>'
            f'<w:tblBorders><w:top {border}/><w:left {border}/><w:bottom {border}/><w:right {border}/>'
            f'<w:insideH {border}/><w:insideV {border}/></w:tblBorders></w:tblPr>'
            f'<w:tblGrid>{grid}</w:tblGrid>{rows}</w:tbl>')


def _gap(language: str, size_twips=60) -> str:
    return (f'<w:p><w:pPr><w:spacing w:before="0" w:after="0" w:line="{size_twips}" w:lineRule="exact"/>'
            f'</w:pPr></w:p>')


def _choice_text(field, language: str) -> str:
    return "   ".join(f"\u2610 {CHOICE_LABELS[c][language]}" for c in field.choices)


def _png_size(data: bytes) -> tuple[int, int]:
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("logo is not a PNG")
    # A file cut after its signature carries no header: unpacking past its end raised struct.error, which is not a
    # refusal the screen knows, so the upload answered 500 instead of saying the logo is not a usable PNG
    # (review D20, 16 Dec 2026).
    if len(data) < 24:
        raise ValueError("logo is not a PNG")
    width, height = struct.unpack(">II", data[16:24])
    if not width or not height:
        raise ValueError("logo is not a PNG")
    return width, height


def _logo_xml(rid: str, size_emu: int) -> str:
    return (f'<w:r><w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0"><wp:extent cx="{size_emu}" cy="{size_emu}"/>'
            f'<wp:docPr id="1" name="logo" descr="Hotel logo"/><a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
            f'<pic:pic><pic:nvPicPr><pic:cNvPr id="0" name="logo.png"/><pic:cNvPicPr/></pic:nvPicPr>'
            f'<pic:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
            f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{size_emu}" cy="{size_emu}"/></a:xfrm>'
            f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing></w:r>')


def _table_plain(rows: str, widths: list[int], language: str) -> str:
    """Table with no borders (used for the letterhead)."""
    grid = "".join(f'<w:gridCol w:w="{w}"/>' for w in widths)
    bidi = "<w:bidiVisual/>" if language == "ar" else ""
    return (f'<w:tbl><w:tblPr><w:tblW w:w="{sum(widths)}" w:type="dxa"/>{bidi}<w:tblLayout w:type="fixed"/>'
            f'</w:tblPr><w:tblGrid>{grid}</w:tblGrid>{rows}</w:tbl>')


def _name_block(language: str) -> str:
    return (_para(_run(BRAND, "en", bold=True, size=17, color=SECTION_FILL), "en", align="center")
            + _para(_run(TITLES[language], language, bold=True, size=13, color=GOLD), language, align="center"))


def _header(language: str, logo: bool) -> str:
    """Letterhead: logo at the start edge (right in Arabic), hotel name and title
    centred beside it. No borders and no bar under the logo."""
    logo_p = _para(_logo_xml("rIdLogo", 600000), language, align="center") if logo else _para("", language)
    rest = CONTENT_W - 1100
    return _table_plain(_row(_cell(1100, logo_p) + _cell(rest, _name_block(language)), height=1000), [1100, rest], language)


def _section_bar(number: int, title: str, language: str) -> str:
    inner = _para(_run(f"{number}. {title}", language, bold=True, size=10, color="FFFFFF"), language)
    return _table(_row(_cell(CONTENT_W, inner, fill=SECTION_FILL), height=290), [CONTENT_W], language)


def _field_grid(fields, language: str) -> str:
    """Pairs of (label, empty value) per row: two fields per row."""
    lw = 1800
    vw = (CONTENT_W - 2 * lw) // 2
    widths = [lw, vw, lw, CONTENT_W - 2 * lw - vw]
    rows = []
    for i in range(0, len(fields), 2):
        pair = fields[i:i + 2]
        cells = ""
        for field in pair:
            lab = _para(_run(label(field, language), language, bold=True), language)
            val = _para(_run(_choice_text(field, language), language, size=8) if field.choices else "", language)
            cells += _cell(lw, lab, fill=LABEL_FILL)
            cells += _cell(vw, val)
        if len(pair) == 1:
            cells += _cell(lw, _para("", language), fill=LABEL_FILL) + _cell(widths[3], _para("", language))
        rows.append(_row(cells))
    return _table("".join(rows), widths, language)


def _repeat_table(table, language: str) -> str:
    n = len(table.columns)
    widths = [CONTENT_W // n] * n
    widths[-1] = CONTENT_W - sum(widths[:-1])
    head = _row("".join(_cell(w, _para(_run(label(c, language), language, bold=True), language), fill=LABEL_FILL)
                        for w, c in zip(widths, table.columns)), height=270)
    body = "".join(_row("".join(_cell(w, _para("", language)) for w in widths)) for _ in range(table.rows))
    return _table(head + body, widths, language)


def _signature(language: str) -> str:
    who, when = SIGN[language]
    half = CONTENT_W // 2
    cells = (_cell(half, _para(_run(who + ": ", language, bold=True), language), valign="bottom")
             + _cell(CONTENT_W - half, _para(_run(when + ": ", language, bold=True), language), valign="bottom"))
    return _table(_row(cells, height=520), [half, CONTENT_W - half], language)


def build_blank_form(language: str = "ar", *, logo_path: Path | None = LOGO_PATH) -> bytes:
    if language not in LANGUAGES:
        raise ValueError(f"unsupported language: {language}")
    logo_bytes = b""
    path = Path(logo_path) if logo_path else None
    if path and path.is_file():
        logo_bytes = path.read_bytes()
        _png_size(logo_bytes)
    body = [_header(language, bool(logo_bytes))]
    for section in SECTIONS:
        body.append(_gap(language))
        body.append(_section_bar(section.number, label_of(section, language), language))
        if section.fields and section.key != "references":
            body.append(_field_grid(section.fields, language))
        for table in section.tables:
            body.append(_repeat_table(table, language))
        if section.key == "references":
            body.append(_field_grid(section.fields, language))
    body.append(_gap(language, 80))
    body.append(_signature(language))
    sect = (f'<w:sectPr><w:pgSz w:w="{PAGE_W}" w:h="{PAGE_H}"/>'
            f'<w:pgMar w:top="{MARGIN}" w:right="{MARGIN}" w:bottom="{MARGIN}" w:left="{MARGIN}" '
            f'w:header="0" w:footer="0" w:gutter="0"/></w:sectPr>')
    document = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {_NS}><w:body>'
                + "".join(body) + _gap(language, 20) + sect
                + "</w:body></w:document>")
    content_types = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                     '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                     '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                     '<Default Extension="xml" ContentType="application/xml"/>'
                     '<Default Extension="png" ContentType="image/png"/>'
                     '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
                     '</Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
            '</Relationships>')
    doc_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                + ('<Relationship Id="rIdLogo" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/logo.png"/>' if logo_bytes else "")
                + '</Relationships>')
    out = BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", content_types)
        z.writestr("_rels/.rels", rels)
        z.writestr("word/document.xml", document)
        z.writestr("word/_rels/document.xml.rels", doc_rels)
        if logo_bytes:
            z.writestr("word/media/logo.png", logo_bytes)
    return out.getvalue()


def label_of(section, language: str) -> str:
    return section.title[language]


def blank_form_filename(language: str = "ar") -> str:
    return f"Job_Application_Form_{language}.docx"
