# SESSION-STATE - the rules and the current state

**This file is the source of the rules.** A new rule is written here in the same commit that makes it, so a rule never
lives only in a machine's notes or in an agent's memory. The chronological working log stays on the build machine; this
file carries what the next person needs and nothing that must not be public.

Last updated: 11 Dec 2026, head `71d7be59` (frozen; this note is committed after it and is not pushed yet).

## Standing constraints

- **Fix forward, never revert.** A red test on a pushed head is fixed, not documented. No skip, no xfail: bisect it and
  name the sha.
- **Never raise a timeout to make a test pass.**
- **Push after each finished item**, then report the remote sha read from `git ls-remote origin refs/heads/ui-overhaul`,
  never from the push output. The push refspec is always `HEAD:ui-overhaul`, never `main`.
- **Every push is verified from a fresh clone** of the pushed branch. If that was not done, say "ran in the worktree,
  the push is unverified" - a matching sha and `bash -n` do not prove the pushed bytes pass their tests.
- **Run every test file whose code or template you touched, plus `scripts/pre_push_check.sh`, before a push.**
- **Report "green" only with the script or file name run**, never as a total that was not measured.
- **A test walks the same path the user walks, and its proof is that it goes red when the feature does.** A test that
  only confirms a function exists, a variable is passed, or a line is in a template is documentation shaped like a
  test. Every new test for a new feature carries a mutation line: what was emptied, and that the test went red.
- **The matcher widens when a position is proved by mutation, not when a number annoys us.** The error-code matcher's
  variable-name list is closed: `error` and `code`. A third name needs a written reason and a must-see/must-not-count
  test with it.
- **A screen's `{% else %}` for an unmapped error code is a deliberate safety net, not a path a real refusal should
  take.** If it shows, a code reached the screen with no branch and no sentence: that is a missing branch, not a
  template bug.
- **Guards are pinned sets by name, not counts or allowlists** - except where a count is the only way to catch a
  deletion, and then it is an exact `==`, never `>=`.
- **A number the owner reads in a sentence is read from the constant the code compares against**; label, number and
  unit are separate text nodes, and the label and unit live in the catalogue.
- Do not open questions to the owner directly; they go through the requesting agent.
- Attendance reader files (`app/schedule_*.py`, `app/threeway_adapter_schedule.py`, the reader path in
  `app/department_file_auto.py`) and `requirements.lock` are not touched without an explicit word.
- `PAYMENT_ROUNDING_TOLERANCE` and the whole-pound payment rule are not touched.
- The developer credit names are fixed (`_CREDIT_NAMES`); a page may differ, but a page must not change the name per
  record.
- The shift schedule is the only legitimate shift source: `app/threeway_adapter_schedule.facts_for_month` ->
  `DayFacts.shift_start` / `is_off` / `leave_code`. `ShiftPattern` is duration and matching window only.
- A new migration updates `tests/migration_head.py` in the same commit. Every new test file needs a weight in
  `scripts/ci_linux_seconds.json` and must be `git add`ed before `test_ci_source_contract.py` sees it.
- Owner-facing rules: Arabic is primary, English and Chinese pages are each pure in their language, departments and job
  titles stay English, printed amounts are whole pounds.

## The gate

`scripts/pre_push_check.sh` runs seven checks and prints one verdict line:

```
GATE RESULT: PASS (N files, N tests, N gates)
```

It also writes its exit code to `${PREPUSH_RESULT_FILE:-/tmp/prepush_gate.exit}`. A run takes 70-135s, longer than one
shell call may block, so start it detached:

```bash
setsid nohup bash scripts/pre_push_check.sh > /tmp/gate.log 2>&1 < /dev/null &
```

`--base <ref>` names the base explicitly. This is how the gate runs over a whole branch on the bytes a fresh clone
checked out:

```bash
git clone ... && cd ... && git checkout <sha>
bash scripts/pre_push_check.sh --base $(git merge-base HEAD origin/main)
```

In that mode an empty diff is a named failure, because the caller named the commit on purpose. Without `--base` the base
defaults to `origin/ui-overhaul`, and a clone of the pushed head refuses with "nothing differs" - which is why the
pushed bytes were once verified by sha alone, and a module that was never tracked got through.

Environment the gate needs:

