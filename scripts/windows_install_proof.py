"""Install proof for the Windows installer test (CI only; synthetic data, no hotel device).

Runs inside an installed folder with that install's own virtual environment, so the proof uses the
same dependencies the installer put on disk:

    python -m scripts.windows_install_proof fresh  OUTDIR
    python -m scripts.windows_install_proof marker OUTDIR
    python -m scripts.windows_install_proof after  OUTDIR
    python -m scripts.windows_install_proof render OUTDIR

fresh  writes counts.json: zero business rows, and the department rows a new install contains, listed
       explicitly.
marker writes counts-marker.json after adding one marker employee, so a reinstall can be compared.
after  re-reads the counts after uninstall and reinstall and compares them with counts-marker.json.
render starts the installed application, signs in as the administrator the installer created, and
       renders the departments section of the employees page in Arabic, English and Chinese. It asserts
       the eight English department names appear unchanged in all three (Mo, 1 Dec: departments and job
       titles are English in every language) and screenshots each section when a browser is present.
"""
from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from decimal import Decimal
from pathlib import Path

from sqlalchemy import text

EXPECTED_DEPARTMENTS = [
    "Administration",
    "Finance",
    "HR",
    "Housekeeping",
    "Maintenance",
    "Purchasing",
    "Reception",
    "Security",
]

# Tables a new install must leave empty. Reference data (departments, shift patterns, leave types)
# is seeded on purpose and is listed instead of counted to zero.
EMPTY_TABLES = [
    "employees",
    "payroll_runs",
    "payroll_items",
    "attendance_punches",
    "attendance_daily_records",
    "attendance_months",
    "leave_records",
    "leave_balance_transactions",
    "leave_register_entries",
]

MARKER_CODE = "CI-MARKER-1"
ADMIN_USERNAME = os.environ.get("MYHOTEL_CI_ADMIN_USER", "ci-admin")
ADMIN_PASSWORD = os.environ.get("MYHOTEL_CI_ADMIN_PASSWORD", "Test-only-password-123")


def _engine():
    from app.db import engine

    return engine


def _counts(engine) -> dict[str, int]:
    out: dict[str, int] = {}
    with engine.connect() as conn:
        for table in EMPTY_TABLES:
            out[table] = int(conn.execute(text(f"SELECT count(*) FROM {table}")).scalar_one())
    return out


def _departments(engine) -> list[dict]:
    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT id, name, name_en, name_zh, active FROM departments ORDER BY name")
        ).mappings()
        return [dict(row) for row in rows]


