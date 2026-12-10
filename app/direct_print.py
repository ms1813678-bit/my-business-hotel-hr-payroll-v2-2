"""Direct printing from the hotel laptop (optional, off by default; DIRECT_PRINT_ENABLED=true turns it on).

Local only: no network, no cloud, no new dependency. A document the program already produced (PDF, DOCX or XLSX) is staged in
var/print-spool, the user confirms on one page, and only then is it sent to a Windows printer. Browser printing (window.print) is
never replaced: when this is off or fails, the old buttons and downloads still work.

Windows printing, in order: SumatraPDF if the laptop already has it (PDF only, free, not bundled), else the registered
application's "PrintTo" verb through PowerShell (PDF reader, Word/WPS, Excel). Every command is an argument list (no shell string);
the file path and printer name reach PowerShell through environment variables, never through the command text.
Windows behavior cannot run on Linux CI: tests use an injected runner.
"""
from __future__ import annotations

import io
import json
import os
import re
import secrets
import subprocess
import sys
import time
import zipfile
from pathlib import Path

SPOOL_DIR = Path("var") / "print-spool"
MAX_BYTES = 25 * 1024 * 1024
PENDING_TTL = 10 * 60      # a staged file nobody confirmed
PRINTED_TTL = 3 * 60       # PrintTo returns before the viewer has read the file, so the file stays a little while
TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{20,64}$")
BAD_PRINTER = re.compile(r'[\x00-\x1f"]')  # a quote would break the PrintTo argument list
KINDS = {"pdf": ".pdf", "docx": ".docx", "xlsx": ".xlsx"}
PRINTTO_SCRIPT = (
    "Start-Process -FilePath $env:MYHR_PRINT_FILE -Verb PrintTo "
    "-ArgumentList ('\"' + $env:MYHR_PRINT_PRINTER + '\"') -WindowStyle Hidden"
)
LIST_SCRIPT = "Get-CimInstance Win32_Printer | Select-Object Name,Default | ConvertTo-Json -Compress"


class PrintError(ValueError):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def detect_kind(data: bytes) -> str:
    """pdf, docx or xlsx by content, never by a file name. Anything else, and any macro-capable package, is refused."""
    if not data or len(data) > MAX_BYTES:
        raise PrintError("size")
    if data[:5] == b"%PDF-":
        return "pdf"
    if data[:2] == b"PK":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as package:
                names = set(package.namelist())
        except zipfile.BadZipFile:
            raise PrintError("type")
        if "[Content_Types].xml" not in names or any(n.lower().endswith("vbaproject.bin") for n in names):
            raise PrintError("type")
        if any(n.startswith("word/") for n in names) and "word/document.xml" in names:
            return "docx"
        if any(n.startswith("xl/") for n in names) and "xl/workbook.xml" in names:
            return "xlsx"
    raise PrintError("type")


def clean_name(name: str | None) -> str:
    base = os.path.basename((name or "").replace("\\", "/"))
    base = re.sub(r"[\x00-\x1f\x7f<>\"|?*]", "", base).strip()
    return base[:100] or "document"


def stage(data: bytes, name: str | None, *, spool: Path = SPOOL_DIR, now: float | None = None,
          admin_id: int | None = None) -> str:
    kind = detect_kind(data)
    spool.mkdir(parents=True, exist_ok=True)
    sweep(spool=spool, now=now)
    token = secrets.token_urlsafe(24)
    (spool / (token + KINDS[kind])).write_bytes(data)
    meta = {"name": clean_name(name), "kind": kind, "created": now if now is not None else time.time(),
            "printed": None, "admin_id": admin_id}
    (spool / (token + ".json")).write_text(json.dumps(meta), encoding="utf-8")
    return token


_ANY_ACCOUNT = object()