```bash
uv venv /tmp/v311 --python 3.11
uv pip install --python /tmp/v311/bin/python -e ".[dev]"
uv pip install --python /tmp/v311/bin/python pgserver
/tmp/v311/lib/python3.11/site-packages/pgserver/pginstall/bin/pg_ctl -D /tmp/pgdata2 -l /tmp/pg2.log start
/tmp/v311/bin/python -m scripts.initialize_database
```

`SESSION_SECRET` must be set to any 32-character value (CI uses a fixed test-only one), `APP_ENV=test`,
`DATABASE_URL="postgresql+psycopg://postgres@127.0.0.1:55432/lig_1"`, `PYTHONPATH=<repo root>`, and
`HOTEL_PREPUSH_PG_URL="postgresql+psycopg://postgres@127.0.0.1:55432/postgres"` for the acceptance list. The app config
refuses a SQLite URL, so the PostgreSQL server is required even though most tests build their own SQLite session.

The gate's own selftest (`scripts/pre_push_check_selftest.sh`) proves it refuses: an unresolvable base, an empty diff,
zero coverage, `--base` with no value, `--base` that is not a commit, an explicit base with an empty diff, an unknown
option, the explicit-base wording, and the exit code on an early refusal. 9/9.

## What is open now

Ordered by risk, from the reviewer's pass on `fc2c7995`:

0. **Next round, after the CI verification of the frozen head `71d7be59`: a guard for an `except` body that says
   nothing.** Any `except` in `app/` whose body has no log call, no `return` and no `raise` fails the gate. Two design
   points, from Main on 11 Dec 2026: an exception that re-raises needs no log, because the raise carries the message up,
   so the guard must tell a re-raise from a swallow; and a branch that returns a code the screen prints is not a swallow
   either. Not built on 11 Dec 2026 on purpose - a push would cancel the CI running on the freeze head, and the number
   the owner is told has to come from one head that is not moving. The two routes the reviewer named are already covered
   by tests that assert their log record: `tests/test_payroll_guards.py:254` and `:259`.

1. **`/payroll` says "the requested run does not exist" while the run exists.** `?error=item` (from `main.py:4814`,
   `:4857`, `:4903`, `:4934`) and `?error=payment` (`:4970`) both print the run sentence, because `payroll.html` has no
   branch for either and its fallback is the run sentence. Two codes, two sentences in three languages, the branches,
   and a test on the real path for each.
2. **`employee_debts.html` fallback must be neutral**, not the payment sentence: branch for the code, then `error_text`
   for a known code, then a neutral general line for an unknown one such as `failed`.
3. **The refusal-catalogue test is not pinned.** Deleting a sentence from `OWNER_MESSAGES` left 78 tests green, because
   `SENTENCES` is built from the same table and the test loops over it: the removed code disappears from the universe
   instead of turning the test red. Pin an exact count or a fixed list of codes. `>=` is what let the deletion through.
4. **The register summary sheet does not close** (see below).
5. The dead-branch guard: see below.

### The register summary sheet

The summary sheet and the details sheet in the same workbook disagree by one pound and the summary does not close.
Summary: base 19,900 + allowances 452 = 20,352 against a printed net of 20,351. Details: allowances 450 plus a printed
rounding-difference line of 1 = 20,351.

Cause: `report_builder.py:2434-2436` computes `allowances = earnings - base`, and both are per-row printed totals that
absorb that row's rounding, while the summary has no rounding-difference line (the details sheet does). The pound moved
from the net line to the allowances line.

Decision: the summary takes the details sheet's structure - allowances as the sum of the printed allowance figures
(450), a visible rounding-difference line, and the net as the sum of the printed lines (20,351). This is consistency
with a shape the same file already has, not a new design. The net of 20,351 is right because it equals the register, the
run header and the payslips. The other fix (allowances 452, net 20,352) is forbidden: it separates the summary from the
register and the payslips. The previous-month column inherits the same defect and is measured over two months, not one.
Tests: the summary closes and its net equals the register and the payslips, on a fixture with more than one row and
rounding that does not cancel, plus a month with a rounding difference in the deductions and more than one row.

### The dead-branch guard

`scripts/error_codes_ast.py` reads `app/` with `ast` and collects codes from five send positions: after `error=` in a
string, a value under the dict key `error`, an assignment to a name `code`, the first argument of `render(...)`, and
the constants of an f-string whose parts carry `error=`. `tests/test_error_code_guard.py` pins five that must be seen
and four that must not (a code-shaped string in an ordinary place, a code in a comment, a code as a log argument, a
code under another dict key).

