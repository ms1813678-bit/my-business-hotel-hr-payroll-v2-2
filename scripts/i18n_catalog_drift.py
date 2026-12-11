"""One sentence, several copies: the attendance reason table and the i18n catalog must read the same sentence.

The security-department refusal was fixed in the copy the screen reads and left stale in the other two, and 67 tests
stayed green (reviewer, 11 Dec 2026). A sentence that lives twice is compared here, in English and in Chinese, so the
next copy that goes stale fails the cycle instead of waiting for someone to notice.

The guarantee is exactly this: a sentence that lives in both places reads the same in both. It is NOT that every
reason sentence is translated. A sentence with no catalog entry is not compared, because the reason table carries its
own Arabic, English and Chinese and the screen still reads correctly - and 116 of the 139 codes have no entry at all
(measured 11 Dec 2026), which is a separate, larger gap. The limit that follows: rewording a sentence in the reason
table drops its catalog entry instead of failing here, so this gate never reports a sentence it cannot see. `refusal_messages.OWNER_MESSAGES` is not compared separately either - it
holds (short code, sentence) pairs keyed by the engine's own refusal text, and the sentence the security-department
screen reads is the same sentence the reason table owns, so it is compared through that entry.

Read-only. Exit 0 when every sentence reads the same in both catalogs; exit 1 and print the pairs that differ.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def drift_pairs(reasons=None, english=None, chinese=None):
    """Every (code, 'EN'|'ZH') whose sentence reads differently in the reason table and the i18n catalog."""
    from app import i18n
    from app.attendance_reasons import REASONS

    reasons = REASONS if reasons is None else reasons
    english = dict(i18n.EN) if english is None else english
    chinese = dict(i18n.ZH) if chinese is None else chinese

    drifted = set()
    for code, (arabic, english_text, chinese_text) in reasons.items():
        if arabic in english and english[arabic] != english_text:
            drifted.add((code, "EN"))
        if arabic in chinese and chinese[arabic] != chinese_text:
            drifted.add((code, "ZH"))
    return drifted


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    unknown = [argument for argument in argv if argument != "--check"]
    if unknown:
        print(f"unknown argument(s): {unknown}", file=sys.stderr)
        return 2
    drifted = drift_pairs()
    if not drifted:
        print("every reason sentence reads the same in the attendance table and the i18n catalog")
        return 0
    for code, language in sorted(drifted):
        print(f"{code} ({language})")
    print(f"{len(drifted)} sentence(s) read differently in two catalogs")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
