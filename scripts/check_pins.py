"""Check the source pins a batch must keep true, and refresh them from the files themselves.

10 Dec 2026: two Windows jobs died on the same kind of mistake in one push. `verification/windows_integrated_candidate/
PRODUCT-SHA256.json` still pinned `app/attendance_import.py` at the hash it had before the lxml fix, and
`.github/workflows/windows-parser-candidate.yml` still pinned `verification/windows_parser_rev9/test_candidate.py` at
the hash it had before the docstring cleanup. Both were written by hand and nothing read them until CI did.

The pins live in two places, so this reads both:

* a manifest under `verification/` is a JSON object of path -> sha256. A key is resolved against the manifest's own
  directory first and the repository root second, because both shapes are in use (`README.md` beside the manifest,
  `app/attendance_import.py` from the root).
* a workflow pins a file with a literal hash on a `Get-FileHash ... $root/<name> ... -ne '<sha256>'` line, and three
  workflows also pin the manifest file itself that way.

Modes:
    --check [BASE]   fail when a file this batch changes has a pin that does not match it (default BASE:
                     origin/ui-overhaul). The batch is the commits above the merge base plus anything uncommitted.
    --all            check every pin in the repository, not only the batch's.
    --at-head        read each pinned file as the committed blob at HEAD, the way the Windows jobs do, instead of
                     reading the working tree.
    --write [BASE]   refresh the stale pins the same scope would report. A pin is rewritten only from a file that
                     exists: a missing file stops the run rather than being dropped from the pin.

Exit codes: 0 clean, 1 a pin does not match, 2 a pin cannot be read (missing file, unparsable manifest, no base ref).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

SHA256 = re.compile(r"^[0-9a-f]{64}$")
# `Get-FileHash $root/test_candidate.py -Algorithm SHA256).Hash.ToLower() -ne '<sha256>'`
WORKFLOW_PIN = re.compile(r"Get-FileHash\s+(?:-LiteralPath\s+)?\"?\$root/([^\"'\s)]+)\"?")
WORKFLOW_ROOT = re.compile(r"\$root\s*=\s*'([^']+)'")
WORKFLOW_HASH = re.compile(r"([0-9a-f]{64})")


class Pin:
    """One pinned file, and where the pin is written."""

    def __init__(self, where: str, path: str, pin: str, write):
        self.where = where          # "manifest:key" or "workflow:line"
        self.path = path            # repository-relative path of the pinned file
        self.pin = pin
        self.write = write          # callable(new_hash) that rewrites the pin in place


def git(*args, check=True):
    result = subprocess.run(["git", *args], capture_output=True, text=True, check=False)
    if check and result.returncode != 0:
        raise SystemExit(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    return result


def resolve(root: Path, manifest_dir: Path, key: str):
    """A manifest key as the file it pins: beside the manifest first, then from the repository root."""
    for candidate in (manifest_dir / key, root / key):
        if candidate.is_file():
            return candidate
    return None


def manifest_pins(root: Path):
    pins, unreadable = [], []
    for name in sorted(root.glob("verification/**/*.json")):
        try:
            data = json.loads(name.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        if not any(isinstance(v, str) and SHA256.match(v) for v in data.values()):
            continue
        relative = name.relative_to(root).as_posix()
        keys = list(data)
        for key, value in data.items():
            if not isinstance(value, str) or not SHA256.match(value):
                continue
            target = resolve(root, name.parent, key)
            if target is None:
                unreadable.append(f"{relative}: {key} is listed but no such file")
                continue
            pins.append(Pin(f"{relative}:{key}", target.relative_to(root).as_posix(), value,
                            _manifest_writer(name, keys, key)))
    return pins, unreadable


def _manifest_writer(manifest: Path, keys, key: str):
    """Rewrite one entry of a manifest, keeping every key and its order."""
    def write(new_hash: str):
        pairs = json.loads(manifest.read_text(encoding="utf-8"),
                           object_pairs_hook=lambda items: items)
        out = [(k, new_hash if k == key else v) for k, v in pairs]
        if [k for k, _ in out] != list(keys):
            raise SystemExit(f"{manifest}: key order changed while refreshing {key}")
        manifest.write_text(json.dumps(dict(out), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return write


def workflow_pins(root: Path):
    pins, unreadable = [], []
    for name in sorted(root.glob(".github/workflows/*.yml")):
        text = name.read_text(encoding="utf-8")
        found_root = WORKFLOW_ROOT.search(text)
        if not found_root:
            continue
        directory = found_root.group(1)
        lines = text.splitlines()
        for number, line in enumerate(lines, 1):
            if "Get-FileHash" not in line:
                continue
            match = WORKFLOW_PIN.search(line)
            hashed = WORKFLOW_HASH.search(line)
            if not match or not hashed:
                continue
            relative = (Path(directory) / match.group(1)).as_posix()
            target = root / relative
            if not target.is_file():
                unreadable.append(f"{name.relative_to(root)}:{number}: {relative} is pinned but missing")
                continue
            pins.append(Pin(f"{name.relative_to(root)}:{number}", relative, hashed.group(1),
                            _workflow_writer(name, number, hashed.group(1))))
    return pins, unreadable


def _workflow_writer(workflow: Path, number: int, old_hash: str):
    def write(new_hash: str):
        lines = workflow.read_text(encoding="utf-8").splitlines(keepends=True)
        if old_hash not in lines[number - 1]:
            raise SystemExit(f"{workflow}:{number} no longer holds the pin it was read from")
        lines[number - 1] = lines[number - 1].replace(old_hash, new_hash)
        workflow.write_text("".join(lines), encoding="utf-8")
    return write


def digest(root: Path, relative: str, at_head: bool) -> str:
    """The file's sha256, from the working tree or from the committed blob the Windows jobs read."""
    if at_head:
        blob = subprocess.run(["git", "cat-file", "blob", f"HEAD:{relative}"], capture_output=True,
                              check=False)
        if blob.returncode != 0:
            raise SystemExit(f"{relative}: no committed blob at HEAD to hash")
        return hashlib.sha256(blob.stdout).hexdigest()
    return hashlib.sha256((root / relative).read_bytes()).hexdigest()


