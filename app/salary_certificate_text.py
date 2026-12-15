"""Sample-based certificate wording with validated substitutions only."""
import re
from datetime import date
from decimal import Decimal
from pathlib import Path

from app.payroll_allowances import parse_amount
from app.print_amounts import fmt_pounds, printed_pounds

FIELDS = ('employee_name', 'national_id', 'start_date', 'date', 'salary', 'salary_words_ar',
          'salary_words_zh', 'latin_name', 'bank_ar', 'bank_zh', 'id_kind')
FIELD_NAMES = {
    'employee_name': 'اسم الموظف',
    'national_id': 'رقم الهوية',
    'start_date': 'تاريخ بداية الخدمة',
    'date': 'تاريخ الشهادة',
    'salary': 'إجمالي الراتب',
    'salary_words_ar': 'الراتب بالحروف (عربي)',
    'salary_words_zh': 'الراتب بالحروف (صيني)',
    'latin_name': 'الاسم باللاتيني',
    'bank_ar': 'البنك (عربي)',
    'bank_zh': 'البنك (صيني)',
    'id_kind': 'نوع رقم الهوية',
}
ID_LABELS = {'national': {'ar': 'رقم قومي', 'en': 'national ID', 'zh': '国民身份证号码'},
             'passport': {'ar': 'رقم جواز السفر', 'en': 'Passport No.', 'zh': '护照号'}}

LOGO = Path(__file__).resolve().parent / 'static' / 'hotel-logo-transparent.png'
# Mo, 30 Nov 2026: the hotel name stays English on every page in every language.
HOTEL_NAME = 'M.Y. Business Hotel'
TITLES = {'ar': 'مفردات الراتب      工资证明', 'zh': '工资证明', 'en': 'Salary Certificate'}
SIGNATURES = {
    'ar': ('المدير العام / 总经理', 'التوقيع / 签字：________________', 'ختم الفندق / 酒店盖章：________________'),
    'zh': ('总经理', '签字：________________', '酒店盖章：________________'),
    'en': ('General Manager', 'Signature: ________________', 'Hotel stamp: ________________'),
}


def language_of(language):
    """The sheet a UI language prints: Arabic and Chinese UIs share the one Arabic + Chinese sheet, English UI the English one.

    Mo, 2 Dec 2026 01:05 (wamid ...QTUzRUFDQ0EyREI0...): salary certificate Arabic + Chinese in the Arabic and Chinese
    UIs, English in the English UI. The Latin name appears only in the English text (Mo, 5 Dec 15:12, "موافق علي اقتراحك").
    """
    return 'en' if language == 'en' else 'ar'


def words_from_amount(salary):
    """The words that describe the amount the certificate prints, generated from that amount.

    They are never carried from the form: the issue route used to print the figure it was given beside the words it was
    given, so a form whose number and words disagreed printed a certificate that contradicted itself. The English sheet
    always built its words from the amount; the Arabic and Chinese sheets do now too (review of 8 Dec 2026, CERT-2).
    """
    from app.salary_words import currency_words

    # CERT-F (9 Dec 2026): the sentence names the currency beside the figure, so the words inside the parenthesis do
    # not. «5,200 جنيه مصري فقط (خمسة آلاف ومائتا لا غير)» - the name once on each side of the parenthesis, never twice
    # inside it.
    return currency_words(printed_pounds(Decimal(salary)), unit=False)


