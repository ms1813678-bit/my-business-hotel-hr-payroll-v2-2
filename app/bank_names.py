"""Bank names for the salary certificate: the operator types Arabic once, the Latin name comes from here.

No model is involved and nothing blocks the issue. A listed bank gets its documented English name; any other bank is
transliterated, which is a Latin spelling of the same name rather than a guess at another language. A Chinese bank
name is never generated: the Chinese paragraph of the certificate uses the Latin name unless the operator types a
Chinese name on the review screen, so no wrong-language value is ever printed or stored.
"""
from __future__ import annotations

from app.ar_translit import transliterate

# Arabic name as typed -> documented English name. Well-known Egyptian banks only.
BANKS = {
    "البنك الأهلي المصري": "National Bank of Egypt",
    "بنك مصر": "Banque Misr",
    "بنك القاهرة": "Bank of Cairo",
    "البنك التجاري الدولي": "Commercial International Bank",
    "بنك الإسكندرية": "Bank of Alexandria",
    "بنك قطر الوطني الأهلي": "QNB Alahli",
    "بنك الإمارات دبي الوطني": "Emirates NBD",
    "بنك فيصل الإسلامي": "Faisal Islamic Bank of Egypt",
    "بنك التعمير والإسكان": "Housing and Development Bank",
    "البنك الزراعي المصري": "Egyptian Agricultural Bank",
    "البنك العربي الأفريقي الدولي": "Arab African International Bank",
    "بنك الاستثمار العربي": "Arab Investment Bank",
    "بنك البركة": "Al Baraka Bank",
    "بنك كريدي أجريكول": "Credit Agricole Egypt",
    "بنك أبو ظبي الإسلامي": "Abu Dhabi Islamic Bank",
    "البنك الأهلي الكويتي": "Al Ahli Bank of Kuwait",
    "بنك عودة": "Bank Audi",
    "بنك مصر إيران للتنمية": "Egyptian Iranian Development Bank",
}


def _key(text: str) -> str:
    folded = (text or "").strip()
    for arabic, plain in (("أ", "ا"), ("إ", "ا"), ("آ", "ا"), ("ة", "ه"), ("ى", "ي")):
        folded = folded.replace(arabic, plain)
    return " ".join(folded.split())


_INDEX = {_key(arabic): english for arabic, english in BANKS.items()}


def bank_latin(arabic: str) -> str:
    """Latin spelling of a bank name: the listed English name, otherwise a transliteration. Never empty for Arabic."""
    text = (arabic or "").strip()
    if not text:
        return ""
    return _INDEX.get(_key(text)) or transliterate(text)
