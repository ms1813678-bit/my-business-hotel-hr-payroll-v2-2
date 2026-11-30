"""Texts for direct printing (AR primary, EN, ZH). Same merge pattern as app/help_texts.py: the Arabic text is the key."""
from __future__ import annotations

TEXTS = {
    "title": ("الطباعة المباشرة", "Direct print", "直接打印"),
    "confirm_intro": (
        "راجع المستند ثم اختر الطابعة واضغط «اطبع الآن». لن تبدأ الطباعة قبل أن تضغط.",
        "Check the document, choose the printer and press \"Print now\". Nothing prints until you press it.",
        "请核对文档，选择打印机并点击“立即打印”。在您点击之前不会开始打印。",
    ),
    "document": ("المستند", "Document", "文档"),
    "type": ("النوع", "Type", "类型"),
    "type_pdf": ("ملف PDF", "PDF file", "PDF 文件"),
    "type_docx": ("ملف Word", "Word file", "Word 文件"),
    "type_xlsx": ("ملف Excel", "Excel file", "Excel 文件"),
    "printer": ("الطابعة", "Printer", "打印机"),
    "default_mark": ("(الافتراضية)", "(default)", "（默认）"),
    "print_now": ("اطبع الآن", "Print now", "立即打印"),
    "cancel": ("إلغاء", "Cancel", "取消"),
    "audit_label": ("طباعة مباشرة لمستند", "Direct print of a document", "直接打印文档"),
    "button": ("طباعة مباشرة", "Print directly", "直接打印"),
    "done": ("أُرسل المستند إلى الطابعة.", "The document was sent to the printer.", "文档已发送到打印机。"),
    "back": ("رجوع", "Back", "返回"),
    "err_unknown": (
        "انتهت صلاحية هذا الطلب أو أُلغي. افتح المستند من جديد واضغط «طباعة مباشرة»، أو استخدم طباعة المتصفح.",
        "This request expired or was cancelled. Open the document again and press \"Print directly\", or use browser print.",
        "此请求已过期或已取消。请重新打开文档并点击“直接打印”，或使用浏览器打印。",
    ),
    "err_no_printers": (
        "لم يتم العثور على طابعة على هذا الكمبيوتر. تأكد من تثبيت الطابعة في ويندوز، أو استخدم طباعة المتصفح.",
        "No printer was found on this computer. Make sure the printer is installed in Windows, or use browser print.",
        "在此电脑上未找到打印机。请确认打印机已在 Windows 中安装，或使用浏览器打印。",
    ),
    "err_printer": (
        "الطابعة المختارة غير موجودة. اختر طابعة من القائمة.",
        "The chosen printer was not found. Choose a printer from the list.",
        "所选打印机不存在。请从列表中选择打印机。",
    ),
    "err_unsupported": (
        "الطباعة المباشرة تعمل على ويندوز فقط. استخدم طباعة المتصفح.",
        "Direct print works on Windows only. Use browser print.",
        "直接打印仅适用于 Windows。请使用浏览器打印。",
    ),
    "err_printed": (
        "أُرسل هذا المستند إلى الطابعة بالفعل. لا يُطبع مرتين من نفس الصفحة؛ إن احتجت نسخة أخرى فأعد فتح المستند واضغط «طباعة مباشرة».",
        "This document was already sent to the printer. It does not print twice from the same page; for another copy, open the document again and press \"Print directly\".",
        "此文档已发送到打印机。同一页面不会重复打印；如需另一份，请重新打开文档并点击“直接打印”。",
    ),
    "err_failed": (
        "تعذرت الطباعة. تأكد من أن الطابعة تعمل وأن برنامج فتح هذا النوع من الملفات مثبت، أو استخدم طباعة المتصفح.",
        "Printing failed. Make sure the printer is working and a program that opens this file type is installed, or use browser print.",
        "打印失败。请确认打印机正常工作，并已安装可打开此类文件的程序，或使用浏览器打印。",
    ),
}


def iter_triples():
    yield from TEXTS.values()


def catalogs() -> tuple[dict[str, str], dict[str, str]]:
    en: dict[str, str] = {}
    zh: dict[str, str] = {}
    for ar, e, z in iter_triples():
        en.setdefault(ar, e)
        zh.setdefault(ar, z)
    return en, zh


def t(key: str) -> str:
    return TEXTS[key][0]
