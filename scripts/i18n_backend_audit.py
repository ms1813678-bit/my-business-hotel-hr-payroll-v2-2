"""Static i18n gate for the strings the backend holds: refusals, audit action labels, sync conflict reasons.

The template audit (`scripts/i18n_audit.py`) reads what a page says. This gate reads what the code raises and labels, so a
refusal cannot reach the owner as a bare code, and a stored action or conflict code cannot reach a screen untranslated.

Nine groups, each with its own failure rule:

1. `refusal_codes`      every refusal code the backend raises needs an owner sentence, or an entry in
                        `app.refusal_messages.GENERIC_ON_PURPOSE` saying why it can never reach the owner.
2. `internal_texts`     the same for internal English refusal texts.
3. `http_details`       an Arabic HTTP error detail is rendered on the error page, so it needs English and Chinese;
                        a non-Arabic one is replaced by the handler's own sentence, so it is not user-facing.
4. `reason_sentences`   every sentence `app.ai_error_display._REASONS` maps to must have English and Chinese.
5. `action_labels`      every audit action code the backend writes needs a label, and every label needs English and
                        Chinese. `unlabelled_actions` names the codes that have no label at all.
6. `sync_conflicts`     the five sync conflict reasons need a label and English and Chinese.
7. `audit_reasons`      a reason code written into an AuditLog row needs a label in REASON_LABELS_AR for its action,
                        and that label needs English and Chinese.
8. `owner_sentences`    every sentence in `OWNER_MESSAGES` reaches a screen as a variable, so it needs English and
                        Chinese in the catalog.
9. `label_maps`         every Arabic value in a label map needs English and Chinese in the catalog. A dict of labels
                        raises no refusal and its values are not codes, so nothing else in this gate sees it:
                        `TYPE_LABELS_AR['installment'] = 'أقساط'` reached the owner as Arabic on the English and
                        Chinese screens. The map is found by shape, not by name: any dict whose
                        values are at least 80% Arabic needs an entry for each of them, whatever it is called. A map
                        that never prints its Arabic is listed in `NOT_PRINTED` with a reason, and an exclusion whose
                        map no longer exists fails the gate, so the list cannot quietly outlive its reason.

Read-only: parses the source and prints what it found.
"""
import ast
import re
import sys
from pathlib import Path

# The gate prints the Arabic it found. On a Windows console stdout is cp1252, so the report died with
# UnicodeEncodeError and the real message never appeared (Windows job, 10 Dec 2026). Reconfigured here, once,
# instead of at each print; guarded because a replaced stream need not support it.
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001, S110 - a stream without reconfigure still prints ASCII fine
    pass

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

ARABIC = re.compile(r"[؀-ۿ]")
CODE = re.compile(r"^[a-z][a-z0-9_]{2,}$")
ACTION_LITERAL = re.compile(r"""action\s*=\s*["']([a-z][a-z0-9_]+)["']""")
# `action=` is also argparse's option kind and a key in payload dicts that never reaches the audit log. Neither is an
# audit action code, so neither needs a label; they are listed here rather than matched by a rule that would also hide a
# real code.
NOT_AUDIT_ACTIONS = {
    "store_true", "store_false", "store", "append", "count", "extend",  # argparse option kinds
    "carry", "reverse", "zero",  # payload values: other_half_action / dict(action=...) inside a service result
}
CONST_ACTION = re.compile(r"""^([A-Z][A-Z0-9_]*)\s*=\s*["']([a-z][a-z0-9_]+)["']""", re.M)


def app_files(app_dir=None):
    return sorted(p for p in (Path(app_dir) if app_dir else ROOT / "app").rglob("*.py") if p.is_file())


def _owner_modules(app_dir=None):
    """Modules that can turn a raised text into an owner sentence: they call `owner_message`."""
    return [p for p in app_files(app_dir) if "owner_message" in p.read_text(encoding="utf-8")]


def raised_literals(path):
    """(line, kind, text) for every refusal text this module raises. kind is 'value' or 'detail'."""
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Raise) or not isinstance(node.exc, ast.Call):
            continue
        name = getattr(node.exc.func, "id", getattr(node.exc.func, "attr", ""))
        if name not in {"ValueError", "RuntimeError", "HTTPException", "RefusalError"}:
            continue
        kind = "detail" if name == "HTTPException" else "value"
        for arg in node.exc.args:
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                out.append((node.lineno, kind, arg.value))
        for kw in node.exc.keywords:
            if kw.arg == "detail" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                out.append((node.lineno, "detail", kw.value.value))
    return out


