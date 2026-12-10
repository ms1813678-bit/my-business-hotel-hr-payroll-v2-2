"""The Chinese panel takes its terms from the owner's Word template, not from a translation of ours.

Main, 10 Dec 2026: the Chinese labels were marked provisional; the clearance and receipt templates in
app/templates/forms carry the terms, so the sheet must use those and a drift must fail here.
"""
import re
import zipfile
from pathlib import Path

from app import forms_print

FORMS = Path('app') / 'templates' / 'forms'


def template_text(name: str) -> str:
    with zipfile.ZipFile(FORMS / name) as archive:
        xml = archive.read('word/document.xml').decode('utf-8')
    return re.sub(r'<[^>]+>', '', xml)


def test_the_clearance_reasons_and_signatures_are_the_template_s_own_words():
    text = template_text('clearance.docx')
    for label in list(forms_print.REASON_LABELS_ZH.values()) + list(forms_print.SIGNATURES_ZH):
        assert label in text, label


def test_the_clearance_panel_labels_are_the_template_s_own_words():
    text = template_text('clearance.docx')
    for label in ('员工姓名', '职位', '身份证/护照号', '辞职原因'):
        assert label in text, label


def test_the_receipt_labels_are_the_template_s_own_words():
    text = template_text('work_start_receipt.docx')
    for label in ('员工姓名', '职位', '身份证/护照号', '员工签字', '直属经理签字', '人力资源部签字'):
        assert label in text, label
