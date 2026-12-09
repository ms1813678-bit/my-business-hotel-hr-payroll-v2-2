"""Regenerate PRODUCT-SHA256.json from the files it already lists.

Main, 9 Dec 2026: a pin file written by hand is a promise nobody checks. This script is the only door: it reads the pin
file beside it, hashes each listed file as it stands in the repository, and writes the same keys back in the same order.
An approved change to a listed file is then a one-command refresh, and the pin keeps meaning something.

Usage:
    python verification/windows_integrated_candidate/refresh_product_pin.py [--repo PATH] [--check]

--check verifies without writing (exit 1 when a pin is stale), so CI can use it as a guard.
Exit codes: 0 ok, 1 stale pin in --check mode, 2 a listed file is missing or listed twice.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

PIN_FILE = Path(__file__).with_name("PRODUCT-SHA256.json")
SOURCE_FILE = Path(__file__).with_name("SOURCE-SHA256.json")


def read_pins(path):
    """The pin file as an ordered list of (relative path, pin), refusing a path listed twice."""
    pairs = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=lambda items: items)
    seen, out = set(), []
    for rel, pin in pairs:
        if rel in seen:
            raise SystemExit(f"{rel}: listed twice in {path.name}")
        seen.add(rel)
        out.append((rel, pin))
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description="Regenerate the Windows candidate product pin.")
    parser.add_argument("--repo", default=str(PIN_FILE.parents[2]), help="repository root (default: two levels up)")
    parser.add_argument("--check", action="store_true", help="verify only; exit 1 when a pin is stale")
    args = parser.parse_args(argv)

    repo = Path(args.repo).resolve()
    pins = read_pins(PIN_FILE)
    if not pins:
        raise SystemExit(f"{PIN_FILE.name}: no entries")

    missing = [rel for rel, _ in pins if not (repo / rel).is_file()]
    if missing:
        for rel in missing:
            print(f"missing: {rel}", file=sys.stderr)
        raise SystemExit(2)

    refreshed = [(rel, hashlib.sha256((repo / rel).read_bytes()).hexdigest()) for rel, _ in pins]
    stale = [(rel, pin, new) for (rel, pin), (_, new) in zip(pins, refreshed) if pin != new]

    if args.check:
        for rel, pin, new in stale:
            print(f"stale: {rel} {pin} -> {new}", file=sys.stderr)
        return 1 if stale else 0

    PIN_FILE.write_text(json.dumps(dict(refreshed), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for rel, _pin, _new in stale:
        print(f"refreshed: {rel}")
    print(f"{PIN_FILE.name}: {len(refreshed)} entries")

    # SOURCE-SHA256.json pins this file too (the pin of the pin). Leaving that entry behind would report the refresh
    # itself as a stale pin, which is exactly the hand-made gap this script exists to close.
    source = json.loads(SOURCE_FILE.read_text(encoding="utf-8"))
    key = str(PIN_FILE.relative_to(repo)) if PIN_FILE.is_relative_to(repo) else None
    if key and key in source:
        source[key] = hashlib.sha256(PIN_FILE.read_bytes()).hexdigest()
        SOURCE_FILE.write_text(json.dumps(source, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"{SOURCE_FILE.name}: entry for {key} refreshed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
