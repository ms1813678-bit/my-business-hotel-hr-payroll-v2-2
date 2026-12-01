"""Split bilingual 'Arabic / English' template strings into Arabic-only.

For every EN catalog key matching 'AR / EN' pattern:
  - replace the bilingual literal with the Arabic part in all templates
  - rekey EN and ZH catalog entries to the Arabic-only source
Prints collisions for review. Dry run by default; with --apply it rewrites templates and the app/i18n.py catalog blocks in place.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app.i18n import EN  # noqa: E402

PAT = re.compile(r"^(?P<ar>[^/]*[؀-ۿ][^/]*?)\s+/\s+(?P<en>[ -~]+)$")

def collect_pairs(en):
    pairs = {}
    for key in en:
        m = PAT.match(key)
        if m:
            pairs[key] = m.group("ar").strip()
    return pairs


def find_collisions(pairs, en):
    """Bilingual keys whose Arabic part already has its own catalog entry (kept as is, reported)."""
    return [(key, ar, en[ar], en[key]) for key, ar in sorted(pairs.items()) if ar in en]


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    apply = "--apply" in argv
    pairs = collect_pairs(EN)
    collisions = find_collisions(pairs, EN)
    if not apply:
        print(f"dry run: {len(pairs)} bilingual keys, {len(collisions)} collisions; nothing written. Pass --apply to rewrite templates and app/i18n.py in place.")
        for c in collisions:
            print("  COLLISION:", c)
        return

    # 1) templates: longest keys first to avoid partial-overlap replacement
    tpl_dir = ROOT / "app" / "templates"
    changed_tpl = {}
    for tpl in sorted(tpl_dir.glob("*.html")):
        src = tpl.read_text(encoding="utf-8")
        orig = src
        for key, ar in sorted(pairs.items(), key=lambda kv: len(kv[0]), reverse=True):
            src = src.replace(key, ar)
        if src != orig:
            tpl.write_text(src, encoding="utf-8")
            changed_tpl[tpl.name] = sum(1 for k in pairs if k in orig)

    # 2) catalogs: textual rekey inside app/i18n.py
    i18n_path = ROOT / "app" / "i18n.py"
    text = i18n_path.read_text(encoding="utf-8")


    def esc(s):
        return s.replace("\\", "\\\\").replace('"', '\\"')


    rekeyed = 0
    for key, ar in sorted(pairs.items()):
        if ar in EN and ar not in pairs:
            continue  # collision: keep existing Arabic-only entry
        old = '"' + esc(key) + '"'
        new = '"' + esc(ar) + '"'
        # rekey both catalog blocks (EN and ZH) textually
        count = text.count(old + ":")
        if count:
            text = text.replace(old + ":", new + ":")
            rekeyed += count

    i18n_path.write_text(text, encoding="utf-8")

    print(f"bilingual keys: {len(pairs)}")
    print(f"templates changed: {changed_tpl}")
    print(f"catalog rekeys: {rekeyed}")
    print(f"collisions kept as-is: {len(collisions)}")
    for c in collisions:
        print("  COLLISION:", c)


if __name__ == "__main__":
    main()