def validate(values):
    result = {}
    for key in FIELDS:
        value = values.get(key, '')
        # The Latin name is the one field that may be empty: printing never waits on it. The Arabic block prints the
        # Arabic name; the English and Chinese blocks print the Latin one, spelled from the Arabic name when HR left
        # the box empty, and a hand-typed Latin box wins over the spelling (10 Dec 2026 2:06pm).
        # The document kind is optional and defaults to the national ID, so every existing caller keeps working.
        # The two words fields are display only: the printed words are computed from the number, so an empty box must
        # never stop a certificate (review item CERT-2).
        required = key not in ('latin_name', 'id_kind', 'salary_words_ar', 'salary_words_zh')
        # The employee name follows the entry rule the rest of the system uses: up to 200 Arabic letters
        # (app/name_rules.py). The form capped it at 80, so a legal long name could not be certified at all
        # (Claude review CERT-H, 9 Dec 2026).
        limits = {'salary_words_ar': 220, 'salary_words_zh': 150, 'employee_name': 200}
        if not isinstance(value, str):
            raise ValueError(f'حقل «{FIELD_NAMES.get(key, key)}» غير صالح في الشهادة.')
        if required and not value.strip():
            # The refusal names the field: "review all the data" tells nobody what to fix.
            raise ValueError(f'أكمل حقل «{FIELD_NAMES.get(key, key)}» في الشهادة.')
        if len(value) > limits.get(key, 80) or any(ord(c) < 32 for c in value):
            raise ValueError(f'حقل «{FIELD_NAMES.get(key, key)}» أطول من الحد المسموح أو يحتوي حرفًا غير صالح.')
        result[key] = value.strip()
    kind = (result.get('id_kind') or 'national').strip() or 'national'
    if kind not in ID_LABELS:
        raise ValueError('نوع رقم الهوية غير معروف.')
    result['id_kind'] = kind
    if kind == 'passport':
        if re.fullmatch(r'[A-Za-z0-9]{5,20}', result['national_id']) is None:
            # The catalogue carries this wording in all three languages, so the sentence a clerk reads is the
            # same in every one of them (full run of 10 Dec 2026: both refusals existed in Arabic only).
            raise ValueError('رقم جواز السفر يجب أن يتكون من 5 إلى 20 حرفا أو رقما.')
    elif re.fullmatch(r'[0-9]{14}', result['national_id']) is None:
        raise ValueError('الرقم القومي يجب أن يتكون من 14 رقما.')
    start, issued = (date.fromisoformat(result[k]) for k in ('start_date', 'date'))
    if start > issued:
        raise ValueError('تاريخ بداية الخدمة بعد تاريخ الشهادة.')
    try:
        amount = parse_amount(result['salary'])
    except ValueError as exc:
        raise ValueError('أدخل إجمالي راتب صحيحا، غير سالب، بمنزلتين عشريتين كحد أقصى.') from exc
    # The approved ceiling is a BASIC-salary limit (app/employee_limits.py, Mo 6 Dec 2026), so it is applied to the
    # basic the certificate reads, not to this total: a total above it can be a normal basic plus allowances
    # (CERT-2, 9 Dec 2026). The issue route compares this number with the month's own total and refuses any
    # difference, which is what stops a request that never went through the form (CERT-H).
    return result


# A blank printed certificate keeps every approved sentence and puts a writing line where the value was
# (Mo, 5 Dec 2026: approved text verbatim, an inline value becomes a line inside the sentence).
BLANK = '________________'


