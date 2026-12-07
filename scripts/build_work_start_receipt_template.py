"""Builds app/templates/forms/work_start_receipt.docx (stdlib only): the work-start receipt (استلام عمل),
one sheet with the Arabic block and then the Chinese block under one letterhead and one transparent hotel logo
(Mo's one-sheet decision, 5 Dec 2026).

LABELLED DEFAULT: the wording is lane E's PROVISIONAL receipt text (app/forms_print.py receipt_sheets), not
text from the owner's sample. The builder takes every word from receipt_sheets, so this Word file and the print
page cannot drift apart. When Mo supplies his own wording, change receipt_sheets and re-run:
    python scripts/build_work_start_receipt_template.py
The build is reproducible (fixed zip timestamps). tests/test_g8f_receipt_docx.py checks the committed file.
"""
import sys
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app.forms_print import receipt_sheets  # noqa: E402
from app.forms_receipt import WorkStartReceiptData  # noqa: E402

OUT = ROOT / "app" / "templates" / "forms" / "work_start_receipt.docx"
LOGO = ROOT / "app" / "static" / "hotel-logo-transparent.png"
LOGO_HEIGHT_EMU = 720000  # 2 cm; each sheet is far from full, so two pages stay two pages
REL_ID = "rIdHotelLogo"
NS = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
      'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
      'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
      'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
      'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture"')
PLACEHOLDERS = WorkStartReceiptData(
    "{{date}}", "{{employee_name}}", "{{job_title}}", "{{national_id}}", "{{start_date}}",
    "{{employee_name_latin}}", "{{job_title_zh}}")
DOTS = "." * 40


def _size(png: bytes):
    return int.from_bytes(png[16:20], "big"), int.from_bytes(png[20:24], "big")


def run(text, *, rtl, bold=False, size=24):
    props = ('<w:rFonts w:ascii="Arial" w:hAnsi="Arial" w:cs="Arial" w:eastAsia="Microsoft YaHei"/>'
             + ("<w:b/><w:bCs/>" if bold else "") + f'<w:sz w:val="{size}"/><w:szCs w:val="{size}"/>'
             + ("<w:rtl/>" if rtl else ""))
    return f'<w:r><w:rPr>{props}</w:rPr><w:t xml:space="preserve">{escape(text)}</w:t></w:r>'


def para(text, *, rtl, bold=False, size=24, center=False, after=160, before=0):
    ppr = "<w:bidi/>" if rtl else ""
    ppr += f'<w:spacing w:before="{before}" w:after="{after}" w:line="260" w:lineRule="auto"/>'
    ppr += '<w:jc w:val="center"/>' if center else ""
    return f"<w:p><w:pPr>{ppr}</w:pPr>{run(text, rtl=rtl, bold=bold, size=size)}</w:p>"


def logo_run():
    """The one letterhead logo, as a run so it can sit in a table cell beside the hotel name."""
    w, h = _size(LOGO.read_bytes())
    cy = LOGO_HEIGHT_EMU
    cx = round(cy * w / h)
    return (
        '<w:r><w:drawing>'
        f'<wp:inline distT="0" distB="0" distL="0" distR="0"><wp:extent cx="{cx}" cy="{cy}"/>'
        f'<wp:docPr id="9100" name="HotelLogo"/>'
        '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture"><pic:pic>'
        '<pic:nvPicPr><pic:cNvPr id="0" name="hotel-logo-transparent.png"/><pic:cNvPicPr/></pic:nvPicPr>'
        f'<pic:blipFill><a:blip r:embed="{REL_ID}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
        f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic></a:graphicData></a:graphic>'
        "</wp:inline></w:drawing></w:r>")


def header_para(sheet):
    """The logo and the hotel name in one row, the way the approved screen sheet prints its header.

    Main, 6 Dec 2026: the Word files put the logo above the name instead of beside it. One paragraph with the logo
    run followed by the name run keeps them on one line without a table whose widths the word processor re-guesses.
    """
    rtl = sheet.direction == "rtl"
    props = ('<w:rFonts w:ascii="Arial" w:hAnsi="Arial" w:cs="Arial" w:eastAsia="Microsoft YaHei"/>'
             '<w:b/><w:bCs/><w:sz w:val="40"/><w:szCs w:val="40"/>' + ("<w:rtl/>" if rtl else ""))
    # A tab, not spaces: a text run would become part of the hotel-name paragraph's text.
    gap = '<w:r><w:rPr><w:sz w:val="20"/></w:rPr><w:tab/></w:r>'
    name = f'<w:r><w:rPr>{props}</w:rPr><w:t xml:space="preserve">{escape(sheet.hotel)}</w:t></w:r>'
    # The logo stays on the left in both directions, the way the approved screen sheet prints it.
    runs = logo_run() + gap + name
    return ('<w:p><w:pPr><w:spacing w:before="0" w:after="120"/><w:jc w:val="center"/></w:pPr>'
            + runs + '</w:p>')


def sheet_xml(sheet, index):
    """The Arabic block first, then the Chinese block under the same letterhead: one printed page."""
    rtl = sheet.direction == "rtl"
    if index == 0:
        out = [header_para(sheet),
               para(sheet.title, rtl=rtl, bold=True, size=28, center=True, after=240)]
    else:
        out = [para(sheet.title, rtl=rtl, bold=True, size=28, center=True, after=240, before=240)]
    out += [para(f"{label}: {value}", rtl=rtl, after=50) for label, value in sheet.fields]
    out += [para(text, rtl=rtl, after=140) for text in sheet.paragraphs]
    out += [para(f"{label}: {DOTS}", rtl=rtl, after=90) for label in sheet.signatures]
    return "".join(out)


def build(out_path=None):
    out_path = Path(out_path or OUT)
    ar, zh = receipt_sheets(PLACEHOLDERS)
    body = sheet_xml(ar, 0) + sheet_xml(zh, 1)
    doc = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           f'<w:document {NS}><w:body>{body}<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
           '<w:pgMar w:top="1134" w:right="1134" w:bottom="1134" w:left="1134"/></w:sectPr></w:body></w:document>')
    types = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
             '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
             '<Default Extension="xml" ContentType="application/xml"/><Default Extension="png" ContentType="image/png"/>'
             '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
    doc_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                f'<Relationship Id="{REL_ID}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/hotel-logo.png"/></Relationships>')
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in (("[Content_Types].xml", types), ("_rels/.rels", rels), ("word/document.xml", doc),
                           ("word/_rels/document.xml.rels", doc_rels), ("word/media/hotel-logo.png", LOGO.read_bytes())):
            info = zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0))  # fixed time: the build is reproducible
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, data)


if __name__ == "__main__":
    build()
