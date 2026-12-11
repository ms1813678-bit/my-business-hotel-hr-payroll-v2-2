"""Remove the relay phrasing that names the coordinating agent, keeping every date and every real owner.

The repository is public. Comments that say "through Main", "relayed by Main" or "Main chose" describe a reporting
chain between the coordinator and the owner, and they read as though a person called Main made the decision. The date
is the part that carries the decision's weight, so it stays; the chain does not.

In Python files only comments and docstrings are touched: a string literal can be data ("Main After" is a value in a
sync scenario), and rewriting one would change behaviour rather than prose. In other text files the whole line is
prose, so the whole line is rewritten.

Rules, in order:
  1. A parenthetical that only carried the relay loses it and keeps what else it had: "(through Main, item 4)" -> "(item 4)".
  2. "Main's X" becomes "the X", except "Main's word", which is the go-ahead.
  3. A sentence where the coordinator chose or said something names Instinct instead.
  4. Anything left that is the coordinator becomes "Instinct"; anything that is not (the main device, the main branch)
     is left alone and listed.

Run with --apply to write, without it to report only.
"""
from __future__ import annotations

import collections
import io
import re
import subprocess
import sys
import tokenize

TEXT_SUFFIXES = (".py", ".md", ".html", ".sh", ".yml", ".yaml", ".json", ".iss", ".css")

# Not the coordinator: the sync role, the branch, a UI label. Left exactly as written.
NOT_THE_COORDINATOR = re.compile(
    r"Main device|Main Branch|Main Was Off|Main After|main device|main branch", re.IGNORECASE)

RULES = [
    # 1. parentheticals that carried the relay
    (re.compile(r"\(\s*(?:through|via|relayed by|relayed via|by)\s+Main\s*\)"), ""),
    (re.compile(r"\(\s*(?:through|via|relayed by|relayed via|by)\s+Main\s*,\s*"), "("),
    (re.compile(r"\(\s*Main\s*,\s*"), "("),
    (re.compile(r"\(\s*Main\s*\)"), ""),
    # the relay named without brackets
    (re.compile(r",?\s+(?:through|via|relayed by|relayed via)\s+Main\b(?!\s*\d)"), ""),
    (re.compile(r"\b(?:through|via|relayed by|relayed via)\s+Main\s+(?=\d)"), ""),
    (re.compile(r"\s+by\s+Main\b"), ""),
    (re.compile(r"\bMain\s*,\s*(?=\d)"), ""),          # "Main, 10 Dec 2026" -> "10 Dec 2026"
    (re.compile(r"\bMain\s+(?=\(?\d{1,2}\s+\w{3}\s+\d{4})"), ""),   # "Main 10 Dec 2026" -> "10 Dec 2026"
    # 2. possessives
    (re.compile(r"\bMain's word\b"), "the go-ahead"),
    (re.compile(r"\bMain's\b"), "the"),
    # The same rule for the role word, which says the same thing in a quieter voice: "relayed by the coordinator" names
    # a chain of coordination the repository does not publish either (11 Dec 2026).
    (re.compile(r"\(\s*(?:relayed by|relayed via|via|through|by|as)\s+the coordinator\s*\)", re.IGNORECASE), ""),
    (re.compile(r",?\s*(?:relayed by|relayed via|via|through)\s+the coordinator\b", re.IGNORECASE), ""),
    (re.compile(r"\bthe coordinator's\b", re.IGNORECASE), "the"),
    (re.compile(r"\bthe coordinator\b", re.IGNORECASE), "Instinct"),
    # 3. the coordinator as the one who chose or said
    (re.compile(r"\bMain\b(?=\s+(?:chose|said|asked|confirmed|decided|deleted|requires|instructed|ordered|measured|"
                r"found|read|corrected|withdrew|wants|needs|is|was|has|had|keeps|took|renamed|relayed))"),
     "Instinct"),
]

# The same phrasing in lower case ("relayed by main", "main's decision") is the same statement, and a case-sensitive
# scan read the repository as clean while twenty lines still named the chain (11 Dec 2026). Only the relay shapes are
# matched in lower case: a blanket ignore-case turned ordinary words like "main window" into the agent's name.
LOWER_RELAY = [
    (re.compile(r",?\s*relayed\s+(?:by|via)\s+main\b", re.IGNORECASE), ""),
    (re.compile(r"\b(?:assigned|recorded|chosen|decided)\s+by\s+main\b", re.IGNORECASE), ""),
]
RULES = RULES + LOWER_RELAY