def batch_files(root: Path, base: str):
    """The files this batch touches: everything above the merge base, plus anything uncommitted."""
    if git("rev-parse", "--verify", "--quiet", base, check=False).returncode != 0:
        raise SystemExit(f"{base}: no such ref, so the batch cannot be worked out (fetch first, or pass a ref)")
    committed = git("diff", "--name-only", f"{base}...HEAD").stdout.split()
    working = (git("diff", "--name-only", "HEAD").stdout.split()
               + git("diff", "--name-only", "--cached").stdout.split()
               + git("ls-files", "--others", "--exclude-standard").stdout.split())
    return set(committed) | set(working)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Check or refresh the committed source pins.")
    parser.add_argument("base", nargs="?", default="origin/ui-overhaul", help="the batch's base ref")
    parser.add_argument("--check", action="store_true", help="report pins that do not match (default)")
    parser.add_argument("--all", action="store_true", help="check every pin, not only the batch's")
    parser.add_argument("--at-head", action="store_true", help="hash the committed blob at HEAD")
    parser.add_argument("--write", action="store_true", help="refresh the pins the same scope would report")
    args = parser.parse_args(argv)

    root = Path(git("rev-parse", "--show-toplevel").stdout.strip())

    def collect():
        """Every pin as it stands on disk now: the manifests are re-read, not remembered."""
        found, broken = manifest_pins(root)
        more, more_broken = workflow_pins(root)
        return found + more, broken + more_broken

    scope = None if args.all else batch_files(root, args.base)

    def stale_now():
        pins, unreadable = collect()
        in_scope = [pin for pin in pins if scope is None or pin.path in scope]
        stale = [(pin, digest(root, pin.path, args.at_head)) for pin in in_scope]
        return pins, in_scope, [(pin, actual) for pin, actual in stale if actual != pin.pin], unreadable

    if args.write:
        if args.at_head:
            raise SystemExit("--write cannot hash at HEAD: there is nothing to read a new hash from")
        # A manifest can be pinned inside another manifest (PRODUCT-SHA256.json inside SOURCE-SHA256.json), so
        # writing one pin changes a file that another pin covers. One pass computed every hash before writing any,
        # which left the manifest-of-a-manifest stale and a single `--write` handed back a tree that `--check` still
        # failed (reviewer, 11 Dec 2026). Each pass re-reads the manifests and repeats until a pass finds nothing.
        refreshed = 0
        passes = 0
        while True:
            passes += 1
            pins, in_scope, stale, unreadable = stale_now()
            if not stale:
                break
            if passes > 10:
                raise SystemExit("the pins did not settle in 10 passes; something is rewriting a pinned file")
            for pin, actual in stale:
                pin.write(actual)
                print(f"refreshed: {pin.path} {pin.pin[:8]} -> {actual[:8]} ({pin.where})")
            refreshed += len(stale)
        print(f"{refreshed} pin(s) refreshed in {passes} pass(es), {len(in_scope)} in scope, "
              f"{len(pins)} in the repository")
        return 1 if unreadable else 0

    pins, in_scope, stale, unreadable = stale_now()

    for pin, actual in stale:
        print(f"stale: {pin.path} pinned {pin.pin} in {pin.where}, file is {actual}", file=sys.stderr)
    for problem in unreadable:
        print(f"unreadable: {problem}", file=sys.stderr)
    where = "every pin" if scope is None else f"the {len(scope)} file(s) in this batch"
    print(f"{len(in_scope)} pin(s) checked against {where}, {len(stale)} stale, {len(unreadable)} unreadable")
    return 2 if unreadable else (1 if stale else 0)


if __name__ == "__main__":
    raise SystemExit(main())
