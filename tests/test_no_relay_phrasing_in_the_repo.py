"""The public repository does not name the coordinating agent in its relay phrasing.

Comments used to say "through Main", "relayed by Main" or "Main chose". They describe a reporting chain between the
coordinator and the owner, and in a public repository they read as though a person called Main made the decision. The
date is what carries the decision's weight and it stays; the chain does not (Instinct, 10 Dec 2026, on the owner's
standing rule that the repository is public).

The stripper is `scripts/strip_relay_phrasing.py`; this test is what stops the phrasing coming back.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# A lock file header and a .txt note sit in a public repository exactly like a comment does: the first version of
# this guard listed only code and markup and walked straight past requirements.lock.
TEXT_SUFFIXES = (".py", ".md", ".html", ".sh", ".yml", ".yaml", ".json", ".iss", ".css",
                 ".lock", ".txt", ".toml", ".cfg", ".ini")
# The stripper's own docstring has to name the phrases it removes, and its rules are the patterns themselves.
# The stripper and this test have to name the phrases they remove and forbid; every other file must not.
ALLOWED = {"scripts/strip_relay_phrasing.py", "tests/test_no_relay_phrasing_in_the_repo.py"}
# "the coordinator" says the same thing in a quieter voice: it tells a reader the work passes through a chain of
# coordination the project does not publish. Both shapes are banned, and the failure names the word it caught.
RELAY = re.compile(
    r"through\s+Main\b|relayed\s+by\s+Main\b|relayed\s+via\s+Main\b|via\s+Main\b|\bby\s+Main\b"
    r"|\bMain's\b|\bMain\s+(?:chose|said|asked|confirmed|decided|ordered|instructed|withdrew|requires)\b"
)
# Two more shapes, matched without regard to case: the role word, which says the same thing in a quieter voice, and the
# lower-case relay (""). "main's" alone is left alone: in the sync design "main" is the main device, a
# product term, and a case-insensitive ban on it would rewrite the product's own language (11 Dec 2026).
RELAY_ANY_CASE = re.compile(r"\bcoordinator\b|relayed\s+(?:by|via)\s+main\b", re.IGNORECASE)


def _tracked_text_files() -> list[str]:
    out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return [name for name in out.split() if name.endswith(TEXT_SUFFIXES) and name not in ALLOWED]


def test_no_file_names_the_coordinating_agent_in_relay_phrasing():
    offenders = []
    for name in _tracked_text_files():
        path = ROOT / name
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for number, line in enumerate(text.split("\n"), 1):
            hit = RELAY.search(line) or RELAY_ANY_CASE.search(line)
            if hit:
                offenders.append(f"{name}:{number}: [{hit.group(0)!r}] {line.strip()[:120]}")
    assert offenders == [], (
        "the repository is public: drop the relay phrase and keep the date (scripts/strip_relay_phrasing.py does it)\n"
        + "\n".join(offenders[:20]))


def test_the_stripper_never_rewrites_its_own_rules_or_this_test():
    """A tool that cleans itself with itself turns its rules into tautologies: the first run made rule 1 read
    "(item 4)" -> "(item 4)", rule 2 "the X" becomes "the X", and the docstring said the wrong word was banned
    (11 Dec 2026). The files that define and check the rule are skipped by path."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("strip_relay_phrasing", ROOT / "scripts/strip_relay_phrasing.py")
    strip = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(strip)

    assert "scripts/strip_relay_phrasing.py" not in set(strip.files())
    assert "tests/test_no_relay_phrasing_in_the_repo.py" not in set(strip.files())
    assert set(strip.RULE_DEFINING_FILES) == ALLOWED


def test_every_rule_still_names_a_real_change_and_never_bans_the_product_name():
    """The docstring is the rule, so it has to stay readable: each arrow carries a real before and after, and the word
    the script bans is the coordinator's, not the product's."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("strip_relay_phrasing", ROOT / "scripts/strip_relay_phrasing.py")
    strip = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(strip)

    doc = strip.__doc__ or ""
    arrows = [line for line in doc.split("\n") if "->" in line]
    assert arrows, "the rules lost their before/after examples"
    for line in arrows:
        left, right = line.split("->", 1)
        assert left.strip() != right.strip(), line
        assert "Main" in left, line
    assert "forbidden" not in doc.lower()
    assert "never say Instinct" not in doc and "never write Instinct" not in doc


def test_running_the_stripper_twice_changes_nothing_the_second_time():
    """Idempotent: a second pass over every file it manages must not touch a byte, or the repo drifts on every run."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("strip_relay_phrasing", ROOT / "scripts/strip_relay_phrasing.py")
    strip = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(strip)

    checked = 0
    for name in strip.files():
        path = ROOT / name
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        once = strip.rewrite_python(text) if name.endswith(".py") else "\n".join(
            strip.rewrite_line(line) for line in text.split("\n"))
        twice = strip.rewrite_python(once) if name.endswith(".py") else "\n".join(
            strip.rewrite_line(line) for line in once.split("\n"))
        assert twice == once, name
        checked += 1
    assert checked > 100, checked
