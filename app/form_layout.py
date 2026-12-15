"""Shared printable-form layout: navy sidebar, numbered section bars, cream label cells, signature block.

One A4 PDF page. Two sheet kinds:
  * "ar_zh" (Arabic and Chinese UI): Arabic main label with the small Chinese label under it, right to left;
  * "en" (English UI): English only, left to right.
The caller builds a FormDoc (pure data, no database) and calls render_form. Nothing here reads or writes any record.
The hotel name is the only text allowed outside the sheet's language. The hotel logo sits in the header beside the
hotel name (Mo's pick of the three mockups, 5 Dec 2026, 19:34); the vertical band keeps its shape.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from io import BytesIO

# Mo, 30 Nov 2026: the hotel name stays English on every page in every language, and it prints once in the header of
# every sheet (6 Dec 2026: the AR+ZH header carried it twice). The casing is the one the rest of the app and
# the approved screen sheet use (6 Dec 2026: it was upper case only in this module).
HOTEL_EN = "M.Y. Business Hotel"

NAVY = "#13203F"
GOLD = "#C9A24A"
GOLD_TEXT = "#9A7A2E"
CREAM = "#F1ECE2"
LINE = "#DDD3C0"
GREY = "#6B7280"

_CJK = re.compile(r"[\u3400-\u9fff\uff00-\uffef\u3000-\u303f]")


@dataclass(frozen=True)
class Label:
    ar: str
    zh: str
    en: str


@dataclass(frozen=True)
class Field:
    label: Label
    lines: tuple[str, ...] = ()


@dataclass(frozen=True)
class GridSection:
    title: Label
    rows: tuple[tuple[Field, ...], ...]  # each row: two fields, in reading order (Arabic sheet mirrors them)


@dataclass(frozen=True)
class BoxSection:
    title: Label
    lines: tuple[str, ...] = ()
    height_mm: float = 30.0


@dataclass(frozen=True)
class Choice:
    label: Label
    checked: bool = False


@dataclass(frozen=True)
class PlanSection:
    title: Label
    choices: tuple[Choice, Choice]
    rows: tuple[tuple[Field, ...], ...]


@dataclass(frozen=True)
class ApprovalsSection:
    title: Label
    signers: tuple[Label, ...]


@dataclass(frozen=True)
class FormDoc:
    title: Label
    number_line: Label
    number: str
    date_label: Label
    date: str
    sections: tuple
    signature_caption: Label = Label("التوقيع / التاريخ", "签字 / 日期", "Signature / Date")


def sheet_kind(language: str) -> str:
    """Arabic and Chinese UI share one AR+ZH sheet; any other language is English."""
    return "ar_zh" if language in ("ar", "zh") else "en"


def doc_texts(doc: FormDoc, kind: str) -> list[str]:
    """Every label and value string the sheet prints, for the language checks."""
    def pick(label: Label):
        return [label.ar, label.zh] if kind == "ar_zh" else [label.en]

    out = (pick(doc.title) + pick(doc.number_line) + pick(doc.date_label) + [doc.number, doc.date]
           + pick(doc.signature_caption))
    for section in doc.sections:
        out += pick(section.title)
        if isinstance(section, (GridSection, PlanSection)):
            if isinstance(section, PlanSection):
                for choice in section.choices:
                    out += pick(choice.label)
            for row in section.rows:
                for field in row:
                    out += pick(field.label) + list(field.lines)
        elif isinstance(section, BoxSection):
            out += list(section.lines)
        elif isinstance(section, ApprovalsSection):
            for signer in section.signers:
                out += pick(signer)
    return out


def _fonts():
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    from app.reports import _pdf_cjk_font_name, _pdf_font_name

    regular = _pdf_font_name()
    cjk = _pdf_cjk_font_name()
    bold = regular
    from pathlib import Path
    pairs = (("C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/arialbd.ttf"),
             ("C:/Windows/Fonts/tahoma.ttf", "C:/Windows/Fonts/tahomabd.ttf"),
             ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
             ("/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
              "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf"))
    for plain, heavy in pairs:
        if Path(plain).is_file() and Path(heavy).is_file():
            name = "MYFormBold"
            if name not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(TTFont(name, heavy))
            bold = name
            break
    return regular, bold, cjk


def _visual(text: str) -> str:
    """Arabic text shaped and reordered for drawing directly on the canvas."""
    from app.reports import _arabic_reshaper, _has_arabic
    if not _has_arabic(text):
        return text
    from bidi.algorithm import get_display
    return get_display(_arabic_reshaper().reshape(text))


# The generic refusal, kept for callers that only need a fallback. A form that does not fit one sheet now names the
# field, in the language of the page that asked (10 Dec 2026, who wrote the sentence himself: the old one said
# «تعذر إكمال العملية.» and left the user with nothing to act on).
ONE_SHEET_REFUSED = "تعذر إكمال العملية."

ONE_SHEET_REFUSALS = {
    "ar": "تعذر الطباعة: النموذج أطول من صفحة واحدة. الخانة «{field}» هي اللي خرجت برّه. قصّر النص فيها أو صغّر خطها.",
    "en": "Could not print: the form is longer than one page. The field «{field}» is the one that went past it. "
          "Shorten the text in it or use a smaller font.",
    "zh": "无法打印：表单超过一页。超出的是「{field}」这一栏。请缩短其中的文字或使用更小的字号。",
}


def one_sheet_refusal(doc: FormDoc, language: str = "ar") -> tuple[str, str]:
    """(the page sentence, the field to log) for a form that does not fit one sheet, built in this one place.

    The field is named the way the user sees it on the sheet, in the page's own language, so the sentence points at
    something they can find.
    """
    field = _longest_text(doc, language)
    template = ONE_SHEET_REFUSALS.get(language, ONE_SHEET_REFUSALS["ar"])
    return template.format(field=field), field


def _longest_text(doc: FormDoc, language: str = "ar") -> str:
    """The field whose text pushes the sheet past one page, named the way the sheet labels it.

    A box section has no field of its own, so it is named by its section title once rather than twice
    (6 Dec 2026: the refusal read 'field "X" in section "X"').
    """
    worst = ("", None, 0)

    def note(title: Label, field: Label | None, lines):
        nonlocal worst
        length = sum(len(text or "") for text in lines)
        if length > worst[2]:
            worst = (getattr(title, language, title.en), None if field is None else getattr(field, language, field.en), length)

    for section in doc.sections:
        if isinstance(section, (GridSection, PlanSection)):
            for row in section.rows:
                for field in row:
                    note(section.title, field.label, field.lines)
        elif isinstance(section, BoxSection):
            note(section.title, None, section.lines)
    title_shown, field_shown, _length = worst
    if not title_shown:
        return "the sheet text"
    if field_shown is None or field_shown == title_shown:
        return title_shown
    return field_shown


def render_form(doc: FormDoc, language: str) -> bytes:
    from app.reports import note_document_start

    note_document_start()
    """One page. A long free-text box steps its font down; a sheet that still needs a second page is refused.

    Printing a second page would split a form the owner approved as one sheet, so the renderer says which field is
    too long instead of emitting a page nobody designed. A box taller than the page is the same answer: reportlab
    cannot lay it out at all (it raises instead of splitting), so that size is skipped like one that needed two
    pages and the sheet is refused rather than raising a server error.
    """
    from reportlab.platypus.doctemplate import LayoutError

    result = b""
    for size in (10, 9, 8, 7, 6.2):
        try:
            result, pages = _render(doc, language, size)
        except LayoutError:
            continue
        if pages == 1:
            return result
    # This is the renderer's own error, logged and replaced on the page by one_sheet_refusal, so it stays English and
    # names the field the way the sheet's English column labels it.
    raise ValueError(f"One sheet only: {_longest_text(doc, 'en')} does not fit on one page; shorten it.")


def _render(doc: FormDoc, language: str, box_size: float) -> tuple[bytes, int]:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_LEFT, TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Flowable, HRFlowable, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    from app.reports import _cell_paragraph, _pdf_cell, _pdf_cell_cjk

    kind = sheet_kind(language)
    rtl = kind == "ar_zh"
    regular, bold, cjk = _fonts()
    align = TA_RIGHT if rtl else TA_LEFT
    content_w = 178 * mm
    hx = colors.HexColor

    def style(name, font, size, color=NAVY, leading=None, al=None):
        return ParagraphStyle(name, fontName=font, fontSize=size, leading=leading or size * 1.3, textColor=hx(color),
                              alignment=align if al is None else al, wordWrap=None)

    label_main = style("LM", bold, 9.5)
    label_sub = style("LS", cjk, 7.5, GOLD_TEXT)
    value_main = style("VM", regular, 10)
    value_cjk = style("VC", cjk, 9)

    def para_ar(text, st):
        return _cell_paragraph(_pdf_cell(text), st)

    def para_zh(text, st):
        return Paragraph(_pdf_cell_cjk(text, regular), st)

    def label_cell(label: Label):
        if rtl:
            return [para_ar(label.ar, label_main), para_zh(label.zh, label_sub)]
        return [Paragraph(_pdf_cell(label.en), label_main)]

    def value_cell(lines):
        out = []
        for text in lines:
            if not text:
                continue
            if _CJK.search(text):
                out.append(para_zh(text, value_cjk))
            elif rtl:
                out.append(para_ar(text, value_main))
            else:
                out.append(Paragraph(_pdf_cell(text), value_main))
        return out or [Spacer(1, 22)]

    class Circle(Flowable):
        def __init__(self, number):
            super().__init__()
            self.number = str(number)
            self.width = self.height = 5.2 * mm

        def draw(self):
            c = self.canv
            c.setFillColor(hx(GOLD))
            c.circle(self.width / 2, self.height / 2, self.width / 2, stroke=0, fill=1)
            c.setFillColor(hx(NAVY))
            c.setFont(bold, 8)
            c.drawCentredString(self.width / 2, self.height / 2 - 2.8, self.number)

    class Bar(Flowable):
        def __init__(self, number, label: Label):
            super().__init__()
            self.number, self.label = number, label
            self.width, self.height = content_w, 8.2 * mm

        def wrap(self, aw, ah):
            return self.width, self.height

        def draw(self):
            c = self.canv
            c.setFillColor(hx(NAVY))
            c.rect(0, 0, self.width, self.height, stroke=0, fill=1)
            r = 2.6 * mm
            cy = self.height / 2
            pad = 3.5 * mm
            if rtl:
                cx = self.width - pad - r
                title_x = cx - r - 2.5 * mm
                sub_x = pad
            else:
                cx = pad + r
                title_x = cx + r + 2.5 * mm
                sub_x = None
            c.setFillColor(hx(GOLD))
            c.circle(cx, cy, r, stroke=0, fill=1)
            c.setFillColor(hx(NAVY))
            c.setFont(bold, 8)
            c.drawCentredString(cx, cy - 2.8, str(self.number))
            c.setFillColor(colors.white)
            if rtl:
                c.setFont(bold, 11)
                c.drawRightString(title_x, cy - 3.8, _visual(self.label.ar))
                c.setFillColor(hx("#E6D3A0"))
                c.setFont(cjk, 8)
                c.drawString(sub_x, cy - 2.8, self.label.zh)
            else:
                c.setFont(bold, 11)
                c.drawString(title_x, cy - 3.8, self.label.en)

    class Box(Flowable):
        def __init__(self, checked):
            super().__init__()
            self.checked = checked
            self.width = self.height = 4.4 * mm

        def draw(self):
            c = self.canv
            c.setStrokeColor(hx(NAVY))
            c.setLineWidth(1)
            c.rect(0, 0, self.width, self.height, stroke=1, fill=0)
            if self.checked:
                c.setLineWidth(1.6)
                c.line(0.9 * mm, 2.2 * mm, 1.9 * mm, 0.9 * mm)
                c.line(1.9 * mm, 0.9 * mm, 3.7 * mm, 3.6 * mm)

    class Dots(Flowable):
        def __init__(self, width):
            super().__init__()
            self.width, self.height = width, 1 * mm

        def draw(self):
            c = self.canv
            c.setStrokeColor(hx("#9CA3AF"))
            c.setLineWidth(0.8)
            c.setDash(1, 1.6)
            c.line(0, 0, self.width, 0)

    grid_style = [
        ("BOX", (0, 0), (-1, -1), 0.8, hx(LINE)), ("INNERGRID", (0, 0), (-1, -1), 0.8, hx(LINE)),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 6), ("RIGHTPADDING", (0, 0), (-1, -1), 6),
    ]
    widths = [0.21 * content_w, 0.29 * content_w, 0.21 * content_w, 0.29 * content_w]

    def grid_table(rows):
        data, styles = [], list(grid_style)
        for index, row in enumerate(rows):
            cells = []
            for field in row:
                cells.append(label_cell(field.label))
                cells.append(value_cell(field.lines))
            if rtl:
                cells = [cells[2 * i + j] for i in reversed(range(len(row))) for j in (0, 1)]
            data.append(cells)
            for col in (0, 2):
                styles.append(("BACKGROUND", (col, index), (col, index), hx(CREAM)))
        table = Table(data, colWidths=widths, style=TableStyle(styles))
        table.hAlign = "CENTER"
        return table

    def side_box(choice: Choice):
        inner = Table([[Box(choice.checked), "", label_cell(choice.label)]] if not rtl else
                      [[label_cell(choice.label), "", Box(choice.checked)]],
                      colWidths=[4.8 * mm, 2.5 * mm, 76 * mm] if not rtl else [76 * mm, 2.5 * mm, 4.8 * mm])
        inner.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                   ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 0),
                                   ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
        return inner

    story = []
    # Header: the logo drawing (no white box, no plate) beside the hotel name, then the sheet title on the other
    # side. Rule (5 Dec 2026 19:35, on Mo's word): the transparent logo sits straight on white paper; the
    # rounded white plate is only for a logo that falls inside the navy bar, as on the other three forms.

    def header_logo(height_mm=13.0):
        """(flowables, cell width) for the logo beside the hotel name; ([], 0) while the slot is empty."""
        from app.print_layout import logo_file_path
        from reportlab.lib.utils import ImageReader
        from reportlab.platypus import Image

        path = logo_file_path()
        if path is None:
            return [], 0.0
        width_px, height_px = ImageReader(str(path)).getSize()
        height = height_mm * mm
        width = height * width_px / height_px
        return [Image(str(path), width=width, height=height, mask="auto"), Spacer(1, 3 * mm)], width + 3 * mm

    logo, logo_width = header_logo()
    if rtl:
        names = [Paragraph(_pdf_cell(HOTEL_EN), style("H1", bold, 11, NAVY, al=TA_LEFT))]
        left = [Table([[logo, names]], colWidths=[logo_width, content_w * 0.4 - logo_width])] if logo else names
        right = [para_ar(doc.title.ar, style("T1", bold, 22, NAVY, 26)), Spacer(1, 2 * mm),
                 para_zh(doc.title.zh, style("T2", cjk, 11, GOLD_TEXT))]
        header = Table([[left, right]], colWidths=[content_w * 0.4, content_w * 0.6])
    else:
        left = [Paragraph(_pdf_cell(doc.title.en), style("T1", bold, 22, NAVY, 26))]
        name = Paragraph(_pdf_cell(HOTEL_EN), style("H1", bold, 11, NAVY, al=TA_RIGHT))
        # mirrored: the logo sits at the outer edge, the name beside it, as on the Arabic sheet
        right = [Table([[name, logo]], colWidths=[content_w * 0.4 - logo_width, logo_width])] if logo else [name]
        header = Table([[left, right]], colWidths=[content_w * 0.6, content_w * 0.4])
    header.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    story += [header, Spacer(1, 3 * mm), HRFlowable(width="100%", thickness=1.6, color=hx(NAVY), spaceAfter=3.5 * mm)]
    meta_style = style("Meta", regular, 9, GREY)
    if rtl:
        meta = f"{doc.number_line.ar} {doc.number} · {doc.date_label.ar} {doc.date}"
        story.append(para_ar(meta, meta_style))
    else:
        story.append(Paragraph(_pdf_cell(f"{doc.number_line.en} {doc.number}    {doc.date_label.en} {doc.date}"), meta_style))
    story.append(Spacer(1, 3.5 * mm))

    for index, section in enumerate(doc.sections, start=1):
        block = [Bar(index, section.title)]
        if isinstance(section, GridSection):
            block.append(grid_table(section.rows))
        elif isinstance(section, BoxSection):
            box_style = style("BoxV", regular, box_size, leading=box_size * 1.35)
            box_cjk = style("BoxC", cjk, box_size - 1, leading=box_size * 1.35)
            inner = []
            for text in section.lines:
                if _CJK.search(text):
                    inner.append(Paragraph(_pdf_cell_cjk(text, regular), box_cjk))
                elif rtl:
                    inner.append(para_ar(text, box_style))
                else:
                    inner.append(Paragraph(_pdf_cell(text), box_style))
            used = 0.0
            for flow in inner:
                used += flow.wrap(content_w - 14 - 2, 10000)[1]
            inner.append(Spacer(1, max(1.0, section.height_mm * mm - 12 - used)))
            box = Table([[inner]], colWidths=[content_w])
            box.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.8, hx(LINE)), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                                     ("LEFTPADDING", (0, 0), (-1, -1), 7), ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                                     ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
            block.append(box)
        elif isinstance(section, PlanSection):
            choices = [side_box(c) for c in section.choices]
            if rtl:
                choices.reverse()
            row = Table([choices], colWidths=[content_w / 2, content_w / 2])
            row.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.8, hx(LINE)), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                                     ("LEFTPADDING", (0, 0), (-1, -1), 7), ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                                     ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
            block += [row, grid_table(section.rows)]
        elif isinstance(section, ApprovalsSection):
            count = len(section.signers)
            col_w = content_w / count
            cells = []
            for signer in section.signers:
                caption = doc.signature_caption
                if rtl:
                    caption_flow = [para_ar(caption.ar, style("CapA", regular, 7.5, GREY)),
                                    para_zh(caption.zh, style("CapZ", cjk, 7, GREY))]
                else:
                    caption_flow = [Paragraph(_pdf_cell(caption.en), style("Cap", regular, 7.5, GREY))]
                cells.append(label_cell(signer) + [Spacer(1, 9 * mm), Dots(col_w - 12), Spacer(1, 1.2 * mm)] + caption_flow)
            if rtl:
                cells.reverse()
            sign = Table([cells], colWidths=[col_w] * count)
            sign.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.8, hx(LINE)), ("INNERGRID", (0, 0), (-1, -1), 0.8, hx(LINE)),
                                      ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 6),
                                      ("RIGHTPADDING", (0, 0), (-1, -1), 6), ("TOPPADDING", (0, 0), (-1, -1), 6),
                                      ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
            block.append(sign)
        story += [KeepTogether(block), Spacer(1, 3.6 * mm)]

    def decorate(canvas, document):
        canvas.saveState()
        page_w, page_h = A4
        # The paper is white, not the cream of the label cells (Mo, 5 Dec 2026, 19:37): paint it
        # explicitly so no viewer or printer tint shows through. The label cells keep CREAM.
        canvas.setFillColor(colors.white)
        canvas.rect(0, 0, page_w, page_h, stroke=0, fill=1)
        canvas.setFillColor(hx(NAVY))
        canvas.rect(page_w - 15 * mm, 0, 15 * mm, page_h, stroke=0, fill=1)
        canvas.setFillColor(hx(GOLD))
        canvas.rect(page_w - 16.8 * mm, 0, 1.8 * mm, page_h, stroke=0, fill=1)
        canvas.setStrokeColor(hx(LINE))
        canvas.setLineWidth(0.6)
        canvas.line(12 * mm, 14 * mm, 12 * mm + content_w, 14 * mm)
        # The header already carries the hotel name, and a form is one sheet: printing it again at the foot put the
        # name on the same page twice (7 Dec 2026, batch 50 item 16, L2). The rule line stays.
        canvas.restoreState()

    # A table wider than the sheet used to pass the one-page check: it spilled sideways and printed clipped instead of
    # being refused (7 Dec 2026, batch 50 item 16, L5). A flowable that cannot fit the width counts as not
    # fitting, so the renderer steps the font down and then refuses, exactly as it does for a second page.
    from reportlab.platypus.doctemplate import LayoutError
    for flowable in story:
        try:
            flowable_width = flowable.wrap(content_w, 2000 * mm)[0]
        except Exception:  # a flowable that cannot be measured is left to the document build
            continue
        if flowable_width > content_w + 0.5:
            raise LayoutError("A table is wider than the sheet.")

    output = BytesIO()
    document = SimpleDocTemplate(output, pagesize=A4, leftMargin=12 * mm - 6, rightMargin=20 * mm - 6, topMargin=13 * mm,
                                 bottomMargin=18 * mm, title=doc.title.en, author=HOTEL_EN)
    document.build(story, onFirstPage=decorate, onLaterPages=decorate)
    return output.getvalue(), document.page
