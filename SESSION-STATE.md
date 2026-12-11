# SESSION-STATE - the rules and the current state

**This file is the source of the rules.** A new rule is written here in the same commit that makes it, so a rule never
lives only in a machine's notes or in an agent's memory. The chronological working log stays on the build machine; this
file carries what the next person needs and nothing that must not be public.

Last updated: 11 Dec 2026, head `fc2c7995`.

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