def paragraphs(values, blank=False):
    v = {key: BLANK for key in FIELDS} if blank else validate(values)
    start = issued = None
    if not blank:
        start, issued = (date.fromisoformat(v[k]) for k in ('start_date', 'date'))
    # One date shape in every language: the Arabic sheet wrote "09 / 12 / 2026" beside the English sheet's
    # "09/12/2026", and the sheet goes to a bank, so the two must not look like different forms.
    # source: none - behaviour inherited from 6164b15e.
    ad = lambda d: BLANK if d is None else f'{d.day:02d}/{d.month:02d}/{d.year}'
    # The English sheet writes every date the same way, day/month/year without the spaces the Arabic sentence uses
    # between the parts: it printed "Date: 09/12/2026" beside "since 01 / 01 / 2024" (Claude review CERT-I, 9 Dec 2026).
    ed = lambda d: BLANK if d is None else f'{d.day:02d}/{d.month:02d}/{d.year}'
    zd = lambda d: BLANK if d is None else f'{d.year}年{d.month}月{d.day}日'
    if blank:
        amount = words_ar = words_zh = BLANK
    else:
        amount = fmt_pounds(Decimal(v['salary']))
        words_ar, words_zh = words_from_amount(v['salary'])
    kind = (v.get('id_kind') or 'national') if not blank else 'national'
    id_label = ID_LABELS.get(kind, ID_LABELS['national'])
    from app.ar_translit import LatinNameRequired, latin_spelling
    # The block speaks its own language (10 Dec 2026): the Arabic block keeps the Arabic name, and the English
    # and Chinese blocks carry the Latin spelling. The generator writes it, what HR typed wins over it, and only when
    # there is nothing to spell does printing stop and ask for the Latin name - it used to print the Arabic name in
    # both blocks instead. The certificate is Arabic + Chinese by decision, and that is not an exception to the rule.
    latin = latin_spelling(v['employee_name'], v['latin_name'])
    if not blank and not latin:
        raise LatinNameRequired()
    named = latin or BLANK
    # The Chinese block carries the stored name, not the generated Latin spelling: the Latin name appears in the English
    # certificate only and is taken out of the Chinese one (decision of 5 Dec 2026, which the code had reversed). A
    # stored name with no Arabic letters is the employee's only real name and prints as it is - that is the record, not
    # a Latin spelling added to the block. The pair "Latin (stored)" is gone: two names side by side was never the
    # decision, and a stored Arabic name inside the Chinese sentence was what the old rule dropped.
    _stored = (v.get('employee_name') or '').strip()
    _stored_is_arabic = any('\u0600' <= c <= '\u06ff' for c in _stored)
    named_zh = _stored or named
    ar = [
        f"التاريخ: {ad(issued)}",
        f"السادة / {v['bank_ar']}",
        'تحية طيبة وبعد،،',
        f"تشهد إدارة الفندق بأن السيد / {v['employee_name']} ({id_label['ar']}: {v['national_id']}) يعمل لدينا بالفندق اعتبارًا من تاريخ {ad(start)}، ولا يزال يعمل لدينا حتى تاريخه.",
        # The figure names its currency and the words name it too. The repetition is intended on a certificate that is
        # handed to a bank: a bare figure beside words that carry the currency reads as two different figures, and a
        # reviewer of a printed sheet asked for the name back beside the number (15 Dec 2026).
        f"ويتقاضى المذكور راتبًا شهريًا قدره {amount} جنيه مصري فقط ({words_ar}) شاملًا جميع البدلات.",
        f"وقد تم إصدار هذه الشهادة بناءً على طلبه لتقديمها إلى {v['bank_ar']}، دون أدنى مسؤولية أو التزام على الفندق تجاه أي استخدام أو إجراءات أو التزامات تترتب على تقديم هذه الشهادة، ويتحمل مقدم الطلب كامل المسؤولية عن استخدامها والجهة المقدمة إليها.",
    ]
    zh = [
        f"日期：{zd(issued)}", f"致：{v['bank_zh']}", '您好！',
        # No honorific before the name (Mo, 10 Dec 2026): the sentence wrote 先生, which is "Mr.", so a
        # female employee was certified to her bank as a man. The record holds no gender, and a new field is a new
        # question for Mo, so the name stands alone - the usual shape in a Chinese certificate and never wrong.
        f"兹证明，{named_zh}（{id_label['zh']}：{v['national_id']}），自{zd(start)}起在我酒店工作，截至本证明出具之日仍在我酒店工作。",
        # 埃及镑 beside the figure, as on the Arabic sheet. Chinese has no separate word for "only" in an amount: the
        # 整 that closes the words is what says the figure is exact, and printing it twice would read as a typo.
        f"该员工每月工资为 {amount} 埃及镑（{words_zh}），含所有津贴。",
        f"本证明应员工本人要求出具，仅供其提交至{v['bank_zh']}使用。酒店对本证明的任何使用、相关手续或由此产生的任何责任和义务不承担任何责任，申请人对本证明的使用及提交承担全部责任。",
        '此致敬礼！',
    ]
    from app.salary_words import currency_words_en
    en = [
        f"Date: {ed(issued)}",
        # The approved English sentence carries the stored name in brackets beside the Latin spelling (5 Dec 2026), so a
        # bank can match the certificate to the record. Two limits: a stored name that is already the spelling is not
        # repeated, and a stored name carrying Arabic letters is not put inside an English sentence - each block speaks
        # its own language, and that name is on the same sheet in the Arabic block.
        f"This is to certify that {named}"
        + (f" ({_stored})" if (_stored and latin and _stored != latin and not _stored_is_arabic) else "")
        + f", {id_label['en']} {v['national_id']}, "
        f"has been working at our hotel since {ed(start)} and remains employed as of the date of this certificate.",
        f"The employee's monthly salary is {amount} Egyptian Pounds only "
        # The words describe the figure that is printed, not the raw form value: 5,000.50 prints 5,001, so it cannot
        # read "...and Fifty Piastres" beside it (review of 8 Dec 2026, CERT-2).
        f"({BLANK if blank else currency_words_en(Decimal(str(amount).replace(',', '')), unit=False)}), "
        f"including all allowances.",
    ]
    return ar, zh, en


