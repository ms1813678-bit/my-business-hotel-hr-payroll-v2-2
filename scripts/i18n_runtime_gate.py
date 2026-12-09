"""Runtime i18n purity gate: the pages this app can render without a parameter must be pure in English and Chinese.

The static audit (`scripts/i18n_audit.py`) reads templates. This gate reads what the app actually serves, so it also
covers what the static pass cannot see: strings built in JavaScript, strings a route passes into a template, and
anything the post-render translation layer misses. It found the first real leak the day it was written: a table row
built in `<script>` on `/staff-actions` kept the Arabic word for "delete" on the English and Chinese pages.

Scope, measured not guessed (9 Dec 2026): 28 GET routes take no path parameter and cost ~0.9s for both languages
together, so this runs in the normal CI job. Pages that need an id (employee, payroll run, import batch) are not
covered here; that crawl needs a seeded database and belongs in its own job.

Read-only: renders pages against an in-memory SQLite database and prints what it found.
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

ARABIC = re.compile(r"[؀-ۿ]")
LANGUAGES = ("en", "zh")


def build_app():
    """The real app, on an in-memory database, signed in as an administrator - no external service needed."""
    from fastapi import Request
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    import app.main as main
    from app.csrf import csrf_protect
    from app.db import Base
    from app.dependencies import ROLE_SYSTEM_ADMIN, get_current_admin
    from app.models import AdminAccount

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    main.SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def _signed_in(request: Request):
        # The real dependency sets the restore epoch some screens read, so the stand-in sets it too.
        request.state.restore_epoch = None
        request.state.admin_name = "i18n-gate"
        return AdminAccount(id=1, username="i18n-gate", active=True, role=ROLE_SYSTEM_ADMIN)

    main.app.dependency_overrides[get_current_admin] = _signed_in
    main.app.dependency_overrides[csrf_protect] = lambda: None
    return main.app


def routes(app):
    """Every GET route whose path needs no parameter, sorted - the pages this gate can render with no data."""
    paths = set()
    for route in app.routes:
        methods = getattr(route, "methods", set()) or set()
        path = getattr(route, "path", "") or ""
        if "GET" in methods and "{" not in path and not path.startswith(("/static", "/docs", "/redoc", "/openapi")):
            paths.add(path)
    return sorted(paths)


def crawl(app, language, paths=None):
    """Render every page in `language`. Returns (leaks, unmeasured): the pages holding Arabic, and the pages that did
    not render, which are reported rather than counted as clean."""
    from fastapi.testclient import TestClient

    client = TestClient(app)
    client.cookies.set("my_hr_language", language)
    leaks, unmeasured = [], []
    with client:
        for path in paths if paths is not None else routes(app):
            try:
                response = client.get(path, follow_redirects=False)
            except Exception as exc:  # a page that cannot render is not a page that passed
                unmeasured.append((path, type(exc).__name__))
                continue
            if response.status_code != 200:
                unmeasured.append((path, response.status_code))
                continue
            found = ARABIC.findall(response.text)
            if found:
                leaks.append((path, len(found)))
    return leaks, unmeasured


def check(results):
    """The gate: one Arabic character on an English or Chinese page is a failure, named by route.

    A page that stops rendering counts too: a page that raises is not a page that passed. A page that answers 400, 422
    or 303 needs input this gate does not supply (the export endpoints), so it is reported, not failed.
    """
    problems = []
    for language, leaks, unmeasured in results:
        for path, count in leaks:
            problems.append((path, language, count))
        for path, why in unmeasured:
            if isinstance(why, int) and why >= 500 or isinstance(why, str):
                problems.append((path, language, f"not rendered: {why}"))
    return problems


def report(results):
    for language, leaks, unmeasured in results:
        print(f"\n===== {language}: {len(leaks)} page(s) with Arabic, {len(unmeasured)} not rendered =====")
        for path, count in leaks:
            print(f"- {path}  ({count} Arabic characters)")
        for path, why in unmeasured:
            print(f"- {path}  [not measured: {why}]")


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    app = build_app()
    results = [(language, *crawl(app, language)) for language in LANGUAGES]
    if "--check" in args:
        problems = check(results)
        if problems:
            print(f"i18n runtime gate: {len(problems)} English/Chinese page(s) still show Arabic:")
            for path, language, count in problems:
                detail = count if isinstance(count, str) else f"{count} Arabic characters"
                print(f"  [{language}] {path}  ({detail})")
            print("A page is pure in its own language (Mo, 30 Nov 2026): translate the string or take it out of the script.")
            return 1
        print("i18n runtime gate: no English or Chinese page renders Arabic.")
        return 0
    report(results)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
