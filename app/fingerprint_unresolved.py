"""Why a month cannot be registered from a fingerprint file, in the person's own words (11 Dec 2026).

`leave_return_register._derive` refused the whole month with one English sentence - "Unresolved original fingerprint
evidence blocks registration." - whenever the saved comparison did not bind every number in the file, and whenever the
file held a punch the parser could not read. HR read that against a whole month with no idea which employee to look at:
the reviewer proved it by sending the file with every employee's number and being refused, then trimming it to the bound
ones and passing.

The rule does not change: an unbound number still blocks the month. What changes is that the refusal names the numbers,
and says which of the two reasons applies - a number nobody bound, or a punch the parser could not read.
"""
from __future__ import annotations


class UnresolvedFingerprintEvidence(ValueError):
    """The month stays blocked; the numbers and the reason travel with the refusal so the screen can name them."""

    def __init__(self, unbound=(), unreadable=()):
        self.unbound = tuple(sorted({str(value) for value in unbound if value not in (None, "")}))
        self.unreadable = tuple(sorted({str(value) for value in unreadable if value not in (None, "")}))
        super().__init__("unresolved_original_fingerprint_evidence")


_LABELS = {
    "ar": {
        "unbound": "الشهر مش هيتسجل: أرقام في ملف البصمة مش مربوطة بموظف في المقارنة المحفوظة: {numbers}. "
                   "اربطها في المقارنة ثم أعد المحاولة.",
        "unreadable": "وفي نفس الملف بصمات مش مفهومة، وسببها: {reasons}. راجع الملف الأصلي قبل التسجيل.",
        "separator": "، ",
    },
    "en": {
        "unbound": "The month was not registered: these numbers in the fingerprint file are not bound to an employee in "
                   "the saved comparison: {numbers}. Bind them there and try again.",
        "unreadable": "The same file also holds punches that could not be read, because: {reasons}. Check the original "
                      "file before registering.",
        "separator": ", ",
    },
    "zh": {
        "unbound": "本月未登记：指纹文件中的这些号码在已保存的比对中没有绑定员工：{numbers}。请在比对中绑定后重试。",
        "unreadable": "同一文件还包含无法读取的打卡记录，原因是：{reasons}。登记前请核对原始文件。",
        "separator": "、",
    },
}


def sentences(exc, language: str) -> list[str]:
    """The refusal as the person reads it: which numbers, and why - one sentence per reason that applies."""
    labels = _LABELS.get(language, _LABELS["ar"])
    out = []
    if exc.unbound:
        out.append(labels["unbound"].replace("{numbers}", labels["separator"].join(exc.unbound)))
    if exc.unreadable:
        out.append(labels["unreadable"].replace("{reasons}", labels["separator"].join(exc.unreadable)))
    return out