# The certificate is printed on one A4 page. The old gate counted characters, including the English sheet that is not
# printed at all in the Arabic and Chinese UIs, so it could refuse a certificate that fits (7 Dec 2026, batch 50
# item 13). The height is now estimated from the layout the page actually uses: A4 portrait, 17 mm side margins,
# 14 mm top and bottom, 10 pt body at 1.55 line height.
_PAGE_TEXT_WIDTH_PT = 499.0    # 210 mm - 2 x 17 mm
_PAGE_TEXT_HEIGHT_PT = 762.0   # 297 mm - 2 x 14 mm
_BODY_PT = 10.0
_ZH_PT = 9.5
_LINE_FACTOR = 1.55
_PARAGRAPH_GAP_PT = 7.1        # p { margin-bottom: 2.5mm }
_TITLE_BLOCK_PT = 51.0         # the 19pt title line, its rule and the 5mm gaps
_SIGNATURE_BLOCK_PT = 40.0


def _text_width(text: str, size: float) -> float:
    """Rough printed width in points: a CJK glyph is one em, Arabic and Latin about half."""
    units = 0.0
    for char in text:
        code = ord(char)
        if code >= 0x2E80:
            units += 1.0
        elif 0x0600 <= code <= 0x06FF:
            units += 0.52
        else:
            units += 0.5
    return units * size


def printed_height(sheets) -> float:
    """How tall the sheets that print are, in points, from their own text and the page's own stylesheet."""
    import math

    height = _TITLE_BLOCK_PT + _SIGNATURE_BLOCK_PT
    for lang, lines in sheets:
        size = _ZH_PT if lang == 'zh' else _BODY_PT
        for text in lines:
            wrapped = max(1, math.ceil(_text_width(text, size) / _PAGE_TEXT_WIDTH_PT))
            height += wrapped * size * _LINE_FACTOR + _PARAGRAPH_GAP_PT
    return height


def _refuse_if_too_tall(sheets) -> None:
    if printed_height(sheets) > _PAGE_TEXT_HEIGHT_PT:
        raise ValueError('نص الشهادة طويل على صفحة واحدة. اختصر أسماء البنك وصياغة المبلغ ثم أعد المراجعة.')


def blank_sheets(language='ar'):
    """The certificate printed empty for hand filling: same sentences, a line where each value was."""
    ar, zh, en = paragraphs({}, blank=True)
    chosen = language_of(language)
    if chosen == 'en':
        return [('en', en)]
    if chosen == 'zh':
        return [('zh', zh)]
    return [('ar', ar), ('zh', zh)]


def sheets(values, language='ar'):
    """The sections printed on one certificate.

    Arabic and Chinese UI: Arabic + Chinese on one sheet, like Mo's own sample (30 Nov 2026 14:56-15:31), never repeated.
    English UI: English only (Mo, 2 Dec 2026 01:05).
    """
    ar, zh, en = paragraphs(values)
    chosen = language_of(language)
    printed = ([('en', en)] if chosen == 'en' else [('zh', zh)] if chosen == 'zh' else [('ar', ar), ('zh', zh)])
    _refuse_if_too_tall(printed)
    return printed


