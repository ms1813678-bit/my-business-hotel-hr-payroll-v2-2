"""Sample-based certificate wording with validated substitutions only."""
from datetime import date
from decimal import Decimal
import re

from app.ar_translit import transliterate
from app.bank_names import bank_latin
from app.payroll_allowances import parse_amount

FIELDS = ('employee_name', 'national_id', 'start_date', 'date', 'salary', 'salary_words_ar',
          'salary_words_zh', 'latin_name', 'bank_ar', 'bank_zh')

# The bank is typed in Arabic once. The Latin name is filled here; the Chinese name is optional and is never generated.
OPTIONAL = ('latin_name', 'bank_zh')


def validate(values):
    result = {}
    for key in FIELDS:
        value = values.get(key, '')
        if not isinstance(value, str):
            raise ValueError('راجع كل بيانات الشهادة وأكمل الحقول المطلوبة.')
        if key in OPTIONAL and not value.strip():
            result[key] = ''
            continue
        if not value.strip() or len(value) > (220 if key == 'salary_words_ar' else 150 if key == 'salary_words_zh' else 80) or any(ord(c) < 32 for c in value):
            raise ValueError('راجع كل بيانات الشهادة وأكمل الحقول المطلوبة.')
        result[key] = value.strip()
    if not result['latin_name']:
        result['latin_name'] = transliterate(result['employee_name'])
    if not result['latin_name']:
        raise ValueError('تعذّر كتابة الاسم بالحروف اللاتينية تلقائيًا. اكتبه بنفسك.')
    result['bank_latin'] = bank_latin(result['bank_ar'])
    if re.fullmatch(r'[0-9]{14}', result['national_id']) is None:
        raise ValueError('الرقم القومي يجب أن يتكون من 14 رقما.')
    start, issued = (date.fromisoformat(result[k]) for k in ('start_date', 'date'))
    if start > issued:
        raise ValueError('تاريخ بداية الخدمة بعد تاريخ الشهادة.')
    try:
        parse_amount(result['salary'])
    except ValueError as exc:
        raise ValueError('أدخل إجمالي راتب صحيحا، غير سالب، بمنزلتين عشريتين كحد أقصى.') from exc
    return result


def paragraphs(values):
    v = validate(values)
    start, issued = (date.fromisoformat(v[k]) for k in ('start_date', 'date'))
    ad = lambda d: f'{d.day:02d} / {d.month:02d} / {d.year}'
    zd = lambda d: f'{d.year}年{d.month}月{d.day}日'
    amount = f"{Decimal(v['salary']):,.2f}"
    bank_zh = v['bank_zh'] or v['bank_latin']
    ar = [
        f"التاريخ: {ad(issued)}",
        f"السادة / {v['bank_ar']}",
        'تحية طيبة وبعد،،',
        f"تشهد إدارة الفندق بأن السيد / {v['employee_name']} (رقم قومي: {v['national_id']}) يعمل لدينا بالفندق اعتبارًا من تاريخ {ad(start)}، ولا يزال يعمل لدينا حتى تاريخه.",
        f"ويتقاضى المذكور راتبًا شهريًا قدره {amount} جنيه مصري فقط ({v['salary_words_ar']}) شاملًا جميع البدلات.",
        f"وقد تم إصدار هذه الشهادة بناءً على طلبه لتقديمها إلى {v['bank_ar']}، دون أدنى مسؤولية أو التزام على الفندق تجاه أي استخدام أو إجراءات أو التزامات تترتب على تقديم هذه الشهادة، ويتحمل مقدم الطلب كامل المسؤولية عن استخدامها والجهة المقدمة إليها.",
    ]
    zh = [
        f"日期：{zd(issued)}", f"致：{bank_zh}", '您好！',
        f"兹证明，{v['latin_name']}（{v['employee_name']}） 先生（国民身份证号码：{v['national_id']}），自{zd(start)}起在我酒店工作，截至本证明出具之日仍在我酒店工作。",
        f"该员工每月工资为 {amount}埃及镑（{v['salary_words_zh']}），含所有津贴。",
        f"本证明应员工本人要求出具，仅供其提交至{bank_zh}使用。酒店对本证明的任何使用、相关手续或由此产生的任何责任和义务不承担任何责任，申请人对本证明的使用及提交承担全部责任。",
        '此致敬礼！',
    ]
    if sum(len(t) for t in ar + zh) > 1600:
        raise ValueError('نص الشهادة طويل على صفحة واحدة. اختصر أسماء البنك وصياغة المبلغ ثم أعد المراجعة.')
    return ar, zh


def word_document(values):
    from io import BytesIO
    from xml.sax.saxutils import escape
    from zipfile import ZipFile, ZIP_DEFLATED
    ar, zh = paragraphs(values)
    def paragraph(text, rtl=False, title=False):
        props = '<w:jc w:val="center"/>' if title else ('<w:bidi/><w:jc w:val="right"/>' if rtl else '')
        return ('<w:p><w:pPr>' + props + '<w:spacing w:after="130" w:line="320" w:lineRule="auto"/></w:pPr><w:r><w:rPr>'
                '<w:rFonts w:ascii="Tahoma" w:hAnsi="Microsoft YaHei" w:cs="Tahoma"/>'
                '<w:sz w:val="' + ('32' if title else '20') + '"/></w:rPr><w:t xml:space="preserve">'
                + escape(text) + '</w:t></w:r></w:p>')
    content = paragraph('مفردات مرتب      工资证明', title=True)
    content += ''.join(paragraph(t, rtl=True) for t in ar)
    content += ''.join(paragraph(t) for t in zh)
    content += ''.join(paragraph(t, rtl=True) for t in
        ('المدير العام / 总经理', 'التوقيع / 签字：________________', 'ختم الفندق / 酒店盖章：________________'))
    document = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
        + content + '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="794" w:bottom="794" '
        'w:left="964" w:right="964"/></w:sectPr></w:body></w:document>')
    output = BytesIO()
    with ZipFile(output, 'w', ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml', '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        z.writestr('_rels/.rels', '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr('word/document.xml', document)
    return output.getvalue()