def action_codes(app_dir=None):
    """Every audit action code the backend writes, from `action="..."` and from module constants used that way."""
    codes = {}
    for path in app_files(app_dir):
        source = path.read_text(encoding="utf-8")
        for match in ACTION_LITERAL.finditer(source):
            code = match.group(1)
            if code in NOT_AUDIT_ACTIONS or code.endswith("_"):
                # `f"{action}_open_month"` style prefixes are built into real codes elsewhere; a bare prefix is not one.
                continue
            codes.setdefault(code, set()).add(path.name)
        constants = {name: value for name, value in CONST_ACTION.findall(source)}
        for name, value in constants.items():
            if re.search(rf"action\s*=\s*{name}\b", source):
                codes.setdefault(value, set()).add(path.name)
    return codes


def _module_catches_with_owner_message(path):
    """True when this module hands a caught refusal to `owner_message`, which is what keeps the raw text off the screen."""
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler):
            for inner in ast.walk(node):
                if isinstance(inner, ast.Call) and getattr(inner.func, "id", getattr(inner.func, "attr", "")) == "owner_message":
                    return True
    return False


def codes_from_constraint(source):
    """The reason codes a `reason IN (...)` check constraint allows, read from the constraint's own text."""
    match = re.search(r'"reason IN \(([^)]*)\)"', source)
    if not match:
        raise SystemExit("i18n backend gate: could not find the sync conflict reason constraint in app/models.py")
    return re.findall(r"'([a-z_]+)'", match.group(1))


def audit_reason_pairs(app_dir=None):
    """(action, reason) pairs written as constants into an AuditLog row, which is how three codes reached the screen raw."""
    pairs = {}
    for path in app_files(app_dir):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = getattr(node.func, "id", getattr(node.func, "attr", ""))
            if name != "AuditLog":
                continue
            keywords = {kw.arg: kw.value for kw in node.keywords}
            action, reason = keywords.get("action"), keywords.get("reason")
            if (isinstance(action, ast.Constant) and isinstance(action.value, str)
                    and isinstance(reason, ast.Constant) and isinstance(reason.value, str)):
                pairs.setdefault((action.value, reason.value), set()).add(f"{path.name}:{node.lineno}")
    return pairs


def sync_conflict_codes():
    """The reason codes a sync conflict row may hold: the check constraint in app/models.py is the one place that lists
    them, so the gate reads it instead of keeping a second copy that can drift."""
    return codes_from_constraint((ROOT / "app" / "models.py").read_text(encoding="utf-8"))


LABEL_MAP_NAME = re.compile(r"^[A-Z_]*_LABELS_AR$")

# Maps that hold Arabic and never print it. Each needs a reason a reader can check, and the gate fails when one of them
# stops existing: a stale exclusion does not hide a defect, but it does lie about what the gate covers.
NOT_PRINTED = {
    "app/ai_intent_router.py:FRANCO":
        "transliteration table the intent router matches typed Arabic against; never shown to anyone",
    "app/ai_agent.py:_SUMMARY_INSTRUCTIONS":
        "instructions sent to the model with the prompt, not wording the owner reads",
    "app/salary_words.py:_DUAL_TO_CONSTRUCT":
        "Arabic grammar table for the dual form of a written amount; feeds the amount in words, never printed itself",
    "app/schedule_workbook.py:WEEKDAYS_AR":
        "weekday names written into the Arabic weekly export workbook that the department manager fills in by hand",
}
LABEL_SHARE = 0.8      # a dict this Arabic is a label table, whatever it is called
LABEL_MINIMUM = 2      # TYPE_LABELS_AR holds two entries, and that map is what started this group


def label_map_values(app_dir=None):
    """Every Arabic value a label map holds, mapped to where it is written, plus the maps that were skipped by name.

    Read from the source, not from the imported modules: a map can live behind an import this gate does not make, and
    the point is to see the value where somebody wrote it. A map counts as a label table when it is named `*_LABELS_AR`
    or when its values are mostly Arabic, so a table called `part_labels` or `DONE_TEXT` is covered too. A map built by
    a comprehension is skipped; every map in this tree is a literal.
    """
    found, seen = {}, set()
    for path in app_files(app_dir):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                targets, value = node.targets, node.value
            elif isinstance(node, ast.AnnAssign):
                targets, value = [node.target], node.value
            else:
                continue
            if not isinstance(value, ast.Dict):
                continue
            values = {item.value for item in value.values
                      if isinstance(item, ast.Constant) and isinstance(item.value, str)}
            if len(values) < LABEL_MINIMUM:
                continue
            arabic = {value for value in values if ARABIC.search(value)}
            for target in targets:
                if not isinstance(target, ast.Name):
                    continue
                named = bool(LABEL_MAP_NAME.match(target.id))
                if not named and len(arabic) / len(values) < LABEL_SHARE:
                    continue
                try:
                    # Forward slashes only: the exclusion list is written that way, and on Windows `str(Path)` renders
                    # `app\ai_agent.py`, so every exclusion looked like a dead map and every value those maps hold
                    # looked untranslated. The gate passed on Linux and failed on the Windows runners for this alone.
                    where = f"{path.relative_to(ROOT).as_posix()}:{target.id}"
                except ValueError:
                    where = f"{path.as_posix()}:{target.id}"
                seen.add(where)
                for value in arabic:
                    found.setdefault(value, set()).add(where)
    return found, seen