def load(token: str, *, spool: Path = SPOOL_DIR, now: float | None = None,
         admin_id: object = _ANY_ACCOUNT) -> dict | None:
    """The staged job (name, kind, path) or None when unknown, expired or staged by another account."""
    if not isinstance(token, str) or not TOKEN_RE.match(token):
        return None
    sweep(spool=spool, now=now)
    try:
        meta = json.loads((spool / (token + ".json")).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    path = spool / (token + KINDS.get(meta.get("kind"), ".bin"))
    if meta.get("kind") not in KINDS or not path.is_file():
        return None
    staged_by = meta.get("admin_id")
    if admin_id is not _ANY_ACCOUNT and staged_by is not None and staged_by != admin_id:
        # A job staged by one account is never printed, cancelled or listed by another.
        return None
    return {**meta, "path": path, "token": token}


def discard(token: str, *, spool: Path = SPOOL_DIR) -> None:
    if not isinstance(token, str) or not TOKEN_RE.match(token):
        return
    for suffix in (".json", *KINDS.values()):
        try:
            (spool / (token + suffix)).unlink()
        except OSError:
            pass


def sweep(*, spool: Path = SPOOL_DIR, now: float | None = None) -> int:
    """Delete expired jobs. Called on every stage and load; also safe to call at start-up."""
    current = now if now is not None else time.time()
    removed = 0
    if not spool.is_dir():
        return 0
    for meta_path in spool.glob("*.json"):
        token = meta_path.stem
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            printed = meta.get("printed")
            expired = (printed is not None and current - printed > PRINTED_TTL) or current - meta.get("created", 0) > PENDING_TTL + (PRINTED_TTL if printed else 0)
        except (OSError, ValueError):
            expired = True
        if expired:
            discard(token, spool=spool)
            removed += 1
    for path in spool.iterdir():
        if path.suffix.lower() in set(KINDS.values()) and not (spool / (path.stem + ".json")).is_file():
            try:
                old = current - path.stat().st_mtime > PENDING_TTL
            except OSError:
                continue
            if old:
                try:
                    path.unlink()
                    removed += 1
                except OSError:
                    pass
    return removed


def is_windows() -> bool:
    return sys.platform.startswith("win")


def default_runner(args, *, env=None, timeout=60):
    return subprocess.run(args, env=env, timeout=timeout, capture_output=True, text=True, shell=False,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def list_printers(*, runner=default_runner, windows: bool | None = None) -> list[dict]:
    """[{name, default}] from Windows (CIM, no admin). Empty off Windows or on any error: the caller then offers browser print."""
    if not (is_windows() if windows is None else windows):
        return []
    try:
        done = runner(["powershell", "-NoProfile", "-NonInteractive", "-Command", LIST_SCRIPT], timeout=20)
        if done.returncode != 0:
            return []
        data = json.loads(done.stdout or "[]")
    except (OSError, ValueError, subprocess.SubprocessError):
        return []
    if isinstance(data, dict):
        data = [data]
    out = []
    for row in data if isinstance(data, list) else []:
        name = row.get("Name") if isinstance(row, dict) else None
        if isinstance(name, str) and name.strip() and len(name) <= 200 and not BAD_PRINTER.search(name):
            out.append({"name": name, "default": bool(row.get("Default"))})
    return out


def find_sumatra(environ=None, exists=os.path.isfile) -> str | None:
    env = os.environ if environ is None else environ
    explicit = env.get("SUMATRA_PDF_PATH")
    if explicit and exists(explicit):
        return explicit
    for root in (env.get("LocalAppData"), env.get("ProgramFiles"), env.get("ProgramFiles(x86)")):
        if root:
            candidate = os.path.join(root, "SumatraPDF", "SumatraPDF.exe")
            if exists(candidate):
                return candidate
    return None


def build_command(kind: str, path, printer: str, *, sumatra: str | None):
    """(argument list, extra environment). No shell; the path and printer never enter command text."""
    if kind == "pdf" and sumatra:
        return [sumatra, "-print-to", printer, "-silent", str(path)], {}
    return (["powershell", "-NoProfile", "-NonInteractive", "-Command", PRINTTO_SCRIPT],
            {"MYHR_PRINT_FILE": str(path), "MYHR_PRINT_PRINTER": printer})


def send(token: str, printer: str, *, spool: Path = SPOOL_DIR, runner=default_runner, printers=None,
         sumatra="auto", now: float | None = None, windows: bool | None = None) -> dict:
    """Print one staged job after the user's confirmation. Raises PrintError(code): unknown, printer, unsupported, failed."""
    job = load(token, spool=spool, now=now)
    if job is None:
        raise PrintError("unknown")
    if job.get("printed") is not None:
        raise PrintError("printed")  # one job prints once; a resubmitted confirm must not print again
    if not (is_windows() if windows is None else windows):
        raise PrintError("unsupported")
    known = printers if printers is not None else list_printers(runner=runner, windows=True)
    if not isinstance(printer, str) or BAD_PRINTER.search(printer) or printer not in {p["name"] for p in known}:
        raise PrintError("printer")
    exe = find_sumatra() if sumatra == "auto" else sumatra
    args, extra = build_command(job["kind"], job["path"], printer, sumatra=exe)
    try:
        done = runner(args, env={**os.environ, **extra} if extra else None, timeout=90)
    except (OSError, subprocess.SubprocessError):
        raise PrintError("failed")
    if done.returncode != 0:
        raise PrintError("failed")
    meta_path = spool / (token + ".json")
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        # The sheet is already in the tray, so an unreadable spool record must not lose the fact that it printed: the
        # record is rebuilt from the job that was sent (review, 10 Dec 2026).
        meta = {"name": job.get("name"), "kind": job.get("kind"), "printer": printer}
    if not isinstance(meta, dict):
        meta = {"name": job.get("name"), "kind": job.get("kind"), "printer": printer}
    meta["printed"] = now if now is not None else time.time()
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    return {"name": job["name"], "kind": job["kind"], "printer": printer}