# Only ever applied to a line the relay rules changed, so no real parenthesis in working code is rewritten.
TIDY = [
    (re.compile(r"\(\s*[;,:]\s*"), "("),
    (re.compile(r"[\s,;]+\)"), ")"),
    (re.compile(r"\(\s+"), "("),
]

DATE = re.compile(r"\b\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\w*\s+\d{4}|\b\d{1,2}:\d{2}\b|\b\d{4}-\d{2}-\d{2}\b")


def rewrite(line: str) -> str:
    changed = False
    for pattern, replacement in RULES:
        new = pattern.sub(replacement, line)
        changed = changed or new != line
        line = new
    if not changed:
        return line
    for pattern, replacement in TIDY:
        line = pattern.sub(replacement, line)
    return line


def rewrite_line(line: str) -> str:
    """Rewrite one line, refusing if a date would disappear."""
    protected = []

    def _hold(match, kept=protected):
        kept.append(match.group(0))
        return f"\x00{len(kept) - 1}\x00"

    masked = NOT_THE_COORDINATOR.sub(_hold, line)
    new = re.sub(r"\bMain\b", "Instinct", rewrite(masked))
    for index, kept in enumerate(protected):
        new = new.replace(f"\x00{index}\x00", kept)
    if sorted(DATE.findall(line)) != sorted(DATE.findall(new)):
        return line
    return new


def _docstring_spans(source: str) -> list[tuple[int, int, int, int]]:
    """(start_row, start_col, end_row, end_col) for every docstring, 1-based rows as tokenize reports them."""
    spans = []
    tree = None
    try:
        import ast
        tree = ast.parse(source)
    except SyntaxError:
        return spans
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = getattr(node, "body", [])
            if body and isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], "value", None), ast.Constant) \
                    and isinstance(body[0].value.value, str):
                value = body[0].value
                spans.append((value.lineno, value.col_offset, value.end_lineno, value.end_col_offset))
    return spans


def rewrite_python(source: str) -> str:
    """Comments and docstrings only: a string literal may be data."""
    spans = _docstring_spans(source)
    lines = source.split("\n")
    in_doc = collections.defaultdict(bool)
    for start_row, _sc, end_row, _ec in spans:
        for row in range(start_row, end_row + 1):
            in_doc[row] = True

    comment_rows = {}
    try:
        for token in tokenize.generate_tokens(io.StringIO(source).readline):
            if token.type == tokenize.COMMENT:
                comment_rows.setdefault(token.start[0], []).append(token)
    except (tokenize.TokenError, IndentationError):
        return source

    out = list(lines)
    for row, tokens in comment_rows.items():
        line = out[row - 1]
        for token in reversed(tokens):
            start, end = token.start[1], token.end[1]
            text = line[start:end]
            new = rewrite_line(text)
            line = line[:start] + new + line[end:]
        out[row - 1] = line
    for row in in_doc:
        if row in comment_rows:
            continue
        out[row - 1] = rewrite_line(out[row - 1])
    return "\n".join(out)


# The file that defines a rule has to be able to name the word the rule forbids, and so does the file that checks it.
# Stripping these two rewrote the rules into tautologies ("(item 4)" -> "(item 4)", "the X" becomes "the X") and made
# the docstring say the wrong word was banned (11 Dec 2026). They are skipped by path, not by an allowlist entry.
RULE_DEFINING_FILES = frozenset({
    "scripts/strip_relay_phrasing.py",
    "tests/test_no_relay_phrasing_in_the_repo.py",
})


def files() -> list[str]:
    tracked = subprocess.run(["git", "ls-files"], capture_output=True, text=True, check=False).stdout.split()
    return [name for name in tracked if name.endswith(TEXT_SUFFIXES) and name not in RULE_DEFINING_FILES]


def main() -> int:
    apply = "--apply" in sys.argv
    changed_lines = 0
    changed_files = 0
    for name in files():
        try:
            with open(name, encoding="utf-8") as handle:
                text = handle.read()
        except (OSError, UnicodeDecodeError):
            continue
        if "Main" not in text:
            continue
        if name.endswith(".py"):
            new_text = rewrite_python(text)
        else:
            new_text = "\n".join(rewrite_line(line) for line in text.split("\n"))
        if new_text == text:
            continue
        changed_files += 1
        changed_lines += sum(1 for a, b in zip(text.split("\n"), new_text.split("\n")) if a != b)
        if apply:
            with open(name, "w", encoding="utf-8") as handle:
                handle.write(new_text)
    print(f"lines changed: {changed_lines} in {changed_files} files{' (applied)' if apply else ' (dry run)'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
