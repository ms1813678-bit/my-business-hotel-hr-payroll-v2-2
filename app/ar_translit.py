"""Built-in offline Arabic -> Latin spelling of person names. Deterministic: no model, no network, never fails
on Arabic input and always returns Latin letters. A word list of common names gives the usual passport spelling;
every other word goes through letter rules (approximate, the admin can edit the English name afterwards)."""
from __future__ import annotations

import re
import unicodedata

NAMES = {
    "محمد": "Mohamed", "احمد": "Ahmed", "محمود": "Mahmoud", "مصطفى": "Mostafa", "علي": "Ali", "عمر": "Omar",
    "حسن": "Hassan", "حسين": "Hussein", "ابراهيم": "Ibrahim", "اسماعيل": "Ismail", "يوسف": "Youssef",
    "عثمان": "Osman", "خالد": "Khaled", "طارق": "Tarek", "ياسر": "Yasser", "كريم": "Karim", "امير": "Amir",
    "سامي": "Sami", "هاني": "Hany", "وائل": "Wael", "ايمن": "Ayman", "اسامه": "Osama", "ماهر": "Maher",
    "عادل": "Adel", "سعيد": "Said", "سيد": "Sayed", "السيد": "El Sayed", "صلاح": "Salah", "جمال": "Gamal",
    "كمال": "Kamal", "رمضان": "Ramadan", "عماد": "Emad", "هشام": "Hesham", "ايهاب": "Ehab", "شريف": "Sherif",
    "الشريف": "El Sherif", "ناصر": "Nasser", "منصور": "Mansour", "فتحي": "Fathy", "حمدي": "Hamdy",
    "عصام": "Essam", "رضا": "Reda", "هيثم": "Haitham", "بلال": "Bilal", "زياد": "Ziad", "مازن": "Mazen",
    "نبيل": "Nabil", "سمير": "Samir", "سمر": "Samar", "حسني": "Hosny", "حسنى": "Hosny",
    "عوض": "Awad", "عيد": "Eid", "عبده": "Abdou", "عطيه": "Attia", "ابو": "Abou", "ابوزيد": "Abouzeid",
    "فاطمه": "Fatma", "فاطمة": "Fatma", "عائشه": "Aisha", "عائشة": "Aisha", "مريم": "Mariam", "سارة": "Sara",
    "ساره": "Sara", "نورا": "Nora", "نورة": "Noura", "هبه": "Heba", "هبة": "Heba", "دعاء": "Doaa",
    "اسماء": "Asmaa", "امل": "Amal", "منى": "Mona", "مني": "Mona", "ندى": "Nada", "ندي": "Nada",
    "سلمى": "Salma", "سلمي": "Salma", "رحاب": "Rehab", "ايمان": "Eman", "امينه": "Amina", "امينة": "Amina",
    "زينب": "Zeinab", "خديجه": "Khadiga", "خديجة": "Khadiga", "ياسمين": "Yasmin", "رانيا": "Rania",
    "منال": "Manal", "سناء": "Sanaa", "شيماء": "Shaimaa", "هدى": "Hoda", "هدي": "Hoda", "ليلى": "Layla",
    "ليلي": "Layla", "نجلاء": "Naglaa", "وفاء": "Wafaa", "سهير": "Soheir", "علاء": "Alaa", "ضياء": "Diaa",
    "رباب": "Rabab", "رحمن": "Rahman", "رحيم": "Rahim", "عزيز": "Aziz", "زهراء": "Zahraa", "وليد": "Waleed", "فؤاد": "Fouad", "نجيب": "Naguib", "عزة": "Ezzat", "عزه": "Ezza", "عبد": "Abd", "الله": "Allah",
}
# Common Egyptian names the letter rules spelled wrong. Each one was measured on the generator before it was added
# (10 Dec 2026, from the Muse review): «سعاد» came out "Sad" on a bank document, «عبدالله» "Abadalalah",
# «اسلام» "Asalam", «عمرو» "Amaru", «اشرف» "Asharaf", «مروه» "Marua". A name that prints wrong on a salary certificate
# or a receipt is not a cosmetic defect, and the stored Latin name is what an admin uses to override this list.
NAMES.update({
    "سعاد": "Souad", "عبدالله": "Abdullah", "عبدالرحمن": "Abdelrahman", "عبدالعزيز": "Abdelaziz",
    "عبدالحميد": "Abdelhamid", "عبدالفتاح": "Abdelfattah", "عبدالمنعم": "Abdelmoneim", "عبدالستار": "Abdel Sattar",
    "عبدالناصر": "Abdel Nasser", "عبدالرازق": "Abdelrazek", "اسلام": "Islam", "عمرو": "Amr", "اشرف": "Ashraf",
    "مروه": "Marwa", "نهى": "Noha", "نهي": "Noha", "شادي": "Shady", "ماجد": "Maged", "هالة": "Hala",
    "هاله": "Hala", "نادية": "Nadia", "ناديه": "Nadia", "سامية": "Samia", "ساميه": "Samia", "فايزة": "Fayza",
    "فايزه": "Fayza", "سوزان": "Suzan", "ميرفت": "Mervat", "عبير": "Abeer", "صفاء": "Safaa", "غادة": "Ghada",
    "غاده": "Ghada", "نيفين": "Nevin", "انجي": "Engy", "بسمة": "Basma", "بسمه": "Basma", "رشا": "Rasha",
    # Measured on the generator again (10 Dec 2026): the same name written with its proper spelling still fell
    # through to the letter rules, so a certificate printed Marua, Ihia, Tah, Amana and Ataf. These are word
    # corrections in the right direction, not a wider dictionary: a name that is not here still goes through the rules.
    "مروة": "Marwa", "يحيى": "Yehia", "طه": "Taha", "امنة": "Amna", "امنه": "Amna", "آمنة": "Amna", "عاطف": "Atef",
    "سهام": "Seham", "منار": "Manar", "شيرين": "Sherine", "نرمين": "Nermin", "تامر": "Tamer", "مينا": "Mina",
    "بيشوي": "Bishoy", "جرجس": "Girgis", "مايكل": "Michael", "رامي": "Ramy", "باسم": "Bassem", "شعبان": "Shaban",
    "صابر": "Saber", "ايه": "Aya", "آية": "Aya", "اية": "Aya", "اسراء": "Esraa", "الاء": "Alaa", "هند": "Hend",
    "سلمى": "Salma", "مادونا": "Madonna", "مارينا": "Marina", "كيرلس": "Kirollos", "امجد": "Amgad", "اياد": "Iyad",
})
# Widened again on 11 Dec 2026 for the names that reach a bank on an English or Chinese sheet. Each line was measured
# on the generator first: the comment beside it is what the letter rules printed before the entry existed, and a name
# whose rules already spelled it right was left out rather than listed for nothing. A name that is not here still goes
# through the rules - the rules are approximate by design, and the stored Latin name is what HR overrides them with.
NAMES.update({
    "شروق": "Shorouk",        # Sharuq
    "نعمة": "Neama",          # Nama
    "صبري": "Sabry",          # Sabary
    "قنديل": "Qandil",        # Qanadil
    "هلال": "Helal",          # Halal (a different word altogether)
    "سليمان": "Soliman",      # Saliman
    "عبدالرحيم": "Abdelrahim",  # Abadalarahim
    "سيف": "Seif",            # Sif
    "ياسين": "Yassin",        # Iasin
    "حاتم": "Hatem",          # Hatam
    "معتز": "Moataz",         # Mataz
    "بدر": "Badr",            # Badar
    "وجدي": "Wagdy",          # Wagady
    "منير": "Mounir",         # Manir
    "حلمي": "Helmy",          # Halamy
    "عزمي": "Azmy",           # Azamy
    "طلعت": "Talaat",         # Talat
    "مروان": "Marwan",        # Maruan
    "ميرنا": "Mirna",         # Mirana
    "امنية": "Omnia",         # Amania
    "رقية": "Rokia",          # Raqia
    "هاجر": "Hager",          # Hagar
    "وسام": "Wessam",         # Wasam
    "ادهم": "Adham",          # Adaham
    "تيمور": "Taimour",       # Timur
    "يعقوب": "Yacoub",        # Iaqub
    "عبدالغني": "Abdelghany",  # Abadalaghany
    "عبدالوهاب": "Abdelwahab",  # Abadaluhab
    "سنية": "Saneya",         # Sania
    "فتحية": "Fathia",        # Fatahia
    "نوال": "Nawal",          # Nual
    "سعدية": "Saadia",        # Sadia
    "زكي": "Zaki",            # Zaky
    "شاكر": "Shaker",         # Shakar
    "علياء": "Aliaa",         # Alia
    "سامح": "Sameh",          # Samah
    "حازم": "Hazem",          # Hazam
    "حسام": "Hossam",         # Hasam
    "نادر": "Nader",          # Nadar
    "ممدوح": "Mamdouh",       # Mamaduh
    "سامر": "Samer",          # Samar
})
_CONS = {
    "ب": "b", "ت": "t", "ث": "th", "ج": "g", "ح": "h", "خ": "kh", "د": "d", "ذ": "z", "ر": "r", "ز": "z",
    "س": "s", "ش": "sh", "ص": "s", "ض": "d", "ط": "t", "ظ": "z", "ع": "a", "غ": "gh", "ف": "f", "ق": "q",
    "ك": "k", "ل": "l", "م": "m", "ن": "n", "ه": "h", "ء": "", "ئ": "e", "ؤ": "o",
}
# Common non-name words that show up in branch, department and bank names.
WORDS = {
    "بنك": "Bank", "مصرف": "Bank", "فندق": "Hotel", "شركة": "Company", "مؤسسة": "Foundation", "فرع": "Branch",
    "قسم": "Department", "مستشفى": "Hospital", "جامعة": "University", "مطار": "Airport",
}
_SHORT = {"\u064E": "a", "\u064F": "u", "\u0650": "i"}
_SKIP = set("\u064B\u064C\u064D\u0652\u0670\u0640")