def audit(app_dir=None):
    """The six groups for `app_dir` (default: this repository's app). The parameter exists so a test can point the gate
    at a directory holding one injected refusal and watch it fail."""
    # Every router merges its own TEXT into the catalog at import (app/i18n.py keeps one catalog, the feature modules
    # add to it). Checking the catalog without them reports values that are already translated as missing, which is how
    # this gate once called the schedule labels untranslated while the screen read English.
    try:
        from app import main as _main  # noqa: F401  imported for the TEXT merges its routers perform
    except Exception as exc:      # a tree that cannot import the app still gets the static groups
        print(f"note: app.main did not import ({exc}); label maps may look untranslated", file=sys.stderr)

    from app import i18n
    from app import refusal_messages as rm
    from app.audit_display import ACTION_LABELS
    from app.ai_error_display import _REASONS

    on_purpose = dict(getattr(rm, "GENERIC_ON_PURPOSE", {}))
    owner_messages = set(rm.OWNER_MESSAGES)

    from app.i18n import EN, ZH

    refusal_codes, internal_texts, http_details = {}, {}, {}
    owner_paths = set(_owner_modules(app_dir))
    for path in app_files(app_dir):
        # A detail raised anywhere reaches the error page, so every module is scanned for one; a refusal code only
        # counts in a module that can hand it to an owner sentence (`owner_message`). forms_routes.py was invisible to
        # this gate and shipped a 28-character Arabic 404 into the English and Chinese pages.
        in_owner_module = path in owner_paths
        catches = _module_catches_with_owner_message(path) if in_owner_module else False
        for line, kind, text in raised_literals(path):
            try:
                where = f"{path.relative_to(ROOT)}:{line}"
            except ValueError:
                where = f"{path}:{line}"
            if kind == "detail":
                # The error handler keeps an Arabic detail as the reason on the page, so it must be translatable;
                # any other detail is replaced by the handler's own localized sentence and never rendered.
                if ARABIC.search(text):
                    for language, table in (("en", EN), ("zh", ZH)):
                        if text not in table:
                            http_details.setdefault(text, set()).add(f"{where} ({language})")
                continue
            if not in_owner_module:
                continue
            if CODE.match(text):
                if text not in owner_messages and text not in on_purpose:
                    refusal_codes.setdefault(text, set()).add(where)
            elif not ARABIC.search(text) and text not in owner_messages and text not in on_purpose:
                internal_texts.setdefault(text, set()).add(where if catches else where + " (module never calls owner_message)")

    # `_REASONS` maps a key to (ar, en, zh); a falsy slot means "the key itself". So the effective value is what the
    # screen prints: an English or Chinese slot that falls back to an Arabic key is Arabic on that page.
    reason_sentences = {}
    for key, entry in _REASONS.items():
        if not isinstance(entry, (tuple, list)) or len(entry) != 3:
            reason_sentences.setdefault(key, set()).add("not an (ar, en, zh) triple")
            continue
        for language, value in zip(("ar", "en", "zh"), entry):
            printed = value or key
            if language == "ar":
                if not ARABIC.search(printed):
                    reason_sentences.setdefault(key, set()).add("no Arabic")
            elif ARABIC.search(printed):
                reason_sentences.setdefault(key, set()).add(f"{language} prints Arabic")

    action_labels = {}
    for code, label in ACTION_LABELS.items():
        for language, table in (("en", i18n.EN), ("zh", i18n.ZH)):
            if label not in table:
                action_labels.setdefault(code, set()).add(language)
    unlabelled_actions = {code: where for code, where in action_codes(app_dir).items() if code not in ACTION_LABELS}

    sync_conflicts = {}
    for code in sync_conflict_codes():
        label = ACTION_LABELS.get(code)
        if not label:
            sync_conflicts.setdefault(code, set()).add("no label")
            continue
        for language, table in (("en", i18n.EN), ("zh", i18n.ZH)):
            if label not in table:
                sync_conflicts.setdefault(code, set()).add(language)

    # Every owner sentence can reach a screen: the refusal routes pass it into the template as a variable, so it is
    # translated by the same catalog a literal template string uses. Checking one group of codes (reason_sentences)
    # while 97 sentences of OWNER_MESSAGES had no English or Chinese entry is how the gate stayed green on a red tree
    owner_sentences = {}
    for _code, sentence in rm.OWNER_MESSAGES.values():
        if not sentence:
            continue
        for language, table in (("en", i18n.EN), ("zh", i18n.ZH)):
            printed = table.get(sentence)
            if printed is None:
                owner_sentences.setdefault(sentence, set()).add(f"{language} missing")
            elif ARABIC.search(printed):
                owner_sentences.setdefault(sentence, set()).add(f"{language} prints Arabic")

    audit_reasons = {}
    from app.audit_display import REASON_LABELS_AR
    for (action, reason), where in audit_reason_pairs(app_dir).items():
        if not CODE.match(reason):
            # An English sentence stored as a reason is a different family (a sentence to translate, item 3 of the open
            # items). This group is about a bare code reaching the screen where a label belongs.
            continue
        label = REASON_LABELS_AR.get((action, reason))
        if not label:
            audit_reasons.setdefault(f"{action} / {reason}", set()).update(where)
            continue
        for language, table in (("en", i18n.EN), ("zh", i18n.ZH)):
            if label not in table:
                audit_reasons.setdefault(f"{action} / {reason}", set()).add(language)

    # A label map is the one place a screen prints wording the backend holds as data: nothing raises it, nothing lists
    # it as a code, so a value with no catalog entry is Arabic on every page and no group above notices.
    values, seen_maps = label_map_values(app_dir)
    label_maps = {}
    for value, where in values.items():
        if where <= set(NOT_PRINTED):
            continue          # every map that holds this value is on the not-printed list, with its reason
        for language, table in (("en", i18n.EN), ("zh", i18n.ZH)):
            printed = table.get(value)
            if printed is None:
                label_maps.setdefault(value, set()).update((where - set(NOT_PRINTED)) | {f"{language} missing"})
            elif ARABIC.search(printed):
                label_maps.setdefault(value, set()).add(f"{language} prints Arabic")
    # An exclusion whose map is gone, or whose name changed, would keep the gate quiet about nothing.
    for where, reason in NOT_PRINTED.items():
        if not reason.strip():
            label_maps.setdefault(f"exclusion {where}", set()).add("no reason written")
        elif where not in seen_maps:
            label_maps.setdefault(f"exclusion {where}", set()).add("map no longer exists")

    return dict(refusal_codes=refusal_codes, internal_texts=internal_texts, http_details=http_details,
                reason_sentences=reason_sentences, action_labels=action_labels,
                unlabelled_actions=unlabelled_actions, sync_conflicts=sync_conflicts,
                audit_reasons=audit_reasons, owner_sentences=owner_sentences, label_maps=label_maps)


