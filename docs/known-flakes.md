# Gate failures that do not reproduce

The gate (`scripts/pre_push_check.sh`) failed three times on trees that pass on other runs. This file keeps the
evidence so the next person starts from the log, not from scratch. **Method: capture the failing log first, do not
rerun the failure.** A rerun destroys the only evidence there is.

Every entry says: the test, what it expected, what it got, which run it came from, and what was already excluded.

## 1. `test_security_roster_upload_preview_and_explicit_day_approval` - 400 where 200 was expected

- Run: 12 Dec 2026, head `65135cc6`, `--base=b3343af8`, 31 files / 554 tests.
- Log: `docs/gate-failures/2026-12-12-security-roster-400.log`.
- Expected: `POST /security-roster/preview` answers 200 with the parsed days.
- Got: 400. The route answers 400 for a `ValueError`/`KeyError` from the upload reader, the parser, the preparer or
  the exported-month check, and renders `reason_for(exc, request)` - which the test does not print. **The log does not
  say which refusal it was**, so the next step is to make that assertion print the body (`preview.text`) and reproduce.
- Not reproduced by: running the same derived slice (19 files in the same order) - 440 passed, 1 skipped.
- Not reproduced by the clock either: with `today_cairo` frozen through a pytest plugin (`FREEZE_NOW`), the test
  passes at the real clock, at 2026-12-31 and at 2027-01-01 - the midnight month change is not what it reads. The
  route's month check lives in `app/security_month_workbook.py`, which reads no clock of its own.

## 2. `test_overnight_attendance_review_prefills_clock_out_on_next_date`

- Run: 11 Dec 2026, head `3a349e67`, 25 files / 539 tests (first of the two failures).
- Expected: the review page carries `value="2026-11-02T07:03"` - the record the test just wrote, with its overnight
  clock-out prefilled on the next date.
- Got: a 200 page without that value. The page lists pending records ordered by `(work_date, full_name, id)` with a
  page limit, so the record is either not selected or the page rendered from another database.
- Not reproduced by: the test alone, with the other failing test in both orders, the whole file three times, the file
  with `test_audit_viewer.py` in one process.

## 3. `test_an_unmapped_import_issue_code_reaches_the_owner_as_a_sentence`

- Run: 11 Dec 2026, head `3a349e67`, 25 files / 539 tests (second failure, a different test).
- Expected: the import-issues page shows `مشكلة في هذا السطر` for a code no map knows.
- Got: a 200 page without that sentence.
- Not reproduced by: the same runs listed above.

## What is already excluded for all three

- Rows left in the gate database: rebuilding `lig_1` (`scripts/rebuild_lig1.sh`) did not change the outcome.
- The tree: the same commit both failed and passed.
- The order of the two attendance/import tests inside their file: both orders pass.
- The file's own fixture: it builds a fresh SQLite database per test and patches both `get_db` and
  `app.main.SessionLocal` through monkeypatch.
- A module-level clock constant: `tests/test_routes_security.py` froze its edit date at import (`EDIT_DATE`). That was
  a real import-order dependency and it is fixed (the date is read at call time, with a guard), but **none of the
  three tests above uses that constant**, so it does not explain them.

## The next step, in order

1. Make each assertion print what the page said (`preview.text`, `page.text`) so the next failure carries its reason.
2. On the next failure: save the log to `docs/gate-failures/`, then run the derived slice that precedes the failing
   test plus that test, and compare the two runs' collection counts. A test count that changes between runs on the
   same tree (`555` then `554`) is itself evidence and belongs in the entry.
3. Do not read the collected count as evidence of a disappearing test: the gate prints what PASSED, so one failure
   makes it one lower. `reason-table collected:` now prints the collection size beside it, and step 2b collects the
   same list twice and fails if the two differ - a collection that depends on state is worse than a red run.
4. Watch for state that another file leaves behind in the same pytest process: `app.dependency_overrides` entries,
   `app.main.SessionLocal` captured by value in a module, a module imported lazily inside another test's monkeypatch
   window, `sys.modules` or settings mutated by file order.

## Why a 401 handler edit looked wrong (measured, closed)

Entry as given by the reviewer, verbatim:

> **CSRF runs before the session check, deliberately.** `app/csrf.py:36` validates the form token before `app/main.py:1113` looks at the session. 78 of 80 POST routes redirect to the login page; the two that do not are `/login` and `/login/recover`, which are public. Do not "fix" this by moving the session check first.

The 38-route count that prompted a handler change was measured by a reviewer who did not send
`Accept: text/html`; with the header the browser sends, the count is zero. Closed at zero on
`d562068e`, re-confirmed on a delivery-matched PostgreSQL database (21 tests green). The handler was
not changed.

## `/schedules` answered 503 once, right after a full-suite run was killed (12 Dec 2026)

The gate went red on `tests/test_schedule_routes.py::test_hr_opens_the_screen_with_both_weekly_departments` with a 503
on `GET /schedules`, in the same minutes a full-suite run on the same box was killed for memory and its PostgreSQL
connections were still being released. The test passes alone (`1 passed`) and in the gate run that followed. The log of
the failing run is `docs/gate-failures/2026-12-12-schedules-503-after-a-killed-suite.log`.

What this is: the app's own database-unavailable answer while the box had no free connection, not a schedule defect.
What it means for the gate: never run the gate beside the full suite on a 1 GB machine - run one at a time - and treat a
503 in a route test as "check the box" before treating it as a code failure.