def _fold(word: str) -> str:
    """Letters only, alef forms folded, so the word list matches however the name was typed."""
    word = "".join(c for c in word if c not in _SKIP and c not in _SHORT and c != "\u0651")
    return word.translate(str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا"}))


def _word(word: str) -> str:
    chars = list(unicodedata.normalize("NFC", word))
    out: list[str] = []
    n = len(chars)
    prev_vowel = True  # start of word counts as "after a vowel"
    i = 0
    while i < n:
        c = chars[i]
        last = i == n - 1 or all(x in _SKIP or x in _SHORT or x == "\u0651" for x in chars[i + 1:])
        if c == "\u0651":  # shadda doubles the previous consonant
            if out and out[-1] and out[-1][-1].isalpha():
                out.append(out[-1][-1])
            i += 1
            continue
        if c in _SHORT:
            if not prev_vowel or not out:
                out.append(_SHORT[c])
            prev_vowel = True
            i += 1
            continue
        if c in _SKIP:
            i += 1
            continue
        if c in "اأإآٱ":
            # An alef is "a" wherever it stands, at the start of the word too: the two branches here were identical,
            # which read as if the start of a word were special (review, 10 Dec 2026).
            out.append("a")
            prev_vowel = True
        elif c == "و":
            out.append("w" if (prev_vowel or not out) and not last else "u")
            prev_vowel = out[-1] != "w"
        elif c == "ي" or c == "ى":
            if c == "ى" and last:
                out.append("a")
                prev_vowel = True
            elif last and not prev_vowel:
                out.append("y")
                prev_vowel = True
            elif last:
                out.append("y")
            else:
                out.append("y" if prev_vowel and out else "i")
                prev_vowel = out[-1] != "y"
        elif c in ("ة",):
            out.append("a" if last else "t")
            prev_vowel = True
        elif c in _CONS:
            if not prev_vowel:  # two consonants in a row: the unwritten short vowel
                out.append("a")
            piece = _CONS[c]
            out.append(piece)
            prev_vowel = c == "ع" or c in ("ء",) and False
            prev_vowel = False
        else:
            i += 1
            continue
        i += 1
    text = "".join(out)
    text = re.sub(r"a{2,}", "a", text)
    return text.capitalize() if text else ""


def latin_name(employee) -> str:
    """The name a printed English or Chinese page carries: what HR typed, else the generated Latin spelling.

    Names are entered in Arabic and the Latin spelling is meant to appear in the English and Chinese pages
    (Mo, 1 Dec 12:59). The generator only ran in the suggestion flow, so an employee typed in Arabic only left the
    Latin field empty and a legal sheet printed a dash in the name field. A dash or a
    blank in a name field is never allowed on a printed page: when nothing is stored, the generator runs here.
    Falls back to the Arabic name only when the name has no Arabic letters to spell.
    """
    typed = (getattr(employee, "full_name_latin", None) or "").strip()
    if typed:
        return typed
    arabic = (getattr(employee, "full_name", None) or "").strip()
    return transliterate(arabic) or arabic


class LatinNameRequired(ValueError):
    """An English or Chinese document has no Latin spelling to print.

    10 Dec 2026: a bank will not accept a sheet in English that carries an Arabic name, so the document stops
    instead of printing one. The generator spells every Arabic name, so this fires only when there is nothing to
    spell (an empty or symbol-only name).
    """

    def __init__(self):
        super().__init__('املأ الاسم اللاتيني للموظف الأول، وبعدها اطبع المستند.')


def latin_spelling(full_name, typed=None) -> str:
    """The Latin name a printed English or Chinese document carries; '' when there is nothing printable.

    10 Dec 2026: the Latin name HR typed wins over the generator, the generator spells the Arabic name, and a
    name that carries no Arabic letters to spell is already Latin and prints as it stands. The Arabic spelling is
    never returned for an English or Chinese document, which is what the old fallback did.
    """
    typed = (typed or '').strip()
    if typed:
        return typed
    name = (full_name or '').strip()
    spelled = transliterate(name)
    if spelled:
        return spelled
    return name if re.search(r'[A-Za-z]', name) else ''


def spelled_name(stored, language: str, typed=None) -> str:
    """The name in that language: the Latin spelling on an English or Chinese page, the stored name on an Arabic one.

    One resolver for every page and every document (11 Dec 2026). It returns '' when an English or Chinese name has
    nothing to spell, and the caller decides what that means: a document refuses, a page cannot.
    """
    name = (stored or "").strip()
    if language not in ("en", "zh"):
        return name
    return latin_spelling(name, typed)


def document_person_name(item, language: str) -> str:
    """The name a document carries: the Latin spelling on an English or Chinese sheet, the Arabic on an Arabic one.

    Mo, 1 Dec 2026: the Latin spelling appears on the English and Chinese pages. A payroll item freezes the name it was
    paid under, and the Latin snapshot is only stored when HR typed one, so an employee entered in Arabic only reached
    the English register and payslip as Arabic. The frozen Arabic snapshot is spelled here.
    """
    name = spelled_name(getattr(item, "employee_name_snapshot", None), language,
                        getattr(item, "employee_name_latin_snapshot", None))
    if not name and language in ("en", "zh"):
        # An English or Chinese sheet never prints the Arabic name (10 Dec 2026): it stops and asks for the
        # Latin one instead. Nothing was printed and nothing was changed when this raises.
        raise LatinNameRequired()
    return name


def ui_person_name(stored, language: str, typed=None) -> str:
    """The name a page carries, spelled by the same resolver. A page never refuses: a name with nothing to spell
    prints as it is stored, because a refusal message that cannot name the employee is worse than a mixed script."""
    return spelled_name(stored, language, typed) or (stored or "").strip()


def transliterate(name: str) -> str:
    """Latin spelling of an Arabic person name. Always Latin letters; '' only for text with no Arabic letters."""
    words = [w for w in re.split(r"\s+", (name or "").strip()) if w]
    out: list[str] = []
    i = 0
    while i < len(words):
        folded = _fold(words[i])
        if folded == "عبد" and i + 1 < len(words):  # عبد الرحمن -> Abdelrahman, عبد الله -> Abdullah
            nxt = _fold(words[i + 1])
            if nxt == "الله":
                out.append("Abdullah"); i += 2; continue
            if nxt.startswith("ال") and len(nxt) > 2:
                rest = nxt[2:]
                out.append("Abdel" + (NAMES.get(rest) or _word(rest)).lower()); i += 2; continue
        if folded in NAMES:
            out.append(NAMES[folded])
        elif folded in WORDS:
            out.append(WORDS[folded])
        elif folded.startswith("ال") and len(folded) > 3:
            rest = folded[2:]
            out.append("El " + NAMES.get(rest, _word(rest)))
        else:
            out.append(_word(words[i]))
        i += 1
    result = " ".join(w for w in out if w)
    return result if re.search(r"[A-Za-z]", result) else ""