Target, from the reviewer's independent count: 154 branch codes across 13 templates, of which **4 are dead**:
`approve_inactive` (`advances.html:24`), `paid_blocked` (`advances.html:27`), `overdraft` (`leave.html:16`),
`allowance_carry` (`payroll_allowances.html:17`). If the guard prints anything else, the difference is the work.

Steps, in order, because the first changes the number everything else is measured against:

1. Count template branches with **both** shapes: `error == "x"` **and** `error in (...)`. Reading only the first
   undercounted by 25 (129 against the reviewer's 154), all of them in `advances.html`.
2. Two more send positions, each with a must-see and a must-not-count test: an assignment to a name `error`
   (`app/sync_device_pair_routes.py:109/111`) and a render call whose template is the second positional argument of a
   local wrapper (`_render(request, "x.html", ...)` in `app/sync_device_pair_routes.py:96/102/116`).
3. Bind the template to the code that reaches it (the module that renders it, call tracing one or two levels deep
   inside that module), instead of asking whether a code exists anywhere in the app. That alone took 39 orphans to 19.
4. An explicit external-source list, every entry naming a mechanism, a file and a line, verified by an AST test that
   the function really contains that code. An unverified entry fails. Zero unproved exceptions.
5. Then `approve_inactive`, `paid_blocked`, `overdraft` and `allowance_carry`, each with a mutation.

A text scan is wrong in the direction that makes the work look cleaner than it is: a scan that accepted only a whole
quoted code reported 34 dead branches where there are 2, and a matcher that accepted any code-shaped string matched
3439 strings and would have passed while reading half of the text.


## Packaging: what ships (the decision, 11 Dec 2026, after the scripts leak)

`installer/MYBusinessHotelHR.iss` is the only filter. Its Source list is the single source of truth, and
`tests/test_installer_package_contents.py` pins it by name.

Decided: `docs/` (56 files: owner-decision records, the branch matrix, `CENTRAL_EXECUTION_LEDGER.json`) comes out of
the installer entirely; `README.md` comes out (it is a developer document - its first lines are about the repository
version and the read-only previous repo); `USER_GUIDE.md` stays (Arabic, written for the user). `scripts/` stops being
`scripts\*` plus exceptions and becomes an explicit allowed list of names.

Before naming the scripts: search `app/` for what the running application actually calls (`subprocess`, `python -m
scripts.…`, a reference in the .iss, a button in the UI). Anything uncertain stays out of the list and is reported by
name, rather than shipping something unneeded or dropping something the app needs.

Proof required, and it is the important part: a package test proves the list, not that the package runs. Build the
installer, install it into a clean folder, start it, create the database, see the login screen, open two pages
(employees and the payroll run). If it fails, the missing script goes back into the list - not the other way round.

Blocker to settle first: Inno Setup is a Windows tool and the build machine is Linux, so "build the installer" cannot
run here as written. The equivalent that can: materialise the package tree from the .iss Source entries (copy exactly
what the installer would copy, nothing else), then run the app from that tree in an empty directory against a fresh
database, and open the two pages. That proves the contents are complete; it does not prove the installer's own
Windows behaviour, and it must be reported as such.

Conditions on the package-tree proof (11 Dec 2026):

1. The tree is built **by a script that parses the .iss** (`Source:`, `DestDir`, `Excludes`) - not from a list written
   by hand. A hand-built tree tests the reader's understanding of the file, not the file.
2. The report carries this sentence verbatim: "the package tree ran from the same contents the installer ships; the
   installer's own behaviour on Windows is not verified here." Without it a reader will believe the installer was
   tested.

And prepare the `windows-installer-compile` CI job now (it is reportedly paused; the CI agent is being asked): build
the installer, extract or install it silently into a clean folder, then run the application **from the installed
folder** - an import check, a short run, and reading one page. If that job runs, the real verification exists.

Windows verification already exists: `windows-installer-compile.yml` (run 436086959), `workflow_dispatch` only, no
concurrency, last success on `615f2ab8` in under five minutes. It does a silent install, proves a new install holds no
business rows (exactly the eight seeded departments and one administrator), uninstalls and reinstalls while keeping the
rows, runs the application and reads pages in ar/en/zh, and checks negative paths (exit 1 with the Arabic text). That is
the official verification; the Linux package tree is a quick local check, not the proof.

Answered by reading the workflow: the probe runs from the **installed folder**, not from the repository -
`& (Join-Path $env:HONY_INSTALL_DIR ".venv\Scripts\python.exe") -m scripts.windows_install_proof fresh|marker|after|render`
(lines 348/360/405/417). So `scripts/windows_install_proof.py` must stay in the package or the job fails and it looks as
if the package broke. Whether a verification probe should ship to the hotel is a decision for the owner, not for the builder.

Order from here: find the runtime script calls -> the allowed list -> the .iss change -> the content test -> the quick
Linux tree -> gate and push -> the Windows job runs on the new sha -> item 4 (the summary
sheet).

Decision on the verification probe (11 Dec 2026): `scripts/windows_install_proof.py` does **not** ship. It runs
from `C:\HotelHR\program` with the installed venv, and its `fresh`/`marker`/`after` modes work on the installation's
database - in CI that database is synthetic, on the hotel laptop it is real, and it is not established that those modes
only read. A script that writes synthetic rows into a real payroll database is worse than no script.

How: (1) `windows_install_proof.py` goes into the installer Excludes; (2) `windows-installer-compile.yml` copies it from
the repository tree into `C:\HotelHR\program\scripts\` after the install and before the first probe call, for all four
call sites (348/360/405/417); (3) the package content test asserts it is not shipped, not merely absent from the list;
(4) this constraint is written here. If the copy step breaks the job, stop and report before doing anything else.

Confirmed in the code, not assumed: `marker` writes a real employee row into the installation's database
(`windows_install_proof.py:129-167`, `db.add(Employee(code=MARKER_CODE, full_name="CI Marker Row",
basic_salary=Decimal("1000.00"), ...))`, `MARKER_CODE = "CI-MARKER-1"` at line 63), and `render` writes an admin session
indirectly by posting `/login` (line 354) into `app/main.py:1369-1376`, which adds an `AdminSession` and prunes sessions.
`fresh` and `after` only read (they write counts.json to disk). On the hotel laptop the database is real, so a probe run
there would put a "CI Marker Row" employee and a session row into a real payroll database. Hence: excluded from the
installer, copied by the workflow from the repository tree into `C:\HotelHR\program\scripts\` after the install and
before each of the four probe calls, and the package content test asserts it is not shipped.

## Item 4, the summary sheet: where the code actually is (11 Dec 2026, head a6da6351)

`app/report_builder.py`:

- `totals()` inside `_payroll_month_summary` computes `allowances = earnings - base` (line ~2434-2436). Both
  `earnings` and `base` are `printed_total(...)` over the rows, so the difference absorbs each row's whole-pound
  rounding: the summary says allowances 452 where the details sheet prints 450, and the summary then does not close
  (base 19,900 + 452 = 20,352 against a printed net of 20,351).
- The details sheet already has the line: `PAYROLL_BREAKDOWN_DEFS` carries `("rounding_gap", "فرق التقريب", False)`
  (line 861), and `_breakdown_rows` computes it with `app.print_amounts.rounding_gap` (line 914).
- `_item_earnings(item)` is at line 492; the allowance components are what the details sheet prints, so the summary's
  allowance figure must be the printed sum of those, not a subtraction.

The fix (11 Dec 2026): the summary takes the details sheet's structure - allowances as the sum of the printed
allowance figures, a visible rounding-difference line, and the net as the sum of the printed lines (20,351). Never
`earnings - base` in the summary. The previous-month column inherits the same defect and is measured over two months.

Tests: the summary closes (sum of printed rows = printed net) and its net equals the register and the payslips, on a
fixture with more than one row and rounding that does not cancel, plus a month with a rounding difference in the
deductions and more than one row at the same time.

The equation the summary must satisfy, from `app/print_amounts.rounding_gap`: `earnings - deductions + carried + gap
= net`, per row, with `gap = printed(net) - printed(earnings) + printed(deductions) - printed(carried)`. For the
summary the components are `_item_earnings` (line 492: allowance catalog total + base + attendance/performance/
occupancy/other bonuses + overtime + staff reward + leave cash) and `_item_deductions` (line 512, with
`include_advances`).

Trap to avoid: computing the summary's gap as `net - (base + allowances - deductions - advances)` makes the closing
assertion true by construction, which is a test that cannot fail. The assertion has to compare the summary's printed
lines against the register's net and the payslip nets - independent figures - not against a gap derived from them.

Done on 11 Dec 2026 (`totals()` in `_payroll_month_summary`): allowances is the printed sum of the printed
per-employee allowance figures - the same non-base components the details sheet adds - and the rounding has its own
line from `app.print_amounts.rounding_gap`, with a carried line when the month has one, so the printed lines read
base + allowances - deductions - advances + carried + gap = net. A gap the rounding cannot explain is refused with
`ReportBreakdownDoesNotAddUp`, the details sheet's own sentence, rather than printed under the rounding label; the
zero-net fixture in `tests/test_monthly_history_scope.py` zeroed only the net, which is a row whose lines no longer
add up, so it zeroes the whole row now. `tests/test_report_summary_sheet_closes.py` measures two months with rounding
that does not cancel and compares the summary's net against the register's own net column and the payslip's stored
net, never against a gap derived from the net. Mutations: the old subtraction turns 4 tests red, and removing the
refusal turns the refusal test red.


## The refusal has to reach the screen (11 Dec 2026)

`ReportBreakdownDoesNotAddUp` inherits RuntimeError and no route caught it: `/reports/view`, `/reports/monthly.xlsx` and
`/reports/monthly.pdf` answered a bare 500 with «تعذر إكمال العملية.», and the employee's code and the difference only
reached the log. It now carries `employee`, `gap` and `limit`, `app/report_breakdown_refusal.py` words the refusal in
the page's language, the view answers 409 with `report_refusal.html`, and both downloads answer 409 with the same
sentence and write no file. `tests/test_report_breakdown_refusal_http.py` breaks one payslip by five pounds and asks
all three routes in the three languages. Mutations: removing the view's catch turns 3 tests red, removing the workbook's
catch turns 3 red.

**Break check for the reviewer's list:** set one approved month's `PayrollItem.net_pay` five pounds below its own lines,
then call `/reports/view`, `/reports/monthly.xlsx` and `/reports/monthly.pdf`. Expected: 409 with the employee's code
and the difference in the page's language, and no downloaded file. A bare 500 is the defect.

## RULE (11 Dec 2026): a guard's message must be true at the moment it fires

The second probe-copy step fired with "The verification probe shipped in the package." after a reinstall. The package
never shipped it: the uninstaller intentionally leaves `scripts/` in place (`installer/MYBusinessHotelHR.iss`), so the
file the first step had copied was still there. The step measured the wrong thing and said the opposite of the truth.

A guard that fires at the right moment with the wrong message sends the person fixing it to the wrong place - here it
would have sent them into the .iss, which was correct. So: a step measures only what it can prove, and its message says
exactly that. The second step now removes the probe, copies it, and asserts the copy worked.


## Decisions, 11 Dec 2026, after the lock-timeout finding

**A lock timeout is a product defect, not a test race.** `app/main.py:1126-1134` maps `OperationalError` to the
"database unavailable" page only for connection phrases; `canceling statement due to lock timeout` is not among them,
so it re-raises and the employee sees a 500 while another operation holds the restore gate. Fix: a `busy` code with a
sentence in the three languages, mapped from `psycopg.errors.LockNotAvailable` / lock timeout, and the test is
deterministic - a second session holds the lock, no `sleep`, no raised `lock_timeout`, no skip or xfail.

**A dead code loses its sentence too.** For every confirmed dead code (`paid_blocked`, `approve_inactive`,
`allowance_carry`, `overdraft`): remove the branch from the template, remove the sentence from the table in all three
languages, and update the test that asserted the sentence so it asserts the code is absent instead - a guard against it
coming back, not a deletion. The pinned count in `PINNED_REFUSAL_CODES` drops to the new number and the difference is
written in the commit message. A catalogue should hold only codes the application can produce: a sentence for a state
that cannot happen takes room in translation and review, and the test that asserts it is protecting something that does
not exist.

Reverting the two templates was the right temporary move (do not break green), not the fix. Five pinned orphans is an
acceptable transitional state, not a final one: the target is zero, and those five are the remaining work.

### The shared neutral-error partial, and the test that keeps new screens from forgetting it

Ordered 11 Dec 2026. One shared partial holds the neutral line; every template that can print an error code includes
it at the end of its branches, and code `1` (the `owner_message` fallback) goes to that partial like any unknown code,
not to a screen's "record not found" sentence. The routes send an explicit `failed` for `SQLAlchemyError`.

The structural test is written against the rule, not the shape of a branch chain: a template may end in `{% else %}` or
run independent `{% if %}`s (`accounts.html` does), and both owe the include. Three conditions on it:

1. The set of templates under test is not "the templates that contain `error ==`". Take the union of that set with the
   templates the external-source matcher proves reachable (routes that render a template and carry a code). If the two
   sets differ, the test prints both counts and fails when either set has a template the other lacks. The failure that
   hurts is a template nobody remembered receives a code.
2. The test prints its coverage numbers at the end: templates inspected, how many carry the include, how many were
   rejected. Zero fails. With a mutation: remove the include from one template and the test must go red.
3. The rule the test enforces is "can print an error code ⇒ includes the neutral partial", so a screen with no
   `{% else %}` at all is still covered.

## Open debt, recorded so it is not forgotten

`app/threeway_review_store.py` carries three ruff findings that predate this branch and are not fixed here: `F401` for
`LeaveMonthClose` and `PayrollRun` (imported, unused) and `UP017` (the `datetime.utcnow`/`UTC` alias). They are older
than the branch, and opening the door to every old warning would never close; they are listed so the next reader knows
they are known, not missed (11 Dec 2026).

## Test fixtures: one pattern, so F811 stops recurring

A test file that imports a fixture by name and also takes it as a test parameter defines the name twice, and ruff's
`F811` fails the gate's delta. Three new tests hit it in one day (11 Dec 2026). The rule: **either** the fixture lives in
`conftest.py` and the name resolves by itself, **or** the test imports the module and calls what it needs - never both a
bare import and a parameter of the same name. Existing files are fixed only where they are being touched; this is not a
cleanup campaign.

## Dead refusals left dead, on purpose (11 Dec 2026)

`app/clearance_dues.py:77-91` and `:165-171`, and `app/clearance_net_dues.py:102-104`, define refusals that no
production code raises: the only references are tests. The order of 11 Dec 2026 is to leave them until after the freeze - the
freeze is closer than the cleanup, and deleting a refusal is a change to a money screen's vocabulary, not a tidy-up.
Recorded here so the next reader knows they are known, not missed.

## In the working tree: the per-name lockout is being removed (12 Dec 2026, after `d90224cf`)

Measured on `d90224cf` with the real client: three wrong passwords for one name answered 401, 401, 429; the correct
password on the fourth answered 429 with `lockout_remaining` 0:59:59. Anyone on the network could shut the HR account
out for an hour with three requests, and there was no unlock button. The order is to remove the name lockout, keep the
per-address delay, and keep the owner alert.

Done in the tree, not yet committed: `app/main.py` no longer refuses a sign-in on `lockout_remaining` and no longer
returns 429 on the threshold attempt (the failed attempt answers 401 like any other, and the telegram event keeps its
`login_lockout` name without a `locked_minutes` it can no longer honour); `app/login_security.py:record_failed_attempt`
no longer writes `locked_until`, and its docstring says the count only decides when the owner is alerted.

Still to do before this can be committed: `tests/test_login_security.py` is built on the lockout and asserts 429 in
`test_lockout_*`, `test_expired_lockout_allows_login`, the webhook payload (`locked_minutes == 60`), the eviction of
"actively locked" counters and the seen-sequence `[401, 401, 429, 429]`; `tests/test_login_concurrency_pg.py` and
`tests/test_restore_reconciliation.py` also read `locked_until`. Rewrite those to the new rule and add the two tests the
order names: three wrong then the right password signs in after the delay, and no one on the network can lock an
account out. Then gate and push.

Two conditions on that removal (order, 12 Dec 2026):

1. The nine tests that expect 429 are rewritten, never deleted - a failed attempt answers 401, the right password signs
   in after the delay, the counter is recorded and the owner alert still fires. Deleting a test deletes the evidence.
2. The guessing guard stays measurable: the per-address delay must stay live and tested, so fifty wrong passwords from
   one address slow down and attempt 50 is not the same as attempt 1. A removal that makes guessing free trades one
   defect for another.

The `login_lockout` event is renamed - a name that says lockout on an event that is not a lockout is the same defect as
the label this change fixes. Use `login_repeated_failures` and update everything that reads the old name (telegram
`_prepare_login_event`, the webhook payload, tests, docs).