def _write(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")


def cmd_fresh(outdir: Path) -> int:
    engine = _engine()
    counts = _counts(engine)
    departments = _departments(engine)
    names = [row["name"] for row in departments]
    with engine.connect() as conn:
        admins = int(conn.execute(text("SELECT count(*) FROM admin_accounts")).scalar_one())
    payload = {
        "step": "fresh",
        "admin_accounts": admins,
        "database_url_host": engine.url.host,
        "database_url_database": engine.url.database,
        "row_counts": counts,
        "departments": departments,
    }
    _write(outdir / "counts.json", payload)
    print("Fresh install row counts: " + json.dumps(counts))
    print("Fresh install departments (name | name_en | name_zh | active):")
    for row in departments:
        print(f"  {row['name']} | {row['name_en']} | {row['name_zh']} | {row['active']}")
    problems = [f"{table}={count}" for table, count in counts.items() if count != 0]
    if problems:
        print("FAIL: a new install is not empty: " + ", ".join(problems))
        return 1
    if names != EXPECTED_DEPARTMENTS:
        print(f"FAIL: departments are {names}, expected {EXPECTED_DEPARTMENTS}")
        return 1
    if admins != 1:
        print(f"FAIL: setup created {admins} administrator accounts, expected exactly one.")
        return 1
    print("OK: new install holds no business rows, exactly the eight seeded departments and one administrator.")
    return 0


def cmd_marker(outdir: Path) -> int:
    from sqlalchemy import select

    from app.db import SessionLocal
    from app.models import Department, Employee

    with SessionLocal.begin() as db:
        department = db.scalar(select(Department).order_by(Department.id))
        if department is None:
            print("FAIL: no department to attach the marker row to.")
            return 1
        existing = db.scalar(select(Employee).where(Employee.code == MARKER_CODE))
        if existing is None:
            db.add(
                Employee(
                    code=MARKER_CODE,
                    full_name="CI Marker Row",
                    full_name_latin="CI Marker Row",
                    department_id=department.id,
                    position="CI Marker",
                    position_en="CI Marker",
                    hire_date=date(2026, 1, 1),
                    basic_salary=Decimal("1000.00"),
                    daily_hours=Decimal("8.00"),
                )
            )
    engine = _engine()
    counts = _counts(engine)
    with engine.connect() as conn:
        admins = int(conn.execute(text("SELECT count(*) FROM admin_accounts")).scalar_one())
    payload = {
        "step": "marker",
        "row_counts": counts,
        "admin_accounts": admins,
        "marker_code": MARKER_CODE,
        "marker_present": counts["employees"] == 1,
        "departments": _departments(engine),
    }
    _write(outdir / "counts-marker.json", payload)
    print("Marker row added. Row counts now: " + json.dumps(counts))
    if counts["employees"] != 1:
        print(f"FAIL: expected exactly one employee row after the marker, found {counts['employees']}.")
        return 1
    print("OK: marker row stored.")
    return 0


def compare_after(before: dict, *, counts: dict, marker_codes: list[str],
                  departments: list[dict], admins: int) -> list[str]:
    """What the reinstall changed, judged against the marker step's own record.

    The marker step writes the baseline, so every key read here must be one it wrote;
    a key it never recorded is a broken comparison, not a difference in the data
    (run 47266301949 compared the administrator count against a key the marker step
    did not write, and failed a reinstall that had kept every row).
    """
    problems = []
    if counts != before.get("row_counts"):
        problems.append(f"row counts changed: before={before.get('row_counts')} after={counts}")
    if MARKER_CODE not in marker_codes:
        problems.append(f"marker employee {MARKER_CODE} is missing")
    if [row["name"] for row in departments] != [row["name"] for row in before.get("departments", [])]:
        problems.append("department rows changed across the reinstall")
    if "admin_accounts" not in before:
        problems.append("the marker step recorded no administrator count, so there is nothing to compare against")
    elif admins != before["admin_accounts"]:
        problems.append(f"administrator accounts changed: before={before['admin_accounts']} after={admins}")
    return problems


def cmd_after(outdir: Path) -> int:
    before_path = outdir / "counts-marker.json"
    if not before_path.is_file():
        print(f"FAIL: {before_path} is missing; the marker step did not run.")
        return 1
    before = json.loads(before_path.read_text(encoding="utf-8"))
    engine = _engine()
    counts = _counts(engine)
    departments = _departments(engine)
    marker_codes = []
    with engine.connect() as conn:
        marker_codes = [row[0] for row in conn.execute(text("SELECT code FROM employees ORDER BY code"))]
        admins = int(conn.execute(text("SELECT count(*) FROM admin_accounts")).scalar_one())
    payload = {
        "step": "after",
        "row_counts": counts,
        "marker_code": MARKER_CODE,
        "marker_present": MARKER_CODE in marker_codes,
        "employee_codes": marker_codes,
        "departments": departments,
        "admin_accounts": admins,
        "before": before.get("row_counts"),
    }
    _write(outdir / "counts-after.json", payload)
    print("Row counts after uninstall and reinstall: " + json.dumps(counts))
    print("Employee codes after reinstall: " + json.dumps(marker_codes))
    print(f"Departments after reinstall: {len(departments)}")
    problems = compare_after(before, counts=counts, marker_codes=marker_codes,
                             departments=departments, admins=admins)
    if problems:
        for problem in problems:
            print("FAIL: " + problem)
        return 1
    print("OK: the reinstall kept every row, the marker and the departments.")
    return 0


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401 - stdlib hook
        return None


def _http(url: str, *, data: bytes | None = None, cookies: dict[str, str] | None = None):
    request = urllib.request.Request(url, data=data)
    if cookies:
        request.add_header("Cookie", "; ".join(f"{key}={value}" for key, value in cookies.items()))
    if data is not None:
        request.add_header("Content-Type", "application/x-www-form-urlencoded")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    try:
        response = opener.open(request, timeout=30)
        body = response.read().decode("utf-8", "replace")
        headers = response.headers
    except urllib.error.HTTPError as exc:  # a redirect or an error page is still an answer
        body = exc.read().decode("utf-8", "replace")
        headers = exc.headers
    return body, headers


def _store_cookies(headers, jar: dict[str, str]) -> None:
    for raw in headers.get_all("Set-Cookie") or []:
        pair = raw.split(";", 1)[0]
        if "=" in pair:
            name, value = pair.split("=", 1)
            jar[name.strip()] = value.strip()


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_for_server(base: str, deadline_s: float = 120.0) -> bool:
    end = time.monotonic() + deadline_s
    while time.monotonic() < end:
        try:
            with urllib.request.urlopen(base + "/health", timeout=3) as response:
                if response.status == 200:
                    return True
        except Exception:
            time.sleep(1.0)
    return False


def _departments_section(html: str) -> str:
    # The section heading is translated, so the anchor is the add-department form action, which is the
    # same in every language. The Arabic heading is only a fallback.
    index = html.find('action="/departments"')
    if index < 0:
        index = html.find("الأقسام والفروع")
    if index < 0:
        raise SystemExit("FAIL: the departments section is not on the employees page.")
    start = html.rfind("<section", 0, index)
    if start < 0:
        raise SystemExit("FAIL: could not find the start of the departments section.")
    depth = 0
    position = start
    while True:
        opening = html.find("<section", position)
        closing = html.find("</section>", position)
        if closing < 0:
            raise SystemExit("FAIL: the departments section is not closed.")
        if opening != -1 and opening < closing:
            depth += 1
            position = opening + len("<section")
        else:
            depth -= 1
            position = closing + len("</section>")
            if depth == 0:
                return html[start:position]


def _browser() -> str | None:
    candidates = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        "/usr/bin/google-chrome",
        "/usr/bin/google-chrome-stable",
        "/usr/bin/chromium",
        "/usr/bin/chromium-browser",
    ]
    for candidate in candidates:
        if Path(candidate).is_file():
            return candidate
    return None


