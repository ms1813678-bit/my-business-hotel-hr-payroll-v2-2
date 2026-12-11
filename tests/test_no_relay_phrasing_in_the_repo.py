"""The public repository does not name the coordinating agent in its relay phrasing.

Comments used to say "through Instinct", "relayed" or "Instinct chose". They describe a reporting chain between the
coordinator and the owner, and in a public repository they read as though a person called Instinct made the decision. The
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
RELAY = re.compile(
    r"through\s+Main\b|relayed\s+by\s+Main\b|relayed\s+via\s+Main\b|via\s+Main\b|\bby\s+Main\b"
    r"|\bMain's\b|\bMain\s+(?:chose|said|asked|confirmed|decided|ordered|instructed|withdrew|requires)\b"
)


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
            if RELAY.search(line):
                offenders.append(f"{name}:{number}: {line.strip()[:120]}")
    assert offenders == [], (
        "the repository is public: drop the relay phrase and keep the date (scripts/strip_relay_phrasing.py does it)\n"
        + "\n".join(offenders[:20]))