def report(result):
    def dump(title, mapping):
        print(f"\n===== {title} ({len(mapping)}) =====")
        for i, (text, where) in enumerate(sorted(mapping.items())):
            if i >= 400:
                print(f"... +{len(mapping) - 400} more")
                break
            print(f"- {text!r}  [{', '.join(sorted(where))}]")
    dump("REFUSAL CODES WITHOUT AN OWNER SENTENCE OR A GENERIC_ON_PURPOSE REASON", result["refusal_codes"])
    dump("INTERNAL REFUSAL TEXTS NOT LISTED IN GENERIC_ON_PURPOSE", result["internal_texts"])
    dump("HTTP ERROR DETAILS WITH ARABIC AND NO EN/ZH", result["http_details"])
    dump("REASON SENTENCES MISSING EN/ZH", result["reason_sentences"])
    dump("ACTION LABELS MISSING EN/ZH", result["action_labels"])
    dump("ACTION CODES WITH NO LABEL", result["unlabelled_actions"])
    dump("SYNC CONFLICT CODES MISSING A LABEL OR EN/ZH", result["sync_conflicts"])
    dump("AUDIT REASON CODES MISSING A LABEL OR EN/ZH", result["audit_reasons"])
    dump("OWNER SENTENCES MISSING EN/ZH", result["owner_sentences"])
    dump("LABEL MAP VALUES MISSING EN/ZH", result["label_maps"])


def check(result):
    problems = []
    for group, items in result.items():
        for text, where in sorted(items.items()):
            problems.append((group, text, sorted(where)))
    return problems


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    result = audit()
    if "--check" in args:
        problems = check(result)
        if problems:
            print(f"i18n backend gate: {len(problems)} backend string(s) with no owner-facing wording:")
            for group, text, where in problems:
                print(f"  [{group}] {text!r}  [{', '.join(where)}]")
            return 1
        print("i18n backend gate: every refusal, action label and sync reason has owner-facing wording.")
        return 0
    report(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