def cmd_render(outdir: Path) -> int:
    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    log_path = outdir / "render-server.log"
    outdir.mkdir(parents=True, exist_ok=True)
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=os.getcwd(),
        stdout=log_path.open("w", encoding="utf-8"),
        stderr=subprocess.STDOUT,
    )
    try:
        if not _wait_for_server(base):
            print(f"FAIL: the installed application did not answer /health on {base}.")
            return 1
        jar: dict[str, str] = {}
        page, headers = _http(base + "/login")
        _store_cookies(headers, jar)
        match = re.search(r'name="csrf_token" value="([^"]+)"', page)
        if not match:
            print("FAIL: the sign-in page has no CSRF token.")
            return 1
        body = urllib.parse.urlencode(
            {"username": ADMIN_USERNAME, "password": ADMIN_PASSWORD, "csrf_token": match.group(1)}
        ).encode("utf-8")
        page, headers = _http(base + "/login", data=body, cookies=jar)
        _store_cookies(headers, jar)
        if "session" not in jar:
            print("FAIL: signing in with the installer-created administrator produced no session.")
            return 1

        browser = _browser()
        results = {}
        problems = []
        for language, direction in (("ar", "rtl"), ("en", "ltr"), ("zh", "ltr")):
            cookies = dict(jar)
            cookies["my_hr_language"] = language
            page, _ = _http(base + "/employees", cookies=cookies)
            (outdir / f"employees-{language}.html").write_text(page, encoding="utf-8")
            section = _departments_section(page)
            heading = re.search(r"<h2>(.*?)</h2>", section, re.S)
            heading_text = re.sub(r"<[^>]+>", "", heading.group(1)).strip() if heading else ""
            missing = [name for name in EXPECTED_DEPARTMENTS if name not in section]
            (outdir / f"departments-{language}.html").write_text(
                "<!doctype html>\n"
                f'<html lang="{language}" dir="{direction}"><head><meta charset="utf-8">'
                f'<base href="{base}/">'
                '<link rel="stylesheet" href="/static/app.css">'
                "<style>body{padding:24px;background:#f5f1e8}</style>"
                f"</head><body>{section}</body></html>",
                encoding="utf-8",
            )
            shot = outdir / f"departments-{language}.png"
            if browser:
                subprocess.run(
                    [
                        browser,
                        "--headless=new",
                        "--disable-gpu",
                        "--hide-scrollbars",
                        f"--user-data-dir={outdir / ('chrome-' + language)}",
                        "--window-size=1500,2000",
                        f"--screenshot={shot}",
                        f"file:///{(outdir / f'departments-{language}.html').as_posix()}",
                    ],
                    check=False,
                    capture_output=True,
                    timeout=120,
                )
            results[language] = {
                "heading": heading_text,
                "departments_visible": [name for name in EXPECTED_DEPARTMENTS if name in section],
                "missing": missing,
                "screenshot": shot.name if shot.is_file() else None,
            }
            if missing:
                problems.append(f"{language}: missing department names {missing}")
            print(f"{language}: heading={heading_text!r} names_found={len(EXPECTED_DEPARTMENTS) - len(missing)}/8")

        if not browser:
            print("NOTE: no Chrome or Edge on this machine, so the sections were saved as HTML without a screenshot.")
        if results["ar"]["heading"] == results["en"]["heading"] or results["ar"]["heading"] == results["zh"]["heading"]:
            problems.append("the section heading is not translated, so a page is not in one language")
        _write(outdir / "departments.json", {"step": "render", "browser": browser, "languages": results})
        if problems:
            for problem in problems:
                print("FAIL: " + problem)
            return 1
        print("OK: the departments section shows the eight English department names in ar, en and zh.")
        return 0
    finally:
        server.terminate()
        try:
            server.wait(timeout=20)
        except subprocess.TimeoutExpired:
            server.kill()


def main(argv: list[str]) -> int:
    # Windows Python writes stdout in the console code page, which is cp1252 on the CI
    # runner, and cp1252 cannot encode Arabic: printing a heading killed the render step
    # of run 47267064681 after the page had already rendered. Do this here and not at
    # import, so importing the module (tests do) never touches the caller's streams.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="backslashreplace")
            except (ValueError, OSError):
                pass
    if len(argv) < 3:
        print(__doc__)
        return 2
    command = argv[1]
    outdir = Path(argv[2])
    handlers = {"fresh": cmd_fresh, "marker": cmd_marker, "after": cmd_after, "render": cmd_render}
    handler = handlers.get(command)
    if handler is None:
        print(f"Unknown step {command!r}; expected one of {sorted(handlers)}.")
        return 2
    return handler(outdir)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
