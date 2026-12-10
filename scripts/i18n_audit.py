"""Static i18n coverage audit for templates.

Extracts visible text nodes and translated attributes from every template,
classifies them by script, and checks catalog coverage in EN and ZH.
Read-only: prints a report, changes nothing.
"""
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

# The report names Arabic, Chinese and English strings, and a Windows console is cp1252: printing it there raised
# UnicodeEncodeError and the audit died before saying anything about the catalog. The same
# UTF-8 answer setup.ps1 already sets for its own Python step. Not a --check flag: the report has to print.
try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
except (AttributeError, ValueError):      # a captured or already-wrapped stream
    pass

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.i18n import EN, ZH, _translate_value  # noqa: E402
# The app registers each feature module's own TEXT table into EN/ZH when it starts (app/threeway_plugins.py).
# The audit imported only app.i18n, so every string registered that way looked untranslated: the three-source
# review screen was reported nine times over while it renders English and Chinese (9 Dec 2026).
import app.threeway_plugins as _plugins  # noqa: E402
from importlib import import_module as _import  # noqa: E402

# register_plugins() merges each feature module's TEXT into EN/ZH when the app starts; the audit builds the same
# catalog here so a string registered that way is not reported as missing.
for _name in _plugins.PLUGIN_MODULES:
    _text = getattr(_import(_name), "TEXT", None) or {}
    EN.update(_text.get("en", {}))
    ZH.update(_text.get("zh", {}))

TEMPLATES = Path(__file__).resolve().parent.parent / "app" / "templates"

AR = re.compile(r"[؀-ۿ]")
LAT = re.compile(r"[A-Za-z]")
CJK = re.compile(r"[一-鿿]")
JINJA = re.compile(r"\{\{.*?\}\}|\{%.*?%\}|\{#.*?#\}", re.S)
# A literal word inside <script> is invisible to both layers that keep a page pure: this audit skips script bodies,
# and translate_html only rewrites HTML text nodes. `/staff-actions` built a table row with the word "حذف" in a JS
# string and kept it on the English and Chinese pages , so the audit reads script bodies too.
SCRIPT_BODY = re.compile(r"<script\b[^>]*>(.*?)</script>", re.S | re.I)
SKIP_TAGS = {"script", "style", "textarea", "pre", "code"}
ATTRS = {"placeholder", "title", "aria-label"}


class Extractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip = []
        self.items = []  # (kind, raw_text)

    def handle_starttag(self, tag, attrs):
        if tag in SKIP_TAGS:
            self.skip.append(tag)
        for name, value in attrs:
            if value and name.lower() in ATTRS:
                self.items.append(("attr", value))

    def handle_startendtag(self, tag, attrs):
        for name, value in attrs:
            if value and name.lower() in ATTRS:
                self.items.append(("attr", value))

    def handle_endtag(self, tag):
        if self.skip and self.skip[-1] == tag:
            self.skip.pop()

    def handle_data(self, data):
        if not self.skip:
            self.items.append(("text", data))


def classify(s):
    return AR.search(s) is not None, LAT.search(s) is not None, CJK.search(s) is not None