def _logo_run(size_emu=600000):
    return ('<w:r><w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0">'
            f'<wp:extent cx="{size_emu}" cy="{size_emu}"/><wp:docPr id="1" name="HotelLogo" descr="Hotel logo"/>'
            '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
            '<pic:pic><pic:nvPicPr><pic:cNvPr id="0" name="hotel-logo-transparent.png"/><pic:cNvPicPr/></pic:nvPicPr>'
            '<pic:blipFill><a:blip r:embed="rIdLogo"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
            f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{size_emu}" cy="{size_emu}"/></a:xfrm>'
            '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic></a:graphicData></a:graphic>'
            '</wp:inline></w:drawing></w:r>')


def word_document(values, language='ar'):
    from io import BytesIO
    from xml.sax.saxutils import escape
    from zipfile import ZIP_DEFLATED, ZipFile
    chosen = language_of(language)
    sections = sheets(values, chosen)
    logo = LOGO.read_bytes() if LOGO.exists() else b''

    def paragraph(text, lang='ar', title=False, bold=False, size='20'):
        rtl = lang == 'ar'
        props = '<w:jc w:val="center"/>' if (title or bold) else ('<w:bidi/><w:jc w:val="right"/>' if rtl else '')
        fonts = ('<w:rFonts w:ascii="Tahoma" w:hAnsi="Microsoft YaHei" w:cs="Tahoma"/>' if rtl
                 else '<w:rFonts w:ascii="Microsoft YaHei" w:hAnsi="Microsoft YaHei" w:cs="Microsoft YaHei"/>')
        bold_xml = '<w:b/>' if bold else ''
        # A complex-script size and the right-to-left run property travel with the Arabic: without them Word sizes the
        # Arabic by its complex-script default and can lay the run out left to right (review of 8 Dec 2026, CERT-5).
        rtl_xml = '<w:rtl/>' if rtl else ''
        size_xml = '<w:sz w:val="' + size + '"/><w:szCs w:val="' + size + '"/>'
        return ('<w:p><w:pPr>' + props + '<w:spacing w:after="130" w:line="320" w:lineRule="auto"/></w:pPr><w:r><w:rPr>'
                + fonts + bold_xml + size_xml + rtl_xml + '</w:rPr><w:t xml:space="preserve">'
                + escape(text) + '</w:t></w:r></w:p>')

    content = ''
    if logo:
        content += '<w:p><w:pPr><w:jc w:val="center"/><w:spacing w:after="40" w:line="320" w:lineRule="auto"/></w:pPr>' + _logo_run() + '</w:p>'
    content += paragraph(HOTEL_NAME, 'en', bold=True, size='28')
    content += paragraph(TITLES[chosen], chosen, title=True, size='32')
    for lang, paras in sections:
        content += ''.join(paragraph(t, lang) for t in paras)
    content += ''.join(paragraph(t, chosen) for t in SIGNATURES[chosen])
    document = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
        ' xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
        ' xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"'
        ' xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
        ' xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture"><w:body>'
        + content + '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="794" w:bottom="794" '
        'w:left="964" w:right="964"/></w:sectPr></w:body></w:document>')
    content_types = ('<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        + ('<Default Extension="png" ContentType="image/png"/>' if logo else '')
        + '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
    doc_rels = ('<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + ('<Relationship Id="rIdLogo" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/logo.png"/>' if logo else '')
        + '</Relationships>')
    output = BytesIO()
    with ZipFile(output, 'w', ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml', content_types)
        z.writestr('_rels/.rels', '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr('word/document.xml', document)
        z.writestr('word/_rels/document.xml.rels', doc_rels)
        if logo:
            z.writestr('word/media/logo.png', logo)
    return output.getvalue()