def audit(templates_dir=None):
    """The five groups of strings this audit reports, for the templates in `templates_dir` (default: the repo's).

    Returned rather than printed so the gate below and its tests call the same measurement the report prints.
    """
    templates_dir = Path(templates_dir) if templates_dir else TEMPLATES
    missing_en = {}
    missing_zh = {}
    bilingual = {}
    latin_only = {}
    jinja_merged = {}
    arabic_in_script = {}
    placeholder = {"en": {}, "zh": {}}
    for tpl in sorted(templates_dir.glob("*.html")):
        source = tpl.read_text(encoding="utf-8")
        for body in SCRIPT_BODY.finditer(source):
            for word in AR.findall(body.group(1)):
                arabic_in_script.setdefault(tpl.name, set()).add("".join(AR.findall(body.group(1)))[:60])
                break
        # Remove Jinja comments; turn block tags into element boundaries so
        # if/elif/endif branches stay separate text nodes (as at runtime).
        source = re.sub(r"\{#.*?#\}", "", source, flags=re.S)
        # Drop Jinja blocks inside tags first (attribute conditionals), then
        # turn remaining text-level blocks into element boundaries.
        source = re.sub(r"<[^>]*>", lambda m: re.sub(r"\{%.*?%\}", "", m.group(0)), source, flags=re.S)
        # A <title> holds one text node, so a block tag inside it is not a boundary: inserting <br> there built a
        # string ("<br>\n<title text>\n<br>") that can never exist in a catalog, and the audit reported the page
        # title as missing in EN and ZH while the catalog had it (9 Dec 2026).
        def _flat_title(match):
            return re.sub(r"\{%.*?%\}", "", match.group(0), flags=re.S)
        source = re.sub(r"<title>.*?</title>", _flat_title, source, flags=re.S)
        source = re.sub(r"\{%.*?%\}", "\n<br>\n", source, flags=re.S)
        source = re.sub(r"\{\{.*?\}\}", "\x00VAR\x00", source, flags=re.S)
        ex = Extractor()
        ex.feed(source)
        for kind, raw in ex.items:
            core = raw.strip()
            if not core:
                continue
            # strip variable markers for classification, remember if merged
            no_jinja = core.replace("\x00VAR\x00", "").strip()
            has_jinja = "\x00VAR\x00" in core
            core = core.replace("\x00VAR\x00", "…")
            if not no_jinja:
                continue
            if no_jinja in {"—", "-", "·", "•", "/", "(", ")", ",", ".", ":", ".."}:
                continue
            ar, lat, cjk = classify(no_jinja)
            if ar:
                if has_jinja:
                    jinja_merged.setdefault(core, set()).add(tpl.name)
                if lat or cjk:
                    bilingual.setdefault(core, set()).add(tpl.name)
                # "label: value" nodes are translated at run time by their static label (the catalog key ends
                # with a colon), so a node with a variable counts as covered when no Arabic is left after that.
                for table, language, missing in ((EN, "en", missing_en), (ZH, "zh", missing_zh)):
                    covered = core in table
                    if not covered and has_jinja:
                        covered = AR.search(_translate_value(core.replace("…", "123"), language)) is None
                    if not covered:
                        missing.setdefault(core, set()).add(tpl.name)
                    elif AR.search(table[core]) if core in table else False:
                        # A key is not a translation: payroll_run.html's six carry-in sentences had a ZH entry that was
                        # the Arabic text copied over, so the gate said "every screen sentence has an entry" while a
                        # Chinese user read Arabic (review, 10 Dec 2026). The value has to be in the language it claims.
                        placeholder.setdefault(language, {}).setdefault(core, set()).add(tpl.name)
            elif lat and not has_jinja:
                latin_only.setdefault(core, set()).add(tpl.name)
            elif cjk and not has_jinja:
                latin_only.setdefault(core, set()).add(tpl.name)

    def dump(title, mapping, show_files=True, limit=400):
        print(f"\n===== {title} ({len(mapping)}) =====")
        for i, (text, files) in enumerate(sorted(mapping.items())):
            if i >= limit:
                print(f"... +{len(mapping) - limit} more")
                break
            where = ",".join(sorted(files))
            print(f"- {text!r}  [{where}]")

    return dict(missing_en=missing_en, missing_zh=missing_zh, bilingual=bilingual,
                jinja_merged=jinja_merged, latin_only=latin_only, arabic_in_script=arabic_in_script,
                placeholder_en=placeholder["en"], placeholder_zh=placeholder["zh"])


def report(result):
    """Print the whole audit: the two coverage groups first, then the three informational ones."""
    def dump(title, mapping):
        print(f"\n===== {title} ({len(mapping)}) =====")
        for i, (text, files) in enumerate(sorted(mapping.items())):
            if i >= 400:
                print(f"... +{len(mapping) - 400} more")
                break
            print(f"- {text!r}  [{','.join(sorted(files))}]")
    dump("ARABIC SOURCE MISSING EN", result["missing_en"])
    dump("ARABIC SOURCE MISSING ZH", result["missing_zh"])
    dump("BILINGUAL MIXED STRINGS (AR+LAT/CJK in one node)", result["bilingual"])
    dump("ARABIC MERGED WITH JINJA (won't exact-match)", result["jinja_merged"])
    dump("LATIN/CJK-ONLY STRINGS (rendered as-is in AR UI)", result["latin_only"])
    dump("ARABIC INSIDE <script> (never translated, never seen by the text-node pass)", result["arabic_in_script"])
    dump("CATALOG VALUE STILL ARABIC (the entry exists, the translation does not)", result["placeholder_zh"])
    dump("ENGLISH VALUE STILL ARABIC", result["placeholder_en"])


def check(result):
    """The gate: the sentences that still have no English or Chinese entry, as a list of (text, files, languages).

    Mo's rule (30 Nov 2026) is that every page is pure in its own language, so one missing entry is a failure, not a
    warning: this ran by eye once and the same defect came back with the next screen.
    """
    problems = []
    for text, files in sorted(result["missing_en"].items()):
        problems.append((text, sorted(files), "en"))
    for text, files in sorted(result["missing_zh"].items()):
        problems.append((text, sorted(files), "zh"))
    for text, files in sorted(result["arabic_in_script"].items()):
        problems.append((text, sorted(files), "script"))
    for language in ("en", "zh"):
        for text, files in sorted(result.get(f"placeholder_{language}", {}).items()):
            problems.append((text, sorted(files), f"{language}-still-arabic"))
    return problems


def main(argv=None):
    import sys
    args = list(sys.argv[1:] if argv is None else argv)
    result = audit()
    if "--check" in args:
        problems = check(result)
        if problems:
            print(f"i18n gate: {len(problems)} screen sentence(s) have no English or Chinese entry:")
            for text, files, language in problems:
                print(f"  [{language}] {text!r}  [{', '.join(files)}]")
            print("Add the missing entry to app/i18n.py (both languages) and run this again.")
            return 1
        print("i18n gate: every screen sentence has an English and a Chinese entry.")
        return 0
    report(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
