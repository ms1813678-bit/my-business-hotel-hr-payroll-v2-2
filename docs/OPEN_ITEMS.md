# Open items (tracked)

## Next batch, item 1: ORDER-2 — the month's overtime is rounded once on its total

Status: fixed in this batch.

The rule: the month's overtime is rounded once on its total, never day by day. The monthly review screen already said
so in its own sentence.

What the code did: from `32cef13a` a confirmed day stored `money(exact)` and the month added those rounded figures, so
two days of 50.005 paid 100.02 where the same month entered as one total paid 100.01. Measured on `0bfd4517`:
19,569 of 36,500 month shapes differ from the one-rounding figure, worst 0.02; the day figure itself was always right
(80,300 cases, no mismatch, and 5 of 5 through the review routes).

What it does now: `overtime_amount_exact` keeps the unrounded figure (60 digits) in `OvertimeDayAward.amount_unrounded`,
`verified_day_totals` adds what the awards recorded, and `stage_monthly_totals` rounds that total once. A day row
written before this change holds the rounded figure; it is accepted as the same source value, and the month adds what
the row recorded, which is also what the frozen monthly proof adds after the run closes. No stored row and no closed
month changes.

A month that was drafted before this change holds rounded figures on its older day rows. In an editable run the month
is now priced from each day's own inputs (the source digest proves they are the day's inputs), so the month still pays
the one-rounding figure; nothing stored is rewritten. The values the month was posted from are recorded with the
posting, so a closed month is proved from that record and never from a live salary or attendance row, while a month
closed before the day values were recorded still verifies on the sum of its own rows. The recorded figure may not be
swapped for the sum of the old rounded rows: the posting is checked first and is the only reading allowed once it
exists.

Proof: `tests/test_overtime_day_routes.py::test_the_month_rounds_once_on_its_total_not_on_each_day` fails on
`0bfd4517` with 100.02 and passes with 100.01, with `test_the_month_from_days_equals_the_same_month_entered_as_one_total`
and `test_reviewing_the_month_twice_does_not_double_the_amount` beside it; `tests/test_overtime_day_award.py` pins the
exact stored day value, the acceptance of a pre-change rounded row, and the refusal of a stored amount that is neither.

## Next batch, item 2: AMT-1 — an advance amount is never checked or printed to the piastre at entry

Status: not started. Recorded here on purpose so the standing batch is not delayed (11:14 PM).

The form has no bounds (`app/main.py:3201-3205`), the service only refuses `amount <= 0` (`app/advance_workflow.py:177`),
compares the raw amount with the cap (`:220`), and stores the raw amount (`:237`). The repayment schedule rounds half-even
(`app/advance_repayment_schedule.py:32`) and the column is `Numeric(12,2)` (`app/models.py:931`).

What goes wrong today: `NaN` raises `InvalidOperation`, and the route only catches `ValueError`, so the clerk gets a 500.
`Infinity` and `1E+40` pass `> 0` and blow up in `quantize`, another 500. `0.004` is stored as `0.00` and then fails
`ck_advance_requests_amount_positive`. `1500.004` is refused against a 1500.00 cap although it would be stored as
1500.00. `100.005` gets a schedule of 100.00 while the database holds 100.01.

What it needs: one check at entry (positive after a half-up rounding to two places, and inside `Numeric(12,2)`), that
rounded value is what the cap is compared against, what the installments are built from and what is stored, with its own
refusal code, and a test over exactly these cases.

Open question raised with it: an installment advance never passes a cap check at all, because the cap block runs only for
`advance_type == "regular"` (`app/advance_workflow.py:217`) and `reserved_amount` counts regular advances only (`:74`).
Nothing in the tree records why installments are exempt, so this waits on the decision.

## Next batch, item 3: the 98 raw codes on the audit log and the sync conflict screen

Status: the code half is verified done on `0cfda3dd` (14 Dec 2026); the recorded review step is what remains.
Every action code written in `app/` - 138 distinct codes - has a label in `ACTION_LABELS` or `STATUS_LABELS_AR`; the one
apparent miss was the argparse `action="store_true"` matched by the same pattern, not an audit code. The remaining step
is the one the record asks for before any further wording: the table of codes and the twelve sentences goes for review
first.

Recorded here on purpose, after the standing batch (11:41 PM). Mo answered "look
at what is right and do it", so the twelve sentences below are the rule the rest follow. They are formal Arabic and say
what happened in a manager's words, not a literal translation of the code:

1. The same field was changed to two different values, one on this device and one on the main device.
2. The record was deleted on this device and edited on the main device.
3. An edit to a record that was already deleted.
4. A record created with the key of a deleted record.
5. Two different values under the same unique identifier.
6. An advance form was printed.
7. The annual leave balance was settled.
8. Marked Excel only.
9. Unmarked Excel only.
10. An exception to the advance limit.
11. An advance installment was moved to another month.
12. The weight of an absence day was set.

What the work needs:
1. Pull the codes out of the code itself, not from memory: every code that exists and is actually used, and a report of
   any code that cannot be found.
2. Arabic, English and Chinese for each, in the same voice. A code that does not fit one of the twelve gets a new
   family, recorded in a separate list.
3. Send the table to Instinct for review BEFORE implementing anything.
4. Name any code that reaches the user somewhere other than the audit log and the sync conflict screen.


## Next batch, item 4: prove the clearance sheet and the payroll row agree to the piastre

Status: not started, after the standing batch (11:45 PM).

`clearance_net_dues.salary_due_line` computes the last month's salary due with `Fraction` and rounds half-up once. Payroll
is supposed to use the same rule since ORDER-1. What is missing is the proof that the two agree for the same month, to
the piastre, on the same inputs: not that they are close, that they are equal. Build the case on a migrated database
through both real entry points, not by recomputing either side by hand.

## Next batch, item 7: six audit codes raw on the audit screen, and a gate nobody runs (do it with item 3)

Status: verified done on `0cfda3dd` (14 Dec 2026), all four parts:
1. The six actions now have three-language labels in `ACTION_LABELS` (`app/audit_display.py`).
2. `scripts/i18n_backend_audit.py --check` runs in CI on Linux and Windows (`.github/workflows/tests.yml`, both jobs),
   and `tests/test_i18n_backend_gate.py::test_every_internal_refusal_in_this_tree_is_either_worded_or_listed` now runs
   it over the real tree instead of a temporary folder.
3. The backend gate passes: "every refusal, action label and sync reason has owner-facing wording".
4. The five conflict reasons resolve through `STATUS_LABELS_AR` (`app/audit_display.py:490-494`), which is the catalog
   `_status_label` reads (`app/main.py:720`), with `ACTION_LABELS` as the fallback; the template's `c.reason|status_label`
   therefore prints words, not codes.

The older text below is kept as the record of the state on `edfa0e6`.

1. Six audit actions reach `/settings/audit` raw in Arabic and English: `sync_scope_changed`, `sync_scope_refresh_pressed`,
   `sync_scope_refreshed`, `main_is_reference`, `permission_definition_changed`, `full_refresh_requested`. None is in
   `ACTION_LABELS` (`app/audit_display.py:47`, 205 entries), and commit `2c2df14` claims every code has a three-language
   label. Measured 6/6 raw in ar and 6/6 in en.
2. `scripts/i18n_backend_audit.py` is blind to half of them: it sees the three `sync_scope_*` and misses the three that
   arrive as `reason=` through a helper that writes the `AuditLog`. And nothing runs it: it is in neither `tests.yml` nor
   `run_ci_suite.py`, and `tests/test_i18n_backend_gate.py` exercises it on a temporary folder instead of the real code.
   The gate is green while the defect ships. Wire it into CI on Linux and Windows and point the test at the real code.
3. Three refusal sentences and one AI sentence reach the screen with no EN/ZH: `app/forms_routes.py:344`,
   `app/advance_policy_routes.py:60`, `app/leave_annual_settlement_routes.py:70`, `app/ai_assistant.py:343`. Measured:
   `GET /forms/leave?leave_id=999999` in an English session returns a translated title with a 28-character Arabic reason.
   The gate cannot see it because it visits pages without parameters.
5. Extension (11:58 PM): the five conflict reason sentences print raw in ar, en and zh on
   `/sync/conflicts`: `unique_collision`, `same_field_changed`, `delete_against_edit`, `edit_on_deleted`,
   `create_on_deleted`. Only two of them have an explanatory sentence (`create_on_deleted`, `edit_on_deleted`). The
   cause: the five Arabic labels do exist in `ACTION_LABELS` (`app/audit_display.py`), but the template prints
   `c.reason|status_label` and `_status_label` (`app/main.py:552`) reads `_STATUS_AR`, which holds none of them. The
   label sits in the wrong catalog, and the gate reads `ACTION_LABELS`, so it reports "add a label" instead. Fix both:
   the template reads the catalog that actually holds the labels, and the gate checks the catalog the template reads.

4. Small correction: the `i18n_runtime_gate.py` docstring says it needs no external service. It does: without
   `DATABASE_URL` it exits 2.

## Next batch, item 11: prove the clearance sheet actually prints for a complete employee, in all three languages

Status: not started (11:59 PM). Found while fixing a red test.

Until F-O2 landed, the only thing proving the clearance print route produced a sheet was the warn-only branch that let a
form with no linked employee print. F-O2 removed it, and no other test in the suite asserts `<section class="sheet">`
from `POST /forms/clearance/print`. So the whole print path (one sheet, one letterhead, the band logo, the article 125
warning, the difference warning, the audit row written after the render) was covered only by a path that no longer
exists; if it breaks again nothing will say so.

Status: verified done on `3afce813` (14 Dec 2026). `tests/test_clearance_print_sheet.py` posts a complete employee's
clearance in ar, en and zh and asserts, every time, one sheet, one letterhead band and the one document the hotel prints;
a refused print renders no sheet and writes no audit row.

One correction to the sentence this item was written with: the sheet does not print "in the posted language only". The
printed clearance is one fixed Arabic form with a Chinese label beside every field, marked `data-fixed-direction`, and it
follows the shape of the approved document the owner signed off on 4 Dec 2026. The one-language rule governs the
screens, not the documents whose form he approved. The test therefore pins the sheet the hotel prints rather than a
per-language variant, and the audit row for a difference is written once per printed sheet (the article 125 warning row
is covered by `tests/test_forms_screens.py`).

## Fixed 14 Dec 2026: the register's two rounding-gap columns carried one title

When a month needs both gaps - one inside the earnings and one inside the deductions - the register printed both under
«فرق التقريب», so the finance reader could not tell which group a gap belonged to. Naming only, no column, figure or
order changed: the earnings gap is «تقريب مستحق» / "Earnings rounding" / «应发舍入差额» and the deductions gap is
«تقريب خصم» / "Deductions rounding" / «扣款舍入差额». The payslip keeps its single «فرق التقريب» line, where there is
only one. Rendered with both columns on the page in Arabic, Chinese and English and read by eye.

Decided 15 Dec 2026 and recorded here so it is not reopened: the payslip and the custom report keep «فرق التقريب» and
the register keeps the two names. A payslip prints one gap line, so a single title cannot be read as the wrong group,
and renaming it would make the same figure read differently on two documents the clerk holds at once. The register is
the only document where both gaps can stand side by side, which is the case the two names exist for.

## Note on LIM-1: the ceiling only measures the top

`MONEY_COLUMN_CEILING` refuses a figure above what the money columns hold. There is no lower bound: a negative figure is
only refused where its own rule refuses it, not by the ceiling check.

## Note: the Chinese word for the end-of-service award

The clearance sheet's Chinese paragraph says «离职补偿金» (severance) where it used to say «服务终奖» (end-of-service
award). The change stays  and it is the only place the sheet names that payment, so the sheet is
consistent with itself. Recorded here so the wording is on the record with both terms.

## Question for Mo (not implemented): the salary certificate and the figure the clerk types

The certificate prints the approved month's total. Should a typed figure that differs from that total be refused (the
sheet does not print at all), or may the clerk issue the certificate with the figure they typed? The refusal came in with
a comment that credited a decision no message or recorded item supports, so it is reverted and the question stays open
Until Mo answers, the sheet prints what was typed, as it did before that change.

## Question for Mo (not implemented): which carry grant a day comes off

A carried day is taken off the grant the person names on the screen. An automatic oldest-first order (FIFO) was built on
the direction on 9 Dec 2026 and has now been removed back to the older behaviour (the caller names the grant), because
no entry in the decision log supports it and the screen already lets the person choose. Question for Mo: should the
program pick the oldest grant by itself, or does HR name the grant each time?

## Question for Mo (not implemented): the carry-grant failure sentence never says why

Saving a carry grant that the service refuses answers 400 with one generic sentence, «تعذر حفظ المنح. راجع مصدر السنة
والمدة والجلسة؛ لا يوجد منح جديد محفوظ.», whatever the real reason was (`app/leave_carry_grant_routes.py`, `fail()`).
The real reason now goes to the log with its type and text (10 Dec 2026 12:55 AM), so the hotel can be supported,
but the person at the screen still cannot tell why. Showing the actual reason on screen is a screen change and Mo's
decision, so nothing on screen changes until he answers: show the real reason, or keep the one sentence and read the log?

## Question for Mo (not implemented, do not act on it): an employee with no register entries for the month

The month projection (`/leave/month-preview`) blocks the row and says the review comes first when the employee has no
register entries for the shown month (`app/leave_month_preview.py:73` -> the route's blocked row). The alternative is to
leave that employee off the screen instead of blocking the row. Both are defensible: blocking tells HR there is work to
do, leaving it out keeps the screen to the employees who can be computed. This is screen behaviour, so Mo decides
(10 Dec 2026 12:31 AM: option (c) refused for now). Nothing in the code changes until he answers.

## Next batch, item 9: display only, no figure and no value changes (do it with items 3 and 7)

Status: done, measured on `0d52d2f2` (10 Dec 2026). What was already in the tree: 1 in `068a147f` (the separator follows
the page language in all four joins of `payroll_run.html`) and 2 in the same batch and after it (`|fmt_money` on the
simulation columns, `forms_clearance.html:17`, `leave_annual_settlement.html:6`, `leave_termination_decision.html:43,49`,
`employees.html:74`). What this batch did: 4 (the term is «جدول الورديات» in the threeway paragraph as it already was in
`base.html`, and `tests/test_i18n_page_purity.py::test_the_shift_schedule_term_is_written_one_way` fails on the old
spelling) and 5 (the `app/digits.py` docstring now names the two exempt forms). Item 3 measured: the four pages the
purity test covers carry no Arabic in en or zh, and the base chrome rides on all four.

Settled 10 Dec 2026 (13:02), not changed: `/leave` in en and zh carries the Arabic leave-type names («سنوية»,
«مرضية», «عارضة / طارئة», «عطلة رسمية», «راحة أسبوعية», «بدون أجر») inside the hidden `data-tr-kind="leave_type"` inputs
of the translation editor. The visible page is pure English/Chinese. The standard was written wider than it meant (see
the purity standard below), and hidden metadata that feeds the translation editor is not text that reaches the user. A
later improvement, not before delivery: send the source term by id instead of by its Arabic text, which needs a lookup in
the catalog and changes the editor's path.

1. An Arabic comma on an English or Chinese page: `payroll_run.html:14, 40, 45, 50` join with `"، "` inside the Jinja
   expression, so the translator never sees it and "1001، 1002" comes out with an Arabic comma in en and zh. The
   separator follows the page language (`,` / `，` / `،`).
2. Twelve amounts print raw with no thousands separator next to amounts on the same screen that have one ("1234.50"
   against "1,234.50"): `payroll_run.html:315, 317, 318, 333, 335, 336` (the simulation's net_before/net_after/net_delta
   and the totals, which arrive as `str(money(...))` from `payroll_simulation.py:213, 239`), `forms_clearance.html:17`
   (the remaining debt), `leave_annual_settlement.html:6` (`basic_salary`, `cash_egp`), `leave_termination_decision.html:43,
   49`, `employees.html:74`. They take `|fmt_money` (or `fmtnum` for a figure with no fraction).
3. Thirteen strings with no translation (not money): `threeway_review.html` 8, `sync_status.html` 3, `base.html` 2.
4. One term written two ways: the same thing is «جدول الورديات» in `base.html` and «جدول الشيفت» in `threeway`. Unify
   them; this is a wording fix Instinct has authorized.
5. Description only: `digits.py`'s docstring says "every language, screen and report" while the code exempts
   `/forms/salary-certificate` and `/forms/clearance` (`DIGITS_UNCHANGED_PATHS`, `main.py:738`) by Mo's 1 Dec decision.
   The behaviour is right; the docstring gets corrected.

## Measured, not implemented: the empty cell (item 10) refuses five projection tests

Instinct asked on 10 Dec 2026 to treat an empty cell on a service day like a missing row, so the same file in two shapes gives
one answer. Implemented as `not has_evidence(entries[day])` it refuses five tests in
`tests/test_department_workbook_projection.py`, and the accrual moves: a fixture that lists all 31 days with a code (U)
gives a weekly entitlement of 0.14 where the blank-cell fixture gave 4.43. So blanks are not being read as "worked" today;
the old figures were computed with them read some other way. Which code an empty cell means in the hotel's file is the
owner's answer, not a guess, so the change is reverted and the question is open.

## Next batch, item 10: an empty cell in the departments file counts as a working day, silently

Status: not started (11:58 PM). Measured on `edfa0e6`.

`app/department_workbook_projection.py:145` checks only `entries.get(day) is None`. An empty cell on a service day lets
the projection continue: the day never enters `unresolved_target_days` (measured 0) and the entitlement comes out 5.00
with no U/S deduction. The same fixture with the row absent entirely raises `UnknownEmployedDay(basis=...)`. The comment
at `:50-54` claims `EMPTY_CELL` is used in every check in the module; it is not.

The fix follows the intent already written there: an empty cell on a service day is treated like the missing row, so the
day enters `unresolved_target_days` and HR is told. No day is deducted and nothing is guessed (Mo's rule: no machine
deducts a day; the decision is the manager's).

Same item: the `UnknownEmployedDay` sentence prints as full Arabic in en and zh, because the `<p>` is generated as one
merged string and the date comes from `format_arabic_date` with no language condition
(`department_workflow_routes.py:173`).

## Next batch, item 12: the ten-year tier still counts the hotel's years only (second after the push)

Status: not started (12:16 AM). Mo was told on 9 Dec 04:59 that the ten years now count previous
service with another employer, not only the years at the hotel, after Instinct decided the earlier reading (hotel years only)
contradicts article 124 of law 14/2025, which says "with one employer or more". The code is still on the old reading.

- `app/leave_tier_preview.py:59-67` computes `service_year - 1 >= 10`, i.e. the hotel's years; previous service is
  ignored (docstring `:37-43`), and `docs/OPEN_ITEMS.md:460` attributes that to "Mo's decision of 30 Nov".
- The fix: the basis is the hotel's years **plus the recorded previous service** (the field that was added). First check
  that the field actually reaches the tier calculation, and say so if it does not.
- `docs/OPEN_ITEMS.md:460` gets its source: the 9 Dec 04:59 message plus article 124.
- Any employee whose balance moves because of the correction must appear in a report, so Mo sees who was affected before
  anything is carried forward.

## Next batch, item 13: absence and lateness are deducted at one month-wide day rate (with ORDER-1)

Status: verified implemented on `0cfda3dd` (14 Dec 2026) - the paragraph that said "not started" described an older
head. The recorded answer means the rate of the day the deduction falls on, and that is what the code does: `_write_absence_day_rates` (`app/payroll_workflow.py:726`) walks the employee's `basic_salary` changes and stores
the rate in force on each absent day in `payroll_item_day_rates`, the run passes `mid_period_basic_changes` at `:1207`,
and `absence_deduction_for_days` (`app/payroll_math.py:100`) sums those rates and rounds once. Lateness and early leave
take the same path through `_write_lateness_day_rates` (`:697`) and `_rewrite_lateness_day_rates` (`:673`).

Measured through the real creation route on `0cfda3dd`, basic 9,000 until 15 Nov and 6,200 from 16 Nov:
- absence on the 10th and the 20th: stored day rates 9,000 and 6,200, `absence_deduction` 506.67 = (9,000 + 6,200) / 30.
  One rate for the month would have read 600.00 (9,000) or 413.33 (6,200).
- lateness, 15 minutes on the 10th and 15 on the 20th, daily hours 8: stored rates 9,000 and 6,200, figure 15.83 =
  (9,000 x 15 + 6,200 x 15) / (8 x 30 x 60); one rate would have read 18.75 or 12.92, and the figure recomputed from
  the stored rows is the same 15.83.

The older text below is kept as the record of what the code did before the day rates existed.

The effect: if the salary drops on the 16th, an absence before the 16th is deducted at the new, lower rate.

The fix: deduct at the rate in force on the day the absence happened, so the month is split at the salary change points,
each span at its own rate, rounded half-up once at the end. The proof test is a salary change in the middle of the month.
This lands together with ORDER-1 (the absence deduction), in one commit, not twice.

Order after the push: 8, 12, 13, 5, then 3 and 7 together, then 6, then 1 and 2, then 4; items 9 and 10 ride with 3 and 7.

## Next batch, item 8: the installer and the desktop icon lose the Arabic error message on Windows (first after the push)

Status: verified done on `37102a28` (14 Dec 2026). `setup.ps1` sets `PYTHONUTF8` before its first Python call, so a
piped Python step writes the refusal in UTF-8 instead of raising `UnicodeEncodeError`. `app/startup_message.py` writes
the sentence to stderr in UTF-8 with errors replaced, and where there is no console at all (pythonw) it writes
`var/launcher.log` and shows a message box; `app/config.py` and `app/launcher.py` both use it. One measured lesson is
written into the helper: a message box is modal, so it is shown only where a person can click it - never under the test
suite, never when `MYHOTEL_NO_DIALOG=1` - because the first version opened one in the suite and a Windows CI session
waited on it until the 1500 s cap.

First because the hotel's laptop is the machine that receives the system, and every Arabic error message is lost there.

1. The installer: `setup.ps1:97` pipes every step (`& $Step 2>&1 | Out-String`), and Python with a piped stdout uses the
   ANSI code page (cp1252). `app/config.py:130-140` prints the refusal message in Arabic and Chinese on `stderr`, so it
   raises `UnicodeEncodeError` instead of showing. The process exits 1, the sentence written to say why never appears,
   and the installer reports "initialize_database exit code: 1" and blames the database. That is exactly the incident
   recorded in `setup.ps1`'s own comment (9 Dec): "exited non-zero with no output and the script blamed the Windows
   service". Fix: `$env:PYTHONUTF8 = '1'` in `setup.ps1` before any Python step.
2. The desktop icon, which is worse: it runs `pythonw.exe -m app.launcher` (`setup.ps1:430`), and `pythonw` has no console,
   so `sys.stdout`/`sys.stderr` are `None`. Bad settings make `print(..., file=sys.stderr)` in `config.py` raise
   `RuntimeError: lost sys.stdout`; the launcher catches it and shows a generic "could not start" MessageBox, so the real
   cause never arrives. An unknown key in `.env` makes `warn_unknown_env_keys()` (`config.py:175-182`) print an Arabic
   warning to stderr, and under `pythonw` a warning becomes a failed start: the program does not open at all.
   `app/launcher.py:50` is the same. Fix: one safe print helper that writes to `var/launcher.log` and shows a MessageBox
   when `sys.stderr is None`, and reconfigures to utf-8 with `errors="replace"` when it exists; same guard in
   `launcher.py:50`.

Order after the push: 8, then 5, then 3 and 7 together, then 6, then 1 and 2, then 4.

## Next batch, item 5: the two Windows failures and the Windows shard (highest priority after the push)

Status: verified done on `0cfda3dd` (14 Dec 2026), all four parts:
1. `scripts/i18n_audit.py:16` reconfigures stdout to UTF-8, so the Arabic dump no longer dies on a cp1252 console.
2. `tests/test_pyflakes_gate.py` no longer reads a possibly-`None` `done.stdout` while reporting; it asserts the return
   code and prints both streams.
3. The Windows job runs three shards (`Windows runner compatibility (Python 3.11, shard 1/3, 2/3, 3/3)`), all green on
   `0cfda3dd`.
4. All four i18n gates run in the Windows job as their own steps (screen audit, backend audit, runtime gate, catalog
   drift), each with its reason written beside it; a red one would fail that job.

Windows is the machine the hotel actually runs, so this rests on the Windows job being green on the head rather than on
a developer box.

1. `scripts/i18n_audit.py` dies on Windows: the console is cp1252 and the script prints Arabic in `dump()` (`:158`), so
   the first Arabic character raises `UnicodeEncodeError` and kills it. The failure happened in the third section
   (BILINGUAL MIXED STRINGS), after the two missing-translation sections had printed, so the content was fine: printing
   was the crash. Fix in the script (`sys.stdout.reconfigure(encoding="utf-8", errors="replace")`), and sweep every
   script the installer path runs that prints Arabic, because any Python script printing Arabic on a Windows console
   breaks the same way. Also: the gate only sees the catalogs in `PLUGIN_MODULES` (`app.i18n` EN/ZH plus
   `threeway_text`, `threeway_review_routes`, `schedule_routes`), so a module with a `TEXT` map that is not registered
   there counts as translated without being translated. Review the registration.
2. `tests/test_pyflakes_gate.py:20`: `done.stdout` is `None` on Windows, so the test dies while reporting the failure.
   Use `(done.stdout or "") + (done.stderr or "")`, which then shows ruff's real Windows output.
3. Shard the Windows job three ways once it passes: `--shard N/3` in `scripts/run_ci_suite.py`, taking
   `sessions[N-1::3]` (sessions, not files, because splitting files breaks the shared-database-per-session model), with
   the "no database exists yet" pre-check limited to that shard, and `matrix: shard: [1,2,3]` in tests.yml. Expected
   ~56 minutes per shard instead of 167.7, with no increase in `timeout-minutes`.
4. After (1), add both i18n gates to the Windows job, after the migration step; its `DATABASE_URL` is already set at job
   level.

## Next batch, item 6: the ORDER family is six places, and 29 unrounded quantize calls

Status: ORDER-1 and ORDER-2 are in the tree, ORDER-3 is verified done on `0cfda3dd` (14 Dec 2026), and the
remaining `quantize` calls are classified below.

Verified 14 Dec 2026: `stored_absence_refund` (`app/staff_actions_workflow.py`) multiplies first and divides once, with
the measurement of the older behaviour recorded in its own comment (168 of 100,000 cases a piastre short). Of the 18
`quantize` calls left in `app/`, 14 are two-decimal validations (a value that cannot carry a third decimal, or a
comparison that never stores a figure) and 4 were money roundings on the default banker's mode: the clearance
difference's computed and typed figures (`app/forms_routes.py`), the AI's remaining advance balance
(`app/ai_hr_queries.py`) and the review screen's baseline average (`app/pre_payroll_review.py`). Those four now use
`money()`, and `tests/test_money_rounds_half_up_everywhere.py` fails if the default mode comes back to any of the three
modules.

Fix once, not one item per turn: multiply, divide once, round half-up
once.

1. `payroll_math.py:46` `absence_deduction` — done locally (ORDER-1).
2. `payroll_math.py:54` `prorated_new_hire_salary` — dead code, no caller: recorded, not fixed.
3. `payroll_workflow.py:554` overtime in `recompute_payroll_item` — done locally (ORDER-1).
4. `lateness_rules.py:193` lateness deduction — done locally (ORDER-1).
5. `overtime_day_award.py:81` the daily award — ORDER-2, recorded as item 1 above.
6. `staff_actions_workflow.py:340` `stored_absence_refund` (ORDER-3): `(stored_deduction / stored_days * weighted_days)`
   divides before multiplying. Example: 0.11 stored deduction over 6 days, 3 days refunded, exact is 0.06 and the code
   gives 0.05; the review measured 133423 of 4013694 cases (3.3%) returning a piastre short. This is money paid back to
   the employee through `create_attendance_adjustment` (`is_financial=True`). Also
   `staff_actions_workflow.py:275` `suggested_adjustment_amount` quantizes with no `rounding=`, so it rounds half-even.

The proof test for the whole family: a property test over piastres 1..200000 x days 2..31 x every weight against
`Fraction` half-up, expecting zero differences, and the case (0.11, 6, 3) must return 0.06.

Also in this item: the review swept all 36 `.quantize(` sites and 29 have no `rounding=`, so they round half-even while
the rule is half-up. 15 of them are on a computed amount: `advance_workflow.py:79, 108, 109, 114, 218, 226, 227, 357,
457` (the advance cap and the exception share: a cap landing on half a piastre can refuse an advance that should pass),
`main.py:3148, 3161` (the same cap on the advance screen), `advance_repayment_schedule.py:32, 58` (already inside
AMT-1), `staff_actions_workflow.py:102, 275`. Rule: any `.quantize(Decimal("0.01"))` on a computed amount uses
`money()` or `rounding=ROUND_HALF_UP`. The three display-only ones (`ai_hr_queries.py:996`, `pre_payroll_review.py:219`,
`experience_certificate.py:38`) are optional, but cleaner through the same helper.

## Rounded approved amount and carried remainder (parked)

Status: not built, on purpose.

Context: the HR reconciliation approval stores only digests, the reason and who approved. It stores no amount and posts nothing to the ledger (the audit row records posted=False). The approval page shows the exact value. When the exact value is a rational with no finite decimal (for example 16/7), the page shows the exact fraction and a two-decimal number after the symbol "≈" for display only (ties to even, same rule as app.leave_exact_amount.display_days). The approved value is the exact one.

Proposal (parked, not a decision): once approved amounts are posted to the ledger, HR could see and approve a normal two-decimal number. The system would round once by the existing ties-to-even rule, store BOTH the exact value and the rounded approved value together with the rule, and carry the small difference forward so repeated approvals never drift or lose days. No blocking and no manual fixing. The team chose the display-only option for now and parked this until ledger posting exists; the final rounding design is still to be decided with Mo.

Why parked: this needs a stored rounded-amount and remainder field (a migration) and a ledger posting path. Neither exists yet. Build them together, with tests that repeat approvals and show zero cumulative drift.

## Refresh stage-source-manifest before desktop-native-prep work (tracked)

Status: not done, on purpose. No regeneration now.

Context: `verification/desktop_native_prep/stage-source-manifest.json` had 77 of 285 entries whose hashes differ from the files at an older base commit. Recomputed on 29 November 2026 at 8d9c366 (sha256 of all 285 listed paths against the working tree): 109 of 285 differ, none missing. The count moves as files change, and the desktop-native-prep stage fixture was failing its own hash check before the housekeeping bundle. The workflow only runs when files under `verification/desktop_native_prep/` change, so pushes elsewhere never exercise it.

Next step: regenerate the manifest as its own reviewed change, immediately before any desktop-native-prep work starts.

## Security roster department rule (fixed)

The roster coverage check used a different department rule from the attendance history function. For a date before an employee's first department change it returned the CURRENT department. Example: Sara worked in Reception until 10 Nov and moved to Housekeeping on 10 Nov. For 3 Nov the history rule says Reception (correct) but the roster check said Housekeeping. Both now use the history rule: start from the current department and undo every change that takes effect after the date.

## Roster department history: error wording (note)

`department_on` in the security roster check raises `employee_department_history_is_incomplete` for a malformed old value, while the attendance history function raises `employee_department_history_is_inconsistent` for its consistency check. Same malformed data, different message. Harmless; unify the wording if both paths are touched again.

## What setup seeds (decision by Mo, 27 Nov 17:35)

Setup pre-creates only structure rows: 8 departments (Reception, Security, Housekeeping, Maintenance, Administration, HR, Finance, Purchasing) and the approved shift patterns for Administration, Reception, Security, Housekeeping and Maintenance. The departments keep their Latin names on the Arabic screen on purpose, not by oversight: Mo's decision of 1 Dec 2026 (12:55, 12:59, confirmed 19:45) is that departments and job titles are English in every language, and `app/localized_names.py` implements it; raised again on 9 Dec 2026 from a CI observation and closed as by design. It creates no employees, no balances and no sample records. The administrator account is created from the password typed at setup. `tests/test_fresh_install_has_no_business_rows_pg.py` guards only the schema step (scripts.initialize_database), which leaves three system tables non-empty. The departments and shift patterns are added afterwards by scripts.seed_departments and scripts.seed_shifts, run from scripts/windows/setup.ps1 (lines 105 to 108).

## Unused local variables left on purpose (two of the original four are now used)

Ruff F841 reports assignments that were not removed because each could hide lost logic or a side effect. Check each before deleting.
- `app/attendance_reconciliation.py`: `has_fingerprint_evidence` is now read: a day with a fingerprint punch and no assigned schedule is kept for review instead of being skipped (checked at bef557c, line ~454). It is no longer a dead assignment.
- `app/leave_month_review_routes.py`: `target` is now read after assignment (`target.year`, `target.month`, and the service-period comparison in `overview`, checked at bef557c). No longer dead.
- `app/leave_opening_apply.py`: `effective = date.fromisoformat(payload['effective_start'])` is never used again, but it also rejects a malformed date. Keep the check, drop the name.
- `app/leave_synthetic_register.py`: `employee = db.get(..., populate_existing=True)` is not used; the call refreshes the row.
The CI gate (`tests/test_pyflakes_gate.py`) checks F401, F811 and F601 only, so these do not fail CI. The two remaining ones are cosmetic; touch them only when their files are edited anyway.

## From the Mido/Muse end-to-end run of d89159a (27 Nov 2026; their claims, checked by Instinct against the code)
- Installment advance paid after its first payroll month started: that month's installment is never deducted (`app/payroll_workflow.py`, draft and close only take the run's own month). Decided by Mo on 2 Dec 2026 (18:45, relayed): the calendar month of the payment date is the payroll month (paid 1-31 Dec deducts in December, 1-31 Jan in January), even if that month's draft is already prepared. Built in 0015 (e4da694; tests/test_advance_deduction_month_at_payment.py). Original line kept in docs/مهملات/SUPERSEDED_RULES_AR.md section 22.
- Forms that need every field (employee edit, staff action with a `YYYY-MM` month) answer a missing or wrong field with FastAPI's raw 422 JSON. Browser forms always send every field, so only other clients see it. Not changed; fix later if cheap and safe.
- Checked and not reproduced: the claim that `GET /reports/monthly.pdf?month=2026-11` with no report options says "choose a valid month". The route says "invalid monthly report options" (test added).
- Fixed: raw Python text "Invalid isoformat string" in `/attendance/manual` and `/attendance/{id}/approve` errors; they now return a translated fixed message.
- الترجمة: قرار Mo 1 ديسمبر 19:45 «اقتراح فقط، لا ترجمة عند الحفظ، ولا يُمنع الحفظ لنقص لغة» بُني في 0028 (الفرع واسم الموظف اللاتيني اقتراح لا يُملأ عند الحفظ). المستثنى بقرار Mo 2 ديسمبر 22:07 «1»: مسار تصحيح الاسم المعتمد يملأ الاسم اللاتيني الفارغ من القاموس ولا يستبدل اسمًا مخزَّنًا (app/main.py قرابة 5680). لا بند مفتوح هنا.

## Receipt form text is temporary (waiting for Mo's sample)

`app/templates/forms_receipt.html` says on the page itself that its text is temporary until the owner's sample arrives. The form prints and saves nothing; only the wording is open. Replace the text when Mo sends the sample, in all three languages.

## Audit page and backup: who may see what (settled for the audit page only)

Mo's reply "2" at 18:41:02 on 3 December 2026 (quoted question with three options) settled the audit page: the HR and Finance accounts may open it read-only, while backup creation, restore and the passphrase stay with the HR manager (system administrator) alone. Before that answer the split came from the standing item-85 default, which Mo had never been asked about. There is no write route on the audit page, so no separate write decision is needed. Device pairing and enrollment went back to the system administrator alone at 20:08 the same day (527b740); sync status, the refused list and sync-now stay open to the other two accounts.

## Fixed in 3c, kept here as a record of what the code used to do
- The payslip receipt offered only cash and bank transfer while payment offered the four decided methods; the receipt now reads the one list in `app/payment_methods.py` (0026).
- The payroll report's allowances column left out the allowance catalog rows, so the row did not balance against net pay.
- The per-employee report breakdown left out the catalog allowances, the leave cash and the carried-in deduction, and listed the salary basis as if it were a summand; the lines now add up to the net.

## Fixed from the second review round (c425a98, 4 Dec 2026)

Three review findings, checked in code at 45cfd62 and now written into `USER_GUIDE.md`:
- Clearance form with no employee selected: the gate used to return nothing. It now prints the typed form and the screen alone carries the warning «تنبيه: لم يُحدَّد موظف، فلا يمكن التحقق من المستحقات والدين. الورقة تُطبع بما كُتب في الحقول.» (`NO_EMPLOYEE_WARNING`, `app/forms_routes.py`, rendered in the `forms_print.html` toolbar `.warn` span, never on the printed sheet). Decision 3 (warn only, no block) is unchanged. Guide: section 16أ item 1.
- Backup during a restore: `create_backup` now probes the restore lock shared and non-blocking on its own connection (`_restore_in_progress`, `app/backup_workflow.py`) and records a failed run with `A backup restore is in progress; this backup was skipped.` and no file, instead of a success for a database a restore is swapping. The `pre_restore` snapshot is never skipped. What a successful backup means is unchanged. Guide: section 9 item 14.
- Excel report datetimes: `_excel_datetime` (`app/reports.py` lines 35 to 43) converts aware values to Cairo wall time before dropping the tzinfo, at the leave-balance, staff-action and payroll-payment cells; the report builder's staff-action date column does the same (`app/report_builder.py` line 1114). A record after 22:00 Cairo no longer shows the previous day. Guide: section 8 item 13.

## The lateness batch of 4 Dec 2026 (ui-overhaul 2d6c161), what is built and what is not

Mo confirmed the ladder on 4 Dec 2026 (01:00:14, 01:00:50, 01:01:05, 01:02:25, 01:02:43, and the waiver answer "1" at 01:24:13; checked against the WhatsApp rows). Read in code at 2d6c161:
- Built: `app/lateness_rules.py` carries the bands (1-3 ignored, 4-8 counted with six allowed, 9+ deducted at once and counted, early departure separate with 1-6 ignored and over 6 deducted and never counted), the cancel cancels lateness only, and a waived day counts toward nothing. `proportional_cancel_threshold` scales the cancel threshold for a partly worked month and is passed by both the close and the refresh. `_refresh_item_lateness` re-runs the month's rules before approval and skips a figure HR typed (`lateness_manual`, migration 0120) and any item with a recorded payment.
- Closed at f36c788: the six allowed 4-8 minute lates now scale with the days worked, and both figures round down (`month_lateness_limits`, 4afe57a and d1c2554). A 16-of-31 month allows 3 and cancels at 4. The guide and BRG were rewritten on the floor rule; the earlier ceiling wording is in مهملات 33.
- Half built at f36c788: `decide_deduction_line` records approve or cancel per deduction line with reason, user and time (migration 0121), a cancelled line leaves every total and prints at zero marked «ملغى» in the payslip (16584db), and reopening the run clears the decisions. Closed at f02c3ce: `approve_deduction_line_route` and `cancel_deduction_line_route` (app/main.py 3668, 3677) and the «اعتماد الخصومات وإلغاؤها» card on the payroll run page (payroll_run.html 122) put mockup 1 on a page, with EN/ZH wording (i18n.py 6810, 6811). Day-by-day waiving from the lateness permissions page stays as it is.
- **Text that contradicts the rule (code, not docs):** `app/templates/lateness_permissions.html` line 62 and its English and Chinese wording in `app/i18n.py` (6793, 6794) still say a cancelled day keeps counting toward the nine and the warnings. Mo's answer at 01:24:13 on 4 Dec 2026 made a waived day count toward nothing, and `app/lateness_rules.py` skips it before any branch. Fixed at f02c3ce: c6ccd90 rewrote the sentence in AR, EN and ZH (now «اليوم الملغى لا يُحتسب في عداد التسعة ولا في التنبيهات») with tests/test_lateness_page_text.py guarding it.
- Also fixed in this batch, read in code: expired days are bounded by the service period and cash-out and exact-adjustment rows are kept out of the carry-expiry check (b013914, 3bcc214); a standalone annual release's audit counts as proof for carry consumption (f80735b); after an opening is applied a replacement opening source is refused and a reviewed exact adjustment is the exit (26fa92e, 10a6d3e); 76e4b1c (4 Dec 2026) later split the two: a successor *source* may be confirmed after the opening is posted, while a second *opening* stays refused at review and apply.
- Also in this batch, checked in code: a text time cell with one AM/PM marker is read as 14:30 / 00:15 (`_with_meridian`, `app/attendance_import.py`); a P day's worked minutes use real elapsed time and a clock-change day goes to the HR review list with the wall-clock minutes and an "uncertain" note (`_handle_p`, `app/department_file_auto.py`, `local_elapsed_minutes_detail`); the ten-year service tier now applies in the preview as it does in `day_tier`, and a single-segment receipt no longer raises IndexError (`app/leave_tier_preview.py`, `switch_day` in `app/leave_tier_recalc.py`); a cash-out receipt dated before the opening basis is not subtracted twice and posted carry-expiry days are subtracted from the cap (`opening_basis_date`, `expired_days` in `app/leave_termination_decision.py`); a cancelled leave record's use row is accepted only beside its reversal (`app/leave_cash_out.py`); the report-preset save error has English and Chinese wording (`app/i18n.py`); `absence_days` is typed Decimal (`app/payroll_math.py`). The payroll close now prefetches its rows (same rows, same order, fewer round trips).
- The device edit policy comment in `app/sync_apply_writer.py` now describes what Mo decided (finance edits like HR, HR gets a notice) instead of calling finance read-only. Behaviour unchanged; the comment was the wrong part.

## Open after the deduction-screen batch (f02c3ce, 4 Dec 2026)

- Closed at afd6177: the two absence-refund refusals are now named constants (`NO_ABSENCE_REFUND_MESSAGE`, `EXCESS_REFUND_DAYS_MESSAGE`, `app/staff_actions_workflow.py`) and the page shows them in AR, EN and ZH through `_attendance_adjustment_error` (`app/main.py`) and the `staff_actions.html` banner: «الشهر ده مفيش خصم غياب في مرتبه، فمفيش مبلغ يترجع.» and «عدد الأيام أكبر من أيام الغياب المخصومة في مرتب الشهر ده.», with a generic line for any other cause.
- The deduction card covers the four lines HR can change by design (lateness, absence, other, sanctions). Insurance, taxes and the advance stay out; that is recorded in BUSINESS_RULES_GUIDE 3.5 item 8 and is not an open item unless Mo asks for them.

## The language batches and the export warning (f575abb, 4 Dec 2026)

- 331c900 applied Mo's approved Arabic terms from 28 Nov 2026 (his «موافق» at 11:14:02 on the before/after list, and «نعم» at 11:50:43 on applying it): «الراتب» instead of «المرتب», and «ج.م» as the currency label. USER_GUIDE was brought onto the same terms in this pass: 8 lines now read «الراتب» / «قسيمة الراتب» / «شهادة مفردات الراتب», and prose that uses «جنيه» idiomatically is left alone, as the batch itself does.
- Closed at 4bce4e5: 9f1e94e swept the leftovers. The catalog now has no «قسيمة المرتب» (15 read «قسيمة الراتب») and no «شهادة مفردات مرتب» (2 read «شهادة مفردات الراتب»), so the screen and the guide use the same approved terms.
- 7da3070 makes the local assistant score «الراتب» and «المرتب» identically (the router maps the spellings onto the phrase lists' own before scoring, and «المرتبط» is left alone). USER_GUIDE §17 item 7 records it.
- 4bce4e5 gives setup.ps1 a silent mode and create_admin a --silent path so the install job never waits at a prompt; an interactive install on the hotel device prompts as before. Installer only, no USER_GUIDE section; noted here for the installer guide.
- 2e9ff93 and d6ebe35 settle the Chinese side (工资, 埃及镑, 工资条 for the payslip and 工资表 for the run, 扣减 for balance deductions, 请假 for a leave request against 休假 for a balance). This is the vocabulary the proposed English and Chinese guides would have to use, and it is now recorded under the proposal below.
- eb572d1 adds the full-year export warning; USER_GUIDE §8 item 14 quotes it.
- d884cd6 gives the three setup failures (no Python, PostgreSQL service down, wrong credentials) one short sentence each in Arabic and English. They belong to the installer, which USER_GUIDE does not cover; noted here so the installer guide, when written, uses the same sentences.
- dda44f6 saves setup.ps1 and install_backup_tasks.ps1 as UTF-8 with a BOM and switches the console to UTF-8 before printing, so the Arabic failure sentences are readable on the machine the installer runs on (tests/test_powershell_encoding.py guards the class). b01567a makes the install job read the Arabic sentence back from a real failing run, and 77e140f fixes the reinstall comparison to use the administrator count the marker step now records. Installer only.

## Leave write parity (9b65289, 4 Dec 2026)

Mo's rule (approved 3 Dec 2026 22:58:13, checked against the WhatsApp rows: his «1» quoting the finance-role line of 3 Dec 21:46:42): whoever can open a leave screen can save on it, so the finance manager writes leave exactly like the HR manager. `app/write_guards.py` now separates `hr_write_guard` (HR only) from `leave_write_guard` (HR and finance); the department workbook gate keeps its HR-only rule because the export, return and compare files carry leave balances, and `/leave/departments` hides those forms from finance. `tests/test_leave_role_parity.py` pins it. Confirmed again at 3ec157a by 888a9a9: `/leave/month-review` and its `register-review`/`register-confirm` posts (and the `reconciliation-*` posts) are `require_staff_write` (HR and finance, `app/dependencies.py` 161) with no role condition in `leave_month_review.html`, so finance saves the month-review registration; `tests/test_return_register_cycle.py` now proves it completes and stays idempotent instead of expecting a refusal. That commit changed tests only, not the guard. Note: the date this rule is cited with is 3 Dec 2026 22:58:13, not 4 Dec 2026 22:58. Six code files, three tests and three docs files carried the wrong date; the docs are corrected in this batch, the code comments are not mine to change.
USER_GUIDE: the three «مدير الموارد البشرية فقط» lines for leave screens now name both roles, and a note records the department-file exception. BRG chapter 5 has the rule with its source.
Not an open item; recorded here because it changes who can save where.

## The installer port batch (3ec157a, 4 Dec 2026)

- b5b3198 parses and range-checks the port, then probes it with a 1.5 s TCP connect on the typed host and, for 127.0.0.1, on `::1` and `localhost`, all before the database name, user and password prompts and before `.env` is written (`scripts/windows/setup.ps1` 33, 133-140). Nothing answering stops the run with a fourth failure sentence pair, Arabic first: «لا توجد خدمة PostgreSQL تعمل على المنفذ {0}. إن كانت خدمتك على منفذ آخر فأدخل رقمه، أو شغّل الخدمة على هذا المنفذ، ثم شغّل المثبّت مرة أخرى.» (68, 69). It sits beside the three pairs from d884cd6 and belongs to the installer guide, which does not exist yet; USER_GUIDE does not cover installer prompts, so no guide change.
- 3ec157a makes the probe's answer decide the failure on the interactive path: nothing listening gives the port sentence, something listening gives the credentials sentence, and the `Get-Service postgresql*` lookup is not consulted (196-205). The silent install and the existing-`.env` path keep the old branch, service lookup included. No sentence, wording or role rule changed.
- 6199f18 adds `-AnswersFile` (test-only, and no answers file ships) so CI runs the real interactive branch three times: an empty port, a wrong password, and the right answers. 9c80aa2 accepts any listener count on the CI port as long as every listener is PostgreSQL. dd79b40 replaces the retired `windows-2019` label with windows-2025 (default) and windows-2022. a9b8c98 moves the UTF-8 stream reconfigure into `main()` so importing the proof script no longer breaks pytest capture. CI and proof only.
- Not run here: the Windows installer, the install job, pytest. Read in code at 3ec157a.

## Proposal only: full English and Chinese user guides (not requested by Mo)

`USER_GUIDE.md` is the only guide in the repository and it is Arabic. The in-app text is already trilingual (`app/i18n.py`, `app/help_texts.py`, `app/usage_guide.py`), but there is no standalone English or Chinese guide file for the hotel to print or hand to a non-Arabic reader. Scope if Mo asks for it: one file per language, section for section the same as `USER_GUIDE.md` (1 to 18 plus 16أ), using the approved AR/EN/ZH wording already in the catalogs for every label and sentence, with no new decisions and no wording invented where a term was decided; the Arabic file stays the source and every later change is applied to all three in the same commit. Estimated as a documentation deliverable, not a code change. Not started: on hold until Mo asks about docs.

## Separation of duties on money screens (accepted risk, 4 Dec 2026)

Status: accepted risk, no code change.

A hotel with one HR manager and one finance person cannot run four-eyes control: the same person who
prepares a payroll run may approve it, and nothing in the system can prove otherwise. Mo never asked
for separation of duties, and the system does not claim it. What the system does enforce is that every
approval is recorded with the account that made it, and that a paid run refuses further changes.

Recorded after the security review raised it (M3, 4 Dec 2026) so the next reader sees it as a known,
accepted limit of a single-hotel deployment rather than a defect to "fix" by adding a second approver.

## Chinese for the dashboard's payroll link: 查看工资 against English "Open Payroll" (for Mo)

Status: closed. Mo approved `查看工资` on 4 Dec 2026 (15:54, reply to the list item 3), so the Chinese wording stays as it is and nothing changes in code.

The dashboard link `فتح الرواتب ←` reads "Open Payroll →" in English and `查看工资 →` in Chinese. The
salary word is settled - language batch 4b (2e9ff93) retired `薪资` in favour of `工资` everywhere - and
`查看` is the established rendering for "Open" on the sibling links (`查看操作` for Open Actions,
`查看预支` for Open Advances). What is not settled is the verb: Chinese says "view payroll" while English
says "open payroll". Changing it would be new wording, so it waits for Mo rather than being changed
silently. Raised on 4 Dec 2026.

Decision: Mo approved `查看工资 →` for the dashboard `فتح الرواتب ←` button, with English staying "Open Payroll →". The pinned pair is in `tests/test_terminology_batch2.py`. Recorded in the decisions notebook.

## Integrated Windows parser candidate: superseded by the CI installer proof (4 Dec 2026)

Status: superseded. Not a product defect.

`verification/windows_integrated_candidate/` (the `cl.exe`-compiled launcher, the pinned 3.14.10 runtime and the
parse-equivalence harness) no longer proves anything, so the candidate is marked superseded by the CI installer
proof. The product pin itself is unchanged and correct: `PRODUCT-SHA256.json` is the value computed against
`3f80a77`, the commit that changed `app/attendance_import.py` for AM/PM on a text time cell. What has no evidence
behind it is the proof, not the pin.

Why: the harness's loader-flag instrumentation path fails with a child DLL-init failure. The launcher's child
(staged `python.exe`) exits `0xC0000142` (`STATUS_DLL_INIT_FAILED`, decimal `3221225506`) while the harness is
waiting on the duplex pipe (`stage=duplex_wait error=121`), the debug loop ends `debug_exit=c0000022`
(`STATUS_ACCESS_DENIED`) with 6 modules loaded and 0 unloaded and `py314` last. Every one of the eight fixture
cases is refused the same way.

It is a harness defect, not a product defect: the same fixture run through the same staged runtime without the
instrumentation exits cleanly with the expected output (`qual_plain ... exit=00000000 out_bytes=1165 decode=ok`).

It reproduces on every run. `windows-integrated-candidate.yml` has 28 runs and `windows-integrated-candidate-ifeo-off.yml`
has 21, all failures, back to the workflow's introduction on 24 November 2026 (669794f, the commit that added the
workflow and `ACQUISITION-LOCK.json` together). The identical signature appears on `a3c9668`, `a03f317`, `ee0ba41`
and `a8c33d6`, all of which predate the current work. The candidate never produced a green result, on any commit,
so no record here should read as if it once worked.

Why we are not chasing it: the installer proof on a temporary Windows machine now covers what the candidate was
meant to cover, and it is green (windows-installer-compile run 47278984062). Re-running the candidate would need
MSVC plus the IFEO/loader-flag instrumentation with admin rights, and the failure is inside that instrumentation,
so another machine would run the same harness. Reopen this only if a parse-equivalence measurement is needed again;
the fix belongs in the harness, not in the product.

## The review-fix batch (f28ab22, 4 Dec 2026)

- Review item 26: `lateness_permission_service` restated the ignore bands as late 2 / early 3 while the decided bands are late 1-3 and early 1-6, so a 3-minute late burned the month's P15. It now imports `IGNORE_LATE_MAX`, `IGNORE_EARLY_MAX` and `PERMISSION_LIMIT` from `app/lateness_rules.py` (46, 47, 56). USER_GUIDE §7 item 15 and BRG chapter 5 item 3 record the rule.
- Review item 27: `waive_day` refused the waiver when any event was covered, so a P15-covered 10-minute late blocked waiving an uncovered 40-minute early leave. It now refuses only when every event above its ignore limit is covered, and a partly covered event leaves the excess waivable. USER_GUIDE §7 item 6 was rewritten; the earlier wording is in مهملات 36.
- Review item 25: the month preview took the opening from the whole ledger and added the month's accrual on top, counting a posted month twice. `shown_balance` in `app/leave_month_preview.py` now returns the ledger itself for a posted month (a `LeaveMonthEarning` exists for it) and ledger plus movement otherwise (`app/leave_month_preview_routes.py` 56, 123-133). USER_GUIDE §13 item 24 and BRG 5.4 item 5 record it.
- 76e4b1c reverses 26fa92e: a successor opening *source* may be confirmed after the opening is posted, because the old selection is epoch-bound and cannot verify after a restore. A second *opening* stays refused in `review_opening_apply` and `apply_confirmed_opening` (`app/leave_opening_apply.py` 111). Agreed on 4 Dec 2026. USER_GUIDE §13 item 20 and BRG 5.4 item 4 corrected; the earlier wording is in مهملات 36.
- b759528 re-stamps the product pin for `app/attendance_import.py` after 3f80a77 moved it. A record of drift, not a re-proof: `tests/test_windows_candidate_product_pins.py` only proves the pins match the committed bytes.
- bb7fca2 marks the integrated Windows parser candidate superseded (harness defect, not product) and 5bc4204 opens one wording item for Mo on the dashboard payroll link in Chinese. Both are recorded in their own sections above.
- Also in f28ab22: the stale tier-policy comment now says finance saves tier policies like HR, which is what `require_staff_write` on the editor and `leave_write_guard` on the save already did (`app/leave_policy_effective.py`). The waive section test expected the unapproved Chinese 工资单 where the decided term for the payroll run is 工资表.
- Not run here: pytest. Read in code at f28ab22.
- Month preview limits (review of ab2cbcd): the route wiring that builds `posted_months` keyed by employee from `LeaveMonthEarning` has no test. For a posted month in the past, the figure shown is the current ledger, which includes every later month's posting. It is not a month-end snapshot and must not be read as one.

## Sync writes: the finance device and the refused-push list (4 Dec 2026)

- A finance secondary device now writes what a finance account writes on the main machine. `may_edit` puts finance in the
  same branch as the admin device and `CREATABLE` gives it departments, leave types and leave records beside its salary
  notice. Source: Mo's parity rule (approved 3 Dec 2026 22:58:13) checked against the main-machine
  guards - employees create/edit/transfer/archive/rehire and departments create/edit are `require_staff_write`, leave
  record create/confirm/cancel are `require_attendance_write`, and both accept finance. Closed without asking Mo again:
  he said at 00:53 that he had already answered and did not want the questions repeated.
- The device-level field blocks are unchanged and are a different rule: salary (notice only), the three insurance fields,
  and position/department/daily hours stay main-device-only for every role, finance included (Mo, 29 Nov 2026, Q4). A
  field a device may not carry at all is not the same question as who may edit a field a device does carry.
- Restore versus older secondary edits needed no code: the push route refuses a device that is ahead, older or on another
  epoch with 409, `record_refused_push` records it names-only (counter, entity, uid, field name, operation; never a
  value), and `/sync/refused` shows that list to the manager with a button that marks it as entered by hand and a link to
  pair a replacement device. Only a stale docstring line ("no screen yet") was corrected.
- Also in this commit: `app/templates/advances.html` printed the cap formula as literal text
  (`((a.salary_basis * a.ordinary_percent_snapshot / 100)|fmt_money)`) because the braces were missing, so the advances
  card showed a formula where the money should be. Fixed. Four tests that expected unformatted money (`6100.00`,
  `10100.00`, `1000.00`, `2000.00`) now expect the one money format with separators.
- Not run here: pytest (no PostgreSQL in this box). Read and checked in code.
- Clearance salary line now carries the month's absence and lateness (Mo option 1, 4 Dec 2026), through payroll's own item lines or functions. Deductions above the pay stay incomplete (`deductions_exceed_salary`), no new wording: the generic message shows. CI to confirm; not acceptance.

## Wording in 0c2cfda that Mo has not approved (4 Dec 2026)

Status: open, Mo's wording call.

0c2cfda adds new user-facing sentences in Arabic, English and Chinese: the damaged-Excel-file message, the readable reason for every attendance and import reason code (`app/attendance_reasons.py`, 436 lines), the database-stopped page, the three payroll-create errors, the five department-file errors and the "back" link on the 400/403/404/409 pages. The earlier guide said a dedicated damaged-file message was new wording that waits for Mo. I searched Mo's WhatsApp for 4 Dec 2026 and found no approval of any of these sentences. They are in the tree and documented in USER_GUIDE section 4; the wording itself is for Mo to read. Also, the commit message says "CI to confirm; not acceptance", and the proven tree is ebed88a, so 0c2cfda is not proven.

## Two provisional decisions of 5 Dec 2026 that wait for Mo (decided overnight on Mo's behalf)

Status: open, Mo confirms in the morning. Not final.

1. Same-day rehire: the rehire route accepts a start date on or after the previous service end date (`app/main.py`, 45f1129, option a), and item 55 (no hire date after today) is unchanged. It was chosen because Mo had delegated ("do it in my place").
2. English salary certificate: the Date line (`Date: DD/MM/YYYY`) and the salary line are the implementer's wording, approved on Mo's behalf. The English sentence about service is Mo's own (1:37:26 AM, "yes").

Read in `app/main.py` and the CHANGELOG entry; not run.

## Payslip: items left from 3593a9a, checked on ac63c74 (5 Dec 2026)

Status: open on the head I checked.

Mo's approved payslip preview (4 Dec 22:36 to 22:41) asked for two bilingual signature and receipt-date lines in one place, and the amount in words in Chinese as well as Arabic. On ac63c74 `app/payslip.py` prints one signature line in the page language (`L("توقيع الموظف بالاستلام...")`), no receipt-date line, and one amount-in-words line in the page language (Arabic "فقط ...", Chinese `words_zh`, English "Only ..."). So the bilingual signature and receipt-date lines are not there. The footer still prints the extraction date and time (`استُخرج في`). I found no variant without it. Raised; Mo asked for his own copy to show the receipt date, not the print date.

## Payslip: the items from 3593a9a are built on 4e3481f (5 Dec 2026)

Status: closed in code, not run. This entry follows the entry above it, which stays as the record of ac63c74.

Read in `app/payslip.py` on 4e3481f (commits f9b48dc, da9acec, 8bb45ef): the PDF and the Excel export print one bilingual signature line «توقيع الموظف بالاستلام / 员工签收签名» and one bilingual receipt-date line «التاريخ / 日期» (Chinese-only and English-only variants exist for those languages); the extraction footer is gone from both; paid and remaining print under the net row in both; the Chinese amount-in-words line is added under the Arabic one. Still not seen: the pytest and CI results, and a rendered page checked by eye.

Mo's 22:41 note (his own copy shows the receipt date, not the print date) is met by the receipt-date line; no print date remains on the payslip.

## Weekly schedule screens and the three-source review, read on 4e3481f (5 Dec 2026)

Status: built, not run (no pytest, no PostgreSQL). Read in code: `app/schedule_routes.py`, `schedule_return.py`, `schedule_workbook.py`, alembic 0122, `threeway_compare.py`, `threeway_review_store.py`, `threeway_review_routes.py`, `threeway_adapter_schedule.py`, `threeway_text.py`, `payroll_workflow.create_payroll_run`. USER_GUIDE section 4ب describes what is built.

Gaps found in code (reported, not changed):
1. **The program report is still required.** `POST /attendance/reconcile` still takes `program_batch_id` and `attendance_workflow` still checks it (main.py 1831; attendance_workflow 424-449), while the payroll gate comment says the program report is gone (Mo, 4 Dec). USER_GUIDE section 4 still describes the program report as the primary source because that is what the code does. This conflicts with "fingerprint is primary"; U12 (removal) is not in the head.
2. **The payroll gate only counts listed, unresolved days.** `create_payroll_run` needs the month approved, a fingerprint batch linked and `open_item_count == 0`. A month where the review was never run lists nothing, so the count is 0 and the gate passes. It does not require a review run, and does not require a returned week.
3. **No way to approve a week.** `status='approved'` is read (an approved week is refused on return) but nothing sets it.
4. **`store_returned_week` commits itself** (`db.commit()` at the end) although `schedule_routes.py` says the callee must not start its own transaction; the route commits again. Harmless today, but a failure after the inner commit cannot be rolled back by the route.
5. **`/schedules` skips the exclusive credential lock** the department-file routes take. Its own comment says to switch to `hr_write_guard` once the three routes are added to `GATE_EXEMPT_EXACT`; `app/restore_lock.py` has no such entry, so the swap was not done. The role rule (system_admin) is checked.
6. **Wording not approved by Mo:** every sentence in `app/threeway_text.py` (header says "NEW WORDING awaiting Mo's approval") and the TEXT in `schedule_routes.py` / `threeway_review_routes.py`. They are in the tree and in the guide. Mo's call.

## Questions 49, 50, 52 and 54 (Mo answered 5 Dec 00:44 to 00:51), checked on 4e3481f

Status: decided, not built on the head. At 01:09:39 Mo was told they were returned for building.
- 49 install id on backups (Mo «1» 00:44:44 after the question at 00:43:02): not in code. No install id in `app/backup_workflow.py`.
- 50 propagate deletes (Mo «1» 00:46:04): built for the main side on 9 Dec 2026 (the order): a delete made on a
  device is applied on main, journaled as a delete, and travels to the other devices, and a record main edited after
  the device's last sync goes to the conflicts list instead. `delete_not_supported_yet` no longer exists.
- 52 SQLite: the question was withdrawn. What stands is `app/config.py` 63-71, which already refuses a non-PostgreSQL `DATABASE_URL`. the 01:09:39 message adds a loud startup refusal and a note that sync needs PostgreSQL; I did not find that note in USER_GUIDE section 15.
- 54 skip the rejected row (Mo «1» 00:50:50): not built. `sync_apply.py` still refuses a session as a whole on a broken chain, and the push route returns 409 or 422 for a refused row.

## Open items re-checked on 4e3481f (5 Dec 2026)

Re-read against the head: the parked rounded amount, the stage-source-manifest refresh, the receipt form temporary line (`forms_receipt.html` line 6 still prints it), the two unused-variable leftovers (`leave_opening_apply.py` 232, `leave_synthetic_register.py` 34), the 0c2cfda wording, and the two provisional decisions are all still open. None was resolved in the ten new commits. Nothing was removed from this file.

## Update on 4238a3b (5 Dec 2026): two of the schedule gaps are closed in code

Read in code on 4238a3b (commits 3529e37, 4238a3b), not run. Items 4 and 5 of the "Weekly schedule screens" entry above are closed: `store_returned_week` now flushes and the route commits once (`schedule_return.py` 387-392), and `_require_hr` in `schedule_routes.py` now calls `hr_write_guard` with the exclusive credential lock, with the three routes added to `GATE_EXEMPT_EXACT` in `restore_lock.py`. Items 1, 2, 3 and 6 of that entry are unchanged: the program report is still required, the gate still passes a month that was never reviewed, no route approves a week, and the wording is not approved.
New in ea581ae: `close_payroll_run` calls `move_left_out_entries_to_next_month`, so an approved financial entry that landed between payroll approval and close moves to the next month with its original month as a label and an audit row. USER_GUIDE section 6أ item 3 says so.

## Update on 3e8ac05 (5 Dec 2026): what changed in the open items

Read in code, not run; CI has not finished on this head.
- Closed in code: the payroll gate no longer refuses on open review items; it warns and asks for an acknowledgement (`create_payroll_run(threeway_acknowledged=...)`, `/payroll` confirm form). The acknowledgement defect (no audit row) was open in the first reading and is closed in code by f4d167c: one `payroll_threeway_acknowledged` row (actor, time, run, month and open item count) is written with the run, and none when nothing was open. The Arabic, English and Chinese wording is drafted for Mo's approval. The gate still passes a month where the review was never run.
- Closed in code: no week status "approved" exists any more (`STATUS_APPROVED` and the `week_already_approved` refusal moved to the archive branch, not deleted). Item 3 of the schedule entry above is gone with it.
- Closed in code: question 52. A bad DATABASE_URL now stops with a readable three-language line and the sync module header says sync needs PostgreSQL (`app/config.py`, `app/sync_auto.py`).
- Still open: the program report is still required on `/attendance/reconcile` (`program_batch_id`, main.py 1831); questions 49, 50 and 54 (no install id on backups, delete markers still refused, a rejected row still refuses the whole session); the unapproved threeway wording; and the experience certificate text, which Mo has not sent. Update on 76d95ca: the three-language paragraph is now in `app/experience_certificate_text.py`; no screen or route prints it, and the text is Mo's decision by delegation (5 Dec 2026 14:16:29, «انت اختار»). Update on bae17a9: a review and print screen exists in code (`/forms/experience-certificate` and `/issue`, `app/experience_certificate_routes.py`); the English-UI print variant is decided (Mo, 5 Dec 2026 15:12:10, «موافق علي اقتراحك»: Arabic plus Chinese in every UI language, never English-only) but `sheets()` in `app/experience_certificate_routes.py` at bae17a9 still returns an English-only sheet for the English UI, so the code does not yet follow the decision; the six new screen strings were approved by Mo (15:31:55 «موافق»). Audit labels «إصدار شهادة خبرة» and «إصدار شهادة راتب» for `experience_certificate_issued` and `salary_certificate_issued` were set by the implementer, not Mo, and are not yet in `app/audit_display.py` at bae17a9. The audit action `experience_certificate_issued` has no Arabic label in `app/audit_display.py`.

## Request-form layout (61de449)

Built: one sheet per request form (leave, permission, overtime, advance) with Arabic labels over Chinese and tick boxes; English in the English UI; clearance and work-start receipt as one sheet in both languages, and their Word files are one page each; logo on a white plate in the band for leave, permission, overtime, clearance and receipt; the advance form carries the transparent logo in its header with no plate on white paper (label cells stay cream). A printed certificate keeps its own direction whatever the UI language; the print button follows the UI language. Excel payslip, employee card and register carry the logo in A1; the register prints on one landscape page. Mo approved the look (5 Dec 2026 18:15:33 reaction, 18:19:19), the language per UI («1» 18:36:15) and the advance header (19:36:50 «1», 19:35:49, 19:37:34, 19:37:16). Read in diffs, not run: printing.

The security monthly export (`/schedules/security-export`) opens to HR, finance and the assistant (`require_schedule_access`, Mo 13:04:51 «2»). The roster upload reads the month of a system-exported file and refuses a date outside it; a file with no export reference passes with a warning that the month was not checked.

## Comprehensive report and print widths (148fef5)

Built: the comprehensive Excel report has the title block on every sheet (label and «شامل» row 1, period row 2, header row 4, logo A1, rows 1:4 repeated). Sheet names «أرصدة الإجازات» and «الأقسام» are Mo's pick («2», 5 Dec 2026 22:18:52; the line before it, «موافق علي اقتراحك» 22:18:20, was asked back and did not decide). The leave ledger prints «خصم إجازة / Leave used / 休假扣减» and «إرجاع إجازة / Leave reversal / 休假冲回»: new wording chosen under Mo's delegation (22:39:02 «1 من غير عرض») and still to be shown to him. The test-only commits 8a755ad and 148fef5 change no behavior (the second pins the Cairo month clock in three November tests). Not run: printing.

## Batch 46 limits and fixes (590a065)

Four limits Mo approved on 6 Dec 2026 (11:33:51 «موافق علي الكل», relayed 11:34:58): basic salary above zero and at most 1,000,000 EGP on create and edit (`app/employee_limits.py`); one manual leave-balance adjustment at most 60 days either way, refused rather than trimmed, openings unlimited (`app/leave_balance_rules.py`, `app/leave_exact_adjustment.py`, new AR/EN/ZH message); a program-vs-fingerprint clock-in or clock-out within 60 seconds is the same event (`app/attendance_reconciliation.py`); a three-guard OFF day is approvable when the other two cover 24 hours with no gap, which the tree already did and tests now pin.

The salary cap number is settled at 1,000,000: the proposal he approved at 11:08:43 named 100,000, the confirmation at 11:34:58 and the code said 1,000,000, and on being asked he chose 1,000,000 at 14:22:51 («2»). The code needs no change.

Fixes in 28e72a8 (decision-preserving, no rule or wording changed): basic salary 0 refused; department-file screens show their own reason; an expired-session form POST goes to the login page with the reason and returns to the same screen (typed values are not kept; API calls keep 401; session rows pruned at sign-in after 7 days); a restore refuses another installation's archive or one a newer program wrote, while archives without the two fields still restore; the payslip receipt label prints in the page language from the two catalog keys that already existed; the advance form header prints the hotel name once. 590a065 fixes five reds from 82342f3 on the test side. Read in the diffs; pytest not run here.

## Batch 47 (40f87e1..a1a78ec, head final)

Rules added from Mo's own rows: a payroll report over a partial month is refused and the page names the months that must be whole (18:30:53 «3»), attendance columns still cut to the chosen days; the payroll report opens on the last complete month (this month = last complete month, last 3 months = the three ending with it) while other reports keep month-to-date; the comparison uses the whole calendar months immediately before (22:17:28 item 1); the all-modules workbook is built for the chosen period with the payroll item as its whole month and a Period column (22:18:22, 22:18:29 item 4); one deductions basis with advances inside the total and every printed row tying to its printed net (22:19:02 items 6-7); whole pounds in every printed table and form, with the last installment absorbing the rounding; «الأساسي بعد التناسب» for the prorated base (22:17:28 item 3). The 17 refusal sentences are approved (18:46:40 «موافق») and the two partial-month sentences too (19:12:19 «تمام»).

Fixes with no new decision: the department export names the employee and what is missing and links the screen that records it, and the three balance files are the HR manager's alone; a one-sheet form that cannot fit is refused on the page, the clearance print button measures the sheet and disables itself past 90%; the payslip prints when nothing is paid yet and never prints a negative net; the payslip rows fit their labels; the receipt prints the Latin name in Chinese; the logo sits beside the hotel name in the Word letterheads; one language picker on login, settings, password recovery and the error page; every library card exports with its resolved dates; 40f87e1 is CI timing weights, a plan-time cap guard, the Linux job raised to 160 minutes and a test for the expired-session answer.

Open: naming the too-long field in Arabic on the advance form needs one new sentence from Mo (07a824a logs the field and shows the approved generic sentence until then). The prorated base prints «الأساسي بعد التناسب» while his answer used «بعد التوزيع»; one name everywhere is what he asked for, and changing the wording is his call. Read in the diffs; pytest not run here.

## Batch 47 top-up (0821719)

Reviewer fixes on a1a78ec, no decided rule or wording changed. User-visible: an unexpected error now answers the app's own 500 page in the interface language with a way back and a reference id in the log, and never shows exception text; the dashboard and the backup page always show days since the last successful backup, red once it passes Mo's 3 days; an idle session ends after 20 minutes while the 8-hour absolute maximum stays; the attendance upload has its own 5 MB limit and the refusal reports it; the Excel payslip prints paid and remaining the PDF's way; every PDF and Excel export is A4, landscape where the width needs it; the logo sits beside the hotel name on the payslip and the register; the Arabic payslip label column is wide enough for «الأساسي بعد التناسب» on one line; EN and ZH reports print the Latin name and the department name in their own language; the create form stores the English and Chinese job titles HR types; one spelling of the hotel name and dd/mm/yyyy with thousands separators and whole hours across the printed reports.

Open: the one-sheet refusal sentence stays the approved generic «تعذر إكمال العملية.» because Mo's own wording for it is not decided; it now goes through the page translator, so it prints in English and Chinese as well as Arabic, and it lives in one place (app/form_layout.one_sheet_refusal) so his wording is a one-line change. The stale-backup line is no longer the generic sentence: the dashboard banner carries Mo's own wording, «آخر نسخة احتياطية ناجحة منذ N أيام.», and the backup page shows its days line in the red style past 3 days with no generic sentence (commit 2a4dc0a, item P; Mo's wording WhatsApp 2026-11-29 18:25, option 3). Read in the diffs; CI was still running and pytest was not run here.

## Batch 48 and 50 top-up (2a4dc0a to 6e07515)

Built: the backup banner carries Mo's own sentence again; the register prints A4 landscape over as many pages as the staff need, in Excel and PDF; every printed page carries the hotel, the sheet title, the period and page x of y; report PDFs measure their columns from their cells; every workbook sheet carries the logo, A4 and title rows and the hotel name as text; the employee card is refused when it would spill; the certificate is measured by the layout it prints; the one-sheet refusal and its button label are translated; the report preview builds in the page language; signing out deletes the language cookie; a leave type with no translation in the page's language prints the missing-translation marker and the type id. Read in the diffs of 2a4dc0a, 86455fa, b163073, 019852c, 9bfdb22, 1aa59b1, f18628b, 88c80d2, ad97933, 7275c54, ed2e2ca, 4e19a97, d25583d and 6e07515; pytest was not run here. CI was green on 6e07515 in all four groups, confirmed 7 December 2026.

Decided 7 December 2026 (Mo, «موافق» 11:30:46, relayed): the payroll register prints whole pounds in the PDF and the Excel file like every other printed document, and every printed total on it is the sum of the printed lines above it. The register's summary panel and its total row print the same figures (commit 8d97347, 7c624b9). The guide now describes the register's money format.

Decided 7 December 2026 (Mo, «موافق» 11:30:46, relayed): the custom report prints a 33mm name column, a 22mm department column and 7pt cell text (CUSTOM_PDF_CELL_FONT = 7.0, leading 7.8), with dash-only columns at 15mm and long headers on two lines (commit 12deab8). The guide names the three sizes.


## Batch 2 on 438ce82 and the batches above it (5790eaa..1159463), 8 December 2026

Built, read in the diffs and not run:

- Everything the program writes lives under `C:\HotelHR` (Mo, 22 Nov 2026 19:27, 8 Dec 2026): the default backup folder is `C:\HotelHR\backups`, created and write-checked on first use, and a folder that cannot be written falls back to the per-user data folder with the shipped sentence on the backup page and in the dashboard alert list. The installer installs to `C:\HotelHR\program` with admin rights and creates `C:\HotelHR\backups`; the setup wizard offers Arabic through Inno Setup's official translation. The database directory is reported, not enforced: `database_data_directory()` asks the server for `SHOW data_directory` and `database_outside_hotel_folder()` raises the second warning, and nothing refuses to start. `docs/WINDOWS_INSTALL.md` says the data directory must be set to `C:\HotelHR\pgdata` at install time and that moving an existing cluster is a dump and restore.
- Decision 11 compares the approval against the figures the run screen recorded, not a snapshot taken at approval: `payroll_review_figures` (migration `0128_review_figures`) holds one row per item, written on every path that saves figures for a screen and rewritten each time. The refusal fires only for an entry that arrived after the reviewer's screen; a run with no record at all compares nothing, is not refused, and the refresh records what it saves (Instinct ruled that path stands). Tests: a run with no record approves and leaves its record behind, and a reviewer who refreshed after a late entry approves without a refusal.
- Absence days: a draft or reopened run re-reads the days from the register's current weights, so a weight raised to 2 reaches the salary instead of staying at 1, and a figure HR typed is pinned by `absence_days_manual` (migration `0127_absence_days_manual`) the way `lateness_manual` pins a typed lateness deduction.
- `set_passphrase` loads the key record strictly, so a damaged record no longer reads as none and generates a new data key over the old archives.
- The silent install writes the same seven `.env` lines as the interactive one and refuses when `SESSION_SECRET` is missing or shorter than 32 characters; the install job in CI runs that branch.
- Migration downgrades: the 27 bare passes (`0001` to `0033`) now raise `NotImplementedError` naming their own revision and pointing at the backup taken before it. Instinct ruled the real downgrades are not written: the way back is a restore, and `WINDOWS_INSTALL.md`, the user guide and the CHANGELOG say so.
- 42 of the 170 Arabic failure messages raised in code had no English or Chinese entry and now have both: `ai_agent.py` 21, `ai_gateway.py` 11, `payroll_allowances.py` 8, `bilingual_reports.py` 1, `forms_receipt.py` 1. Arabic is unchanged.
- Export and deletion (5790eaa): the export copies every key record, canonical and preserved, and the deletion guard protects the newest backup file actually on disk instead of the newest success row, and names the pre-restore copy when that is the file in the way.

Superseded, waiting for a push: Instinct changed the export rule after reviewer3 (local `545c6d3`, not pushed). The export no longer refuses when the current key does not open the archive, because that would block carrying an older backup on a flash drive that its own preserved record opens. It refuses `key_file_missing` only when the folder holds no key record file at all, and when the current key does not open the archive it exports and the page says the backup was made with an older key whose preserved key files are in the folder and may need the old passphrase. The user guide still states the `5790eaa` refusal, which is what `1159463` does; the export line and the two upgrade lines (the machine holding an old version is removed first, and the data and backups in `C:\HotelHR` stay in place, from the installer's `UsePreviousAppDir=no`) wait for that push.

Open: Mo's wording for the remaining new backup refusal sentences is not decided, and nothing from them is written into the guide. The remaining 128 of the 170 Arabic failure messages still have no English or Chinese entry. The empty CHANGELOG heading «2026-11-25 - Local model JSON request contract by Instinct» is removed from the copy kept here; the code copy is the builder's.

Batch three (`29f4517` to `0c65975`), 8 December 2026, supersedes the export line above and settles the run screen:

- Export, on the corrected decision: the export copies every key record the restore path tries and refuses `key_file_missing` only when the folder holds no key record at all. A current key that does not open the archive no longer blocks the export; the page says the archive was made with an older key, its preserved key files travelled with it, and the old passphrase may be needed. `EncryptionRecordError` is caught before `ValueError` with its own code and sentence.
- Installer: `UsePreviousAppDir=no`, and `docs/WINDOWS_INSTALL.md` says a machine holding an older copy has it uninstalled first, the data and backups in `C:\HotelHR` stay, and a per-user to admin move needs the same. Uninstalling leaves the per-user backups where they are.
- Decision 11 record: `payroll_review_figures` now holds the stored figures written in one pass for the whole run plus the entries that existed for the month (`0129_review_seen_entries`), because recomputing inside the save path zeroed HR's typed absence days, ran the lateness limits twice on create, and pushed the close statement count from 137 to 360 at twenty employees. An approval refuses a figure that moved before any linking, and a change caused by an entry approved after the record or by no entry at all; an entry already approved when the record was written does not refuse. A run with no record is not compared, is not refused, and the skip is written in the audit trail as `payroll_approval_without_review_record`.
- The refusal path saves the refreshed figures and links the entries as approval would, and when the carry guard refuses to move a carried deduction it saves nothing instead of turning the refusal into an error page.
- Two migration tests that walked a downgrade below `0063` now assert the refusal instead, and the chain test still covers `0129` to `0125`.

Open: Mo's wording for the new refusal sentences is still not decided. The remaining 128 of the 170 Arabic failure messages still have no English or Chinese entry. `LOW 2` and `LOW 6` of reviewer3's list are untouched because they are Mo's decisions.

## Decisions of 8 December 2026 (Mo's «اعمل الصح») that the code does not carry yet

Recorded from Mo's WhatsApp reply at 9:02:39 to the fifteen questions sent at 8:47-8:48 at 9:03:14. The notebook holds the item-by-item record with the code evidence; this is the work list on head `0c65975`.

**Superseded in part on 9 December 2026.** Three of the bullets below were built after this list was written, and all three changed again on the head of 9 December: the salary certificate's source, the previous-service field, and the two leave flags. Read the bullets as the record of what was missing on `0c65975`; the current rule is in «State after 2ada13d».

- Certificate permission sentence «إصدار الشهادة متاح لمدير الموارد البشرية أو المدير المالي فقط.» is not in `app/i18n.py` or the certificate templates; the route is guarded by `require_staff_write`. The earlier draft of that sentence named a third role under a title the screens no longer use, so it is quoted here in the form the screens and `require_staff_write` share (9 December 2026).
- The salary certificate must print the salary on the employee's file today, falling back to the last closed month. `certificate_source` reads only the last closed month and refuses when there is none.
  **Superseded 9 December 2026 — see «State after 2ada13d»:** the certificate prints the salary in force on the first day of the month it is issued in, from the salary history, then the last closed month, then the basic salary on the file.
- Prior service at any employer as the basis of the ten years needs a new optional field; no such field exists, and the 30-day tier keys off hotel service plus the insurance counter.
  **Superseded 9 December 2026 — see «State after 2ada13d»:** the field exists since `d8e79d8` (`0130_previous_service`) and it does not add to the ten years, which are the hotel's own completed years only.
- The 45-day category for persons with disability and the +7 days for hazardous or remote work need two optional flags, default off; neither exists in `app/`. The 45-day tier is an annual entitlement like 15/21/30, computed the same way and unrelated to the balance or cash payout; the year's balance is the annual entitlement minus what was used (Instinct corrected the question on 8 Dec 2026).
  **Superseded 9 December 2026 — see «State after 2ada13d»:** both flags exist since `d8e79d8` (`0131`) and both entitlements are removed; the year carries 15, 21 or 30 days alone, and the two recorded facts change nothing.
- The Article 125 warning before any cash payout or annual settlement (15 days actually taken, or 6 of them consecutive) does not exist in `app/`. It applies from the decision date, 8 December 2026, to any cash payout or annual settlement after it, including the 2026 settlement in January.
- Leave cash must stay outside the salary: it is inside the gross and the net today (`leave_cash_amount` at `app/payroll_workflow.py:574`), though it prints as its own line.
- The net must round to a whole pound and be stored that way: `money()` quantises to two places and `net_pay` stores piastres.
- Monthly overtime after reopening a closed month must stay as it is; not verified either way in the reopen path.
Two of these land on guide lines that exist today and will have to change in place when the code lands, with the supersession dated in the notebook: USER_GUIDE item 17 of the payroll chapter says every printed amount rounds to the whole pound while the calculation keeps its fractions, which is exactly what the whole-pound stored net replaces; and item 3 of the forms chapter says the salary certificate takes the amount you type and only warns when it differs from the closed payrolls, which the today's-salary-with-closed-month-fallback rule replaces.

- Two data actions, not code: Mohamed Atef Ali's 7.5 days recorded as earned and unpaid in his file without opening the closed settlement, and Faiz Mahgoub's weekly accrual corrected from 51 to 52.

## State after 2ada13d (9 December 2026, the head on origin/ui-overhaul)

Five commits on top of 77967f0: `a379fad`, `b66f212`, `db785c7`, `4d23b8a`, `2ada13d`. This batch changes rules the guide had already stated, so several lines were corrected in place rather than added to.

- The 45-day disability entitlement and the seven extra days for hazardous or remote work are gone: 15, 21 and 30 only, and the year carries the tier alone. The two facts stay recorded on the employee file and change nothing.
- The ten years that open the 30-day tier are the hotel's own completed years only; previous service enters through the insurance years alone.
- The salary certificate prints the salary in force on the first day of the month it is issued in, from the salary history snapshot payroll and the clearance prefill read; an inconsistent history refuses the certificate. Its words are built from the printed figure, and the form compares the printed whole pounds.
- The register prints the rounding gap as a line inside the earnings or the deductions instead of a column, so its deduction total matches the payslip's. A cell that prints zero pounds prints the dash whether it stores zero or 0.40; the net column prints 0. The actual pay date ignores a superseded payment.
- A payslip whose net stopped at zero with money carried forward prints no rounding-gap line.
- A difference in the advance deduction after approval now goes back onto the advance's own balance, reducing the coming installments (a row that falls to nothing is cancelled); anything above the whole balance waits as a draft reward for HR, never an approved one. The other direction stays a draft deduction.
- A reversed installment is never due, and a reopen releases the run's installments back to `scheduled`. Migration `0133_release_reopened` releases the rows an old reopen stranded, matched by the reference the reopen wrote, and refuses its own downgrade while a released row exists.
- A fingerprint more than twelve hours after a shift start belongs to the started shift, with a two-hour margin: the after-start boundary is fourteen hours, the before-start direction keeps twelve.
- Open wording: the draft reward's title «زيادة سداد سلفة مستنية موافقة» is new and not yet confirmed by the owner. It is in the guide because it is what HR sees.
- A cell under half a pound prints a dash in the PDF and a zero in the Excel file; that is a difference between the formats, not a defect.
- D32 from the muse list does not reproduce: `gcd()` exists in PostgreSQL 13 and later, and 16 is the only supported database.
- Not run here: pytest, the app, CI. Nothing in this state is acceptance.

## State after 77967f0 (8 December 2026)

Two commits on top of 38dae5: `a6a2c45` and `77967f0`.

- A payroll payment must be a whole number of pounds. A fractional amount is refused inside `add_payroll_payment` before any arithmetic, and a fractional correction inside `correct_payroll_payment`, with one catalogue sentence «الدفعة لازم تكون جنيه صحيح.» in Arabic, English and Chinese. The run page and the receipt page show it instead of an error page, and nothing is recorded.
- The receipt route can meet a row stored before the rule whose net still carries piastres. It shows the same sentence and records nothing rather than rounding, because rounding would change money actually paid.
- Every path that writes a payroll payment goes through those two functions: there is no delete or void path, and no script, migration or AI path writes payroll payments.
- The carried amount stays exact in storage where a month could not deduct what it owed; the printed carry goes through the whole-pound rule.
- Not run here: pytest, the app, CI. Nothing in this state is acceptance.

## State after 38dae5 (8 December 2026)

Two commits on top of 4502c8b: `ffa3b91` and `38dae50`.

- The row payroll writes into the staff-actions table when an advance difference is carried now reads in the page language: its title and reason are catalogue entries with English and Chinese, the phrase stays an exact catalogue key, and the month it came from prints beside the title from the row's retroactive month. The reason cell is its own element so it translates. Before this the row was English inside an Arabic-first table.
- A zero net now prints `0` in the register instead of a dash. The «فرق التقريب» column keeps its dash (it prints as a line inside its group since 9 December 2026). The Excel copy keeps plain numbers.
- Checked on this head: no line in the guide, the business rules guide or OPEN_ITEMS still says the approval stays refused for a paid item. The correction of 8 December stands.
- Not run here: pytest, the app, CI. Nothing in this state is acceptance.

## State after 4502c8b (8 December 2026)

Five commits on top of 8733cba: `2e7ce85`, `87f7d60`, `63ad34a`, `3ffd84b`, `4502c8b`.

- A paid item keeps the month's whole charge and its net never prints below the amount already paid. The part the payment could not take sits on the «مرحَّل» column and the next month's item collects it once as its own «خصم مرحّل من الشهر السابق» line. The month approves and closes as usual.
- An advance installment is never split: it moves to the next month whole and stays scheduled, never applied.
- The close refusal now has one cause, a carry that cannot be recorded (the next month already holds an applied installment of the same advance), with the sentence «تعذر إغلاق المسير. خصم السلفة محتاج تسوية قبل القفل.» The 91fbd4a wording is superseded.
- A difference between the advance the item holds and the month's installments after approval becomes an approved reward (the employee paid over) or a draft deduction waiting for HR's approval in the next month, carrying the source month as its retroactive month. It is no longer left in the audit alone.
  **Superseded 9 December 2026 — see «State after 2ada13d»:** money the employee paid over goes back onto the advance's own balance instead of becoming an approved reward, the month's installment records what the payroll deducted, and only what is left after the balance reaches zero waits as a draft reward for HR. The other direction stays a draft deduction.
- A sanction carried out of an earlier month is marked applied by the month that collects it, with an audit row naming the employee, the amount and the run.
- The carried-difference entry's title and reason were English strings at 4502c8b, printed as-is in the Arabic entries table. Fixed in `ffa3b91` on the next head: catalogue entries in three languages, with the source month beside the title.
- Not run here: pytest, the app, CI. Nothing in this state is acceptance.

## State after 8733cba (8 December 2026)

Two commits landed on top of 238802d, both marked "CI to confirm; not acceptance": `91fbd4a` and `8733cba`.

- The register's «فرق التقريب» column (a line inside its group since 9 December 2026) and its net column now print a zero as the muted dash every other money column uses. The Excel copy keeps plain numbers because it is read and summed. Written into the guide's register item.
- The close refusal for a changed advance deduction now says the deduction or the entry's effect changed after the run was prepared and needs a settlement, instead of telling HR to reopen the run: the run is approved at that point, and only a closed run can be reopened. Arabic, English and Chinese.
- An approved entry on an item that already carries a payment is now linked and evaluated instead of skipped. The item takes the amount off its unpaid remainder, or the audit row names the employee, the amount and the entry ids and leaves the entry unapplied. The close marks an entry applied only when the item's figures absorbed it and names the ones that were not, so the record never says an amount moved when it did not.
- Corrected in the guide and the business rules guide: the paid-item item said the approval stays refused until the month is reopened. No code path refuses the approval for that case; the audit row is the whole record. The item also called that row «سجل المراجعة»; it is the audit log.
- Not run here: pytest, the app, CI. Nothing in this state is acceptance.

## State after 238802d (8 December 2026)

The four items held back from d8e79d8 are now in code and written into the guide: the monthly overtime gate with the «سبب تجاوز زيادة الحضور» field, the paid-item deduction coming off the unpaid remainder, the register refusing a row it cannot read across (with the «فرق التقريب» column, a line inside its group since 9 December 2026), and the close refusal when the advance deduction changed after the run was prepared. Also documented from this head: leave cash outside the gross and the net, the net stored in whole pounds, the register's «الأساسي المستحق» and «تاريخ الصرف الفعلي» columns, the signature labels on their own column blocks, the employees «غير مكتمل» filter, the archive refusing an open advance installment, and the transfer refusing a closed month.

The three latent defects of the earlier review are fixed in this head: `d40edbe` reads both shapes of the seen-entry column, refuses the approval with the items named when any item has no review record, and the run screen returns a retry page instead of letting the approval continue; `238802d` replaced the source-reading test with a behavioural one.

## State after d8e79d8 (8 December 2026)

Documented in the guide from the code on `d8e79d8`, each verified in the diff and the file:

- Previous service: `0130_previous_service`, the optional whole-years field with the date it was recorded, read by `annual_tier_preview`, a year without its date refused, blank adds nothing. The ten-year tier is hotel years plus previous years; age and insurance stay alternatives.
  **Superseded 9 December 2026 — see «State after 2ada13d»:** the ten years are the hotel's own completed years only; the field stays recorded and verified with its date and adds nothing.
- The 45-day annual entitlement for the disability category and the +7 days for hazardous or remote work: `0131`, both flags off by default, `annual_entitlement_days` turning the tier and the two flags into the year's days, the same daily accrual, the balance still entitlement minus what was used.
  **Superseded 9 December 2026 — see «State after 2ada13d»:** the entitlement is 15, 21 or 30 days alone; the two flags stay recorded on the employee file and change no entitlement, balance or payout.
- The Article 125 warning: `app/article_125.py`, 15 days or 6 consecutive in the leave year being settled, from 8 December 2026, a warning and not a block, written to the audit log when the sheet is printed or issued as Word and when the cash payment is confirmed, never on a screen view alone.
- The recorded «مستحق غير مصروف» line: `0132`, exact days and amount with the reason and the recorder, read only in the month review, and nothing reads it as money.
- The salary certificate printing today's salary from the employee file with the last closed month as the fallback for the basic salary, and refusing only when neither source has one.
- The certificate's shipped permission sentence «إصدار الشهادة متاح لمدير الموارد البشرية أو المدير المالي فقط.», matching `require_staff_write` (system_admin and finance). Mo's approved text named three roles; the shipped sentence names two because the HR manager is the system_admin role.

Held back on the instruction of 8 December 2026 12:09, because a local batch is changing them and `d8e79d8` is not the delivery head:

- Monthly overtime: the new rule adds the field «سبب تجاوز زيادة الحضور» on the run screen, and the approval and the payment refuse without it when the monthly overtime exceeds the recorded attendance increase day by day.
- Leave cash outside the gross and the net: `d8e79d8` still counts it inside the gross, and the next batch moves it to its own line.
- The register's rounding-gap column and the signature labels (columns 1/4/7): changing, so the old and the new are both unwritten.
  **Superseded 9 December 2026 — see «State after 2ada13d»:** the rounding gap is written now, as a line inside the earnings or the deductions, and the signature labels are on their own column blocks.
- Employees: archive taking a last working day, rehire keeping the old hire date, and the «غير مكتمل» filter are not in `d8e79d8`.

## Latent defects recorded on d8e79d8, not fixed (each checked in the code, 8 December 2026)

The builder recorded three items in its own copy of this file; I verified each here and corrected two of their descriptions.

- **A review row in the older shape crashes the approval.** `app/payroll_workflow.py:1490` reads the column with `json.loads(keys or "{}").items()`, while the writer at `:1253` (`_seen_entry_keys`, `:1213`) stores a dict `{"sa": n, "ai": n}`. `ec9bcd3` stored that column as a JSON list and read it with `json.loads(keys or "[]")`; `0c65975` changed both to the dict. A row left from `ec9bcd3` makes `json.loads` return a list and `.items()` raise `AttributeError`, which the approve route does not catch (it catches `ValueError` and `SQLAlchemyError`), so the user gets the 500 page instead of a refusal. The builder attributed it to `0bb1083`; the list shape came in with `ec9bcd3`. Confirm with a row whose `seen_entries` is `'["sa:1"]'` on a draft run, or `SELECT ... WHERE seen_entries LIKE '[%'`.
- **A failed screen record lets the approval pass without comparing anything.** `app/main.py:3526-3531` records inside `try` and rolls back on any error, so the page is drawn without a record. `approve_payroll_run` then takes the no-record branch at `app/payroll_workflow.py:1441` (`if any(item.id not in snapshot ...)`): nothing is compared, nothing is refused, and `payroll_approval_without_review_record` is written. The builder's note says the approval refuses; in the code it passes. The wider gap is that one item without a row skips the comparison for the whole run, so a late entry on another employee passes too. Confirm by forcing `capture_reviewed_figures` to raise and then approving, and by deleting one item's row and adding a late entry for another.
- **A test reads source text.** `tests/test_decision_11_figures_changed.py:174` uses `inspect.getsource` at `:190` on four functions, so a rename breaks it with no behaviour change. Confirm by renaming `_refresh_item_absence_days` and running the test.

All three are still present on `d8e79d8`.

## State after 225b2b6 (9 December 2026)

121 commits on top of 2ada13d. Read in the diffs; nothing was run.

- The 45-day category for persons with disabilities is back as its own category (law 14/2025, article 124, in force from 1 September 2025): `annual_tier_preview` returns 45 when the flag is set, merged rather than 21/30 plus 45, with no year of service needed, and the four calculation paths accept 45. This reverses the 2ada13d bullet above; the older line stays as the record of that head.
- The seven days for hazardous, harmful or remote work stay non-automatic: only that flag raises `needs_manual_confirmation`, and the notice «استحقاق الإجازة لهذا الموظف يحتاج تأكيد يدوي قبل الاستخدام» prints on the leave file and the annual settlement. Decree 49/2026 lists the sectors and hotels are not among them.
- The ten years that open the 30-day tier are the hotel's own completed years, and service at a previous employer reaches the tier through the insurance counter only: every caller passes `previous_service_years`, the value is validated, and it is deliberately unused, and `11a79b6` made `day_tier` and the tier preview agree. This is Mo's decision of 30 November 2026, and the code is built on it. An earlier note in one working copy of this file said "Ten years count previous service"; that was wrong and is corrected here, so nobody later "fixes" the code towards it.
- A payment within half a pound of the stored net counts as settled (`PAYMENT_ROUNDING_TOLERANCE`), and the difference is audited as `payroll_payment_rounding_settled` with its sign.
- The certificate's review section is titled «بيان الراتب»; a foreign employee is certified with «رقم جواز السفر» (5 to 20 letters or digits); the name is accepted up to 200 Arabic letters; the words in the parenthesis no longer name the currency.
- The printed register carries the pay-date column under «تاريخ الصرف» and prints the workbook's two notes in three languages.
- The advances report and the staff-actions report print totals taken from the printed lines, and the staff-actions total says «إجمالي الإجراءات المعروضة (يشمل المسودات)» when drafts are on the sheet; the page prints the same label.
- «007», «7», 7.0 and ٧ are one employee in the fingerprint match, and two employees coded «007» and «7» are refused as a clash.
- A fresh install holds zero business rows, exactly the eight seeded departments and one administrator, checked by `scripts/windows_install_proof.py`. Migrations run in `setup.ps1` at install or upgrade; `start.ps1` runs no check, so the line in `docs/WINDOWS_INSTALL.md` that said the program applies migrations at startup was corrected.
- Not run here: pytest, the app, CI. Nothing in this state is acceptance.

## Sync: what is recorded where, and what is deferred (9 Dec 2026)

- A pull row the device's own database refuses (a local UNIQUE, for example) is isolated in its own savepoint, recorded in
  `sync_conflicts` with status `pending` and reason `unique_collision`, and the page continues with the checkpoint moving past
  it. The full record lives there and that is where the manager decides it.
- `SyncRefusedPush` cannot carry that reason: `ck_sync_refused_pushes_reason` allows only the four restore reasons, and no
  migration widens it before delivery (the decision, 9 Dec 2026). The record in `sync_conflicts` is the record.
- **Blocker for adding the second device: deletion does not travel through sync.** The device pull refuses an `op` of
  `delete` as `unsupported_row`, so a row deleted on one device stays visible on the other and keeps counting in its balances.
  Safe while the hotel runs on the main device alone; it must be built before a second device is paired.

## Push-side row isolation is deliberately narrow (decision, 9 Dec 2026)

Only a UNIQUE collision (SQLSTATE 23505) is isolated into a recorded conflict on the push side; every other database
rejection (foreign key, NOT NULL, check) still refuses the whole device session, and `parent_not_found` / `wrong_value_type`
still answer 422 and stop the session. This is the decision, not a gap: a foreign key or NOT NULL failure means the device
sent a session that is not coherent, not one bad row. Swallowing the row and applying the rest would hide a real defect and
build incomplete data on the other device; stopping makes the device resend and keeps the data sound. The manager sees the
session refused instead of a row quietly buried.


## Two red tests that are not this round's (9 Dec 2026)

- `tests/test_leave_reconciled_exact.py::test_leave_reconciled_exact` is red before this round's work and stays red: it was
  not fixed here (the order, 9 Dec 2026). It is on the list, not silently dropped.
- `tests/test_leave_carry_consumption.py` builds its opening history once per employee and refuses a second opening
  («Existing opening receipt; use a reviewed adjustment.»), so it cannot be run twice against the same database. The cause is
  the fixture reusing `history_context`'s employee, not a defect in the carry code: on a fresh database the file is 19/19.
  The honest fix is a fixture that creates its own employee per run; that touches a shared fixture and is not done yet.

## A pull row the device cannot use (9 Dec 2026, decision (ب))

- `parent_not_found`, `value_not_decodable`, `wrong_value_type`, `unsupported_row` and `field_not_synced` on the pull side
  no longer stop the page: the row is skipped, named in `audit_logs` (`sync_pull_row_skipped`, with its table, uid, field
  and reason) and the counter moves past it. A row that is not even a row still refuses the page, because that is a broken
  answer rather than one bad row.
- **الصفوف المتخطّاة بسبب أب مش موجود محتاجة مسار إعادة دفع يدوي — العدد والقايمة ظاهرين للمدير على شاشة حالة المزامنة.**
  Nothing retries them automatically yet: after the missing parent arrives, the row has already been passed and has to be
  pushed again from the main device by hand.

## The balance sheet never shows a number it cannot stand behind (9 Dec 2026)

- A screen opened while the startup expiry pass is still running now waits for it (up to 10 seconds) and then reads the
  right number. If the pass is still busy after that, the sheet prints **no number at all** and says
  «جارٍ تجهيز الأرصدة، أعد تحميل الصفحة.». The raw ledger is never a fallback: the first sheet after any restart used to
  show 66.29 instead of 17.14 with a "1 grant needs review" warning, which is the opposite of what item 15 promises.
- A real failure of the pass and "a grant is waiting for HR" are now two different states with two different sentences.
  Before this, every failure was also recorded as a review item, so «تعذر تشغيل مراجعة المنح المنتهية» could never appear
  on any screen: the review count always won.
- **Still open:** the sheet-level test (start the app, open the form immediately, assert the number or the message) is not
  written yet. What is proved today is the read path: a busy pass returns no balance and `preparing`, a failed pass returns
  `pass_failed` with no review item, and both new tests fail if the old behaviour is put back.

## Carry-expiry refusals now say which check failed (9 Dec 2026)

- `POST /leave/carry-expiry/{employee_id}/review` answered one blanket 400 for every refusal, so the manager could not
  tell which check failed and the sentence was identical when nothing was wrong. The engine's own refusals (English,
  written for a developer) are mapped to owner-facing Arabic sentences in `app/leave_carry_expiry_messages.py`, and the
  raw engine text goes to the log. An unmapped refusal keeps the blanket sentence, so a new engine check can never leak
  English onto the Arabic page.
- **Still open:** the route-level test (POST /review answering the mapped sentence) needs the full carry-expiry HTTP
  acceptance run (`tests/test_carry_expiry_http_pg.py`, which creates its own database). What is proved today is the
  mapping: 19 refusals, none of them carrying English beyond the «HR» abbreviation the Arabic screens already use.

## One database per CI session (9 Dec 2026)

- `scripts/run_ci_suite.py` gave every session in a shard the same database, so files polluted each other: an open service
  period, an opening receipt or a leftover register row from one file failed a later file with a shape it never creates.
  That is the same cause behind `test_leave_carry_consumption` refusing a second run on a reused database. Every session
  now gets its own freshly migrated database (`<shard>_s<number>`), created and dropped by the same runner.
- Evidence for (3): `tests/test_threeway_adapter_department.py` (the 37 `LeaveRegisterEntry` rows in CI) passes 14/14 both
  on the working database and on a database created for the run, so the failure is the file that ran before it, not this
  file's contract.
- The CI contract tests were updated to the new design, and each one says what it used to pin: two databases and two
  initialisers, now one per session. The Linux plan bound moved to 583 s with a dated comment because three new test files
  joined the inventory.
- **Not proved here:** a full `run_ci_suite.py` run (73 minutes) cannot finish in this session. What is proved is the plan,
  the database lifecycle and the cleanup, through `tests/test_ci_source_contract.py` (42 passed).

## An older salary sent from an offline device (open question, behaviour untouched)

The salary-change screen used to refuse any change whose effective date was on or before the last applied effective
date, same day included. That refusal cited Instinct as its source and no message ID could be found for it, so the
behaviour was reverted (commit message: `source: none - reverted, behaviour inherited from 2e2fec0d^`).

What the revert means today: the older effective date is applied again, last writer wins. A salary change saved on a
laptop that was offline, arriving after a newer change was already applied on the main device, overwrites the newer
one.

The real case (Mo, 27 Nov, item 2) belongs in the conflict list, not in a refusal on the notices screen. It cannot be
expressed as a conflict in the current design: the conflict list compares sync rows by `main_seq` and `sync_uid`, and
it has no channel that compares one field's effective date against a later applied value. Building that channel is
its own change. Until then the behaviour stays as reverted, and the question waits for Mo together with the rest of the
sync review so he sees the whole picture rather than one case.

## The runtime i18n gate cannot reach three pages (deferred, measured 10 Dec 2026)

`scripts/i18n_runtime_gate.py` renders 28 parameterless GET routes in en and zh and reads what the browser gets. Three
pages are not among them, so a leak on them fails nothing:

- `/attendance/threeway-review` and `/schedules` need a real `AdminSession` row: their write guards re-read the account
  and the session with `populate_existing`, so a stand-in account raises "Current authorized session required." and the
  page counts as unmeasured. Adding the pages without that row makes the gate itself fail.
- `/sync/status` is registered only when `settings.sync_enabled` is true, which is off by default.

What was measured instead: the strings the reviewer reported as Arabic in en/zh are in the catalog with real
translations (`جدول الورديات` -> `Shift schedule` / `排班表`, `مراجعة المصادر الثلاثة` -> `Three-source review` / `三来源审核`,
and the rest), and a real logged-in en page renders the sidebar as
`<a class="nav-link active" href="/schedules"><span class="dot"></span>Shift schedule</a>`, with the `/schedules` page in
en holding no Arabic text node and no Arabic in a visible attribute at all.

**The purity standard, corrected 10 Dec 2026 (13:02).** "No Arabic in an attribute" was written wider than it
meant, and the wider reading was wrong, not the code. What a page owes its language is the text that reaches the person:
text nodes, `placeholder`, `label`, `title`, `aria-label` and error messages. It does not cover hidden metadata that
feeds a tool, such as the translation editor's `data-tr-kind` inputs carrying the Arabic source term on `/leave`. Anyone
tightening this rule later should keep that line where it is: a page that hides the Arabic source of a term is not a page
that shows Arabic.

**Closed 10 Dec 2026 in the suite, not in the gate.** `tests/test_i18n_page_purity.py` does what this section asked for
and does it on every run: it builds the app on an in-memory database with a real `AdminSession` row and a signed session
cookie, registers the sync routes with sync enabled, and then measures `/schedules`, `/sync/status`, `/payroll` and
`/attendance/threeway-review` in en and zh. Each page has to show its own heading first (`Shift schedule` / `排班表`,
`Sync status` / `同步状态`, `Payroll Management` / `工资管理`, `Three-source review` / `三来源审核`), then answer 200, and
only then may it be checked for Arabic: a page that did not render is not a clean page. Measured: all four are 200 with
zero Arabic in both languages. The script `scripts/i18n_runtime_gate.py` is unchanged and still crawls the 28
parameterless routes; the new file covers the gap where the suite runs, and a second run of the same pages as a script
would add nothing.

## `f6313333`'s message describes a job-level split that does not exist (10 Dec 2026, record only)

Status: not fixed on purpose. the decision, 10 Dec 12:55: the message stays as it is and the code stays as it is.

The message of `f6313333` says the workflow group drops the sha while every job keeps it. The tree does not implement
that split: `pg-acceptance.yml` and `extra-test-groups.yml` carry no `concurrency` key at all, and `tests.yml` has the
workflow group `${{ github.workflow }}-${{ github.ref }}` with job-level groups on the `test` and `windows` jobs only.
The current behaviour is the correct one.

What is measured: with `github.sha` in the workflow group, from `c362436b` to `eb06584c` no run started for the newest
head, because the branch moved faster than a run takes. The claim that no Python run finished after `b53230c6` was wrong,
and `c312aa64` refutes it: its Linux job finished with a full result (33 failures). That correction is already in the
comment at `tests.yml:20-22`.

Why the message is not corrected and the workflow not changed: changing a workflow so it matches a written sentence is
the same error as before, letting the code follow the docs instead of the docs follow the code. The wrong sentence stays
in the history as the record of the mistake, and this entry is where the record is corrected.

## The monthly attendance register: a 2026 import item, with its letter key settled (10 Dec 2026)

Status: not built. Recorded here so the reader is built to the owner's file and not to a shape invented from the
importer that exists today.

The owner's real attendance file is one monthly sheet, "ATTENDANCE REGISTER — DEC 2026": a header row carrying the day
numbers, an ID column and a name column, and one cell per employee per day holding a single letter or nothing. The
totals sit in trailing columns, and the workbook also carries other month tabs and a dashboard. It is not a punch
export, and the importer in the tree reads two shapes only (a program report of code/date/in/out, or a fingerprint
report), so it refuses this file with `attendance_headers_not_found`.

The letter key, in the owner's own words as on 10 Dec 2026 — «يوم شغل ومتجمعين في الاخر»: a blank cell
is an ordinary working day and the letters are the exceptions only, with the totals gathered in the last columns of the
sheet. The five letters as he listed them: `W` راحة أسبوعية (weekly rest), `A` سنوية (annual leave), `S` مرضي (sick
leave), `U` غياب بدون أجر (unpaid absence), `H` رسمية (official leave). He does not write `P` at all, because a blank
cell is already the attendance. The letters
are leave-register codes, not attendance values, so they belong on the leave path. A blank day must therefore produce a
day worked with no punch time, and the reader must not invent one. Any letter outside those five is refused with a clear
error rather than interpreted, and identity is matched on the code exactly, never by name.

Two consequences for whoever builds it: the reader needs a new day-worked-without-a-punch path in the attendance model
(the owner's answer, not an inference), and the shape check has to accept a monthly grid instead of a punch header.

## After delivery, item RPT-1: the report refuses with a generic sentence, and the specific one dies on the way to the screen

Status: measured, not fixed. Recorded here on 12 Dec 2026, after delivery, so that nothing is added to the delivery head
`05b1a37e`.

`app/report_builder.py:1605-1608` raises a specific refusal when the dates a caller asked for disagree with the period
they chose: «التواريخ المطلوبة تخالف الفترة المختارة. اختر «فترة مخصصة» لاستخدام التواريخ، أو امسح التواريخ لاستخدام
الفترة.» `app/main.py:5287-5288` catches it as a bare `ValueError` and redirects to `/reports?error=dates`, and
`app/templates/reports.html:14` prints the generic «تعذر إنشاء التقرير. راجع التاريخين وحاول مرة أخرى.» So the sentence
the code went to the trouble of writing never reaches the reader, and the reader is told to check the dates without being
told how to fix them.

Measured on 12 Dec 2026: a December request sent with «هذا الشهر» answers 303 to `?error=dates`, and the page carries no
«فترة مخصصة» at all.

What it needs: carry the refusal through the redirect the way `partial_month` already carries the months it names
(`app/main.py:5280-5286`), print that sentence instead of the generic one, and add a test that asserts the rendered page
contains the specific phrase rather than the code. The sentence already has English and Chinese catalog entries (added
with `05b1a37e`), so printing it needs no new translation.

The same shape is worth checking in the other `except ValueError` handlers on the report routes: a refusal that is
swallowed into a shared code loses its reason, which is the failure this entry is about.

## After delivery, item GRID-1: two ways the register screen's tests can pass without measuring anything

Status: measured, not fixed. Recorded here on 12 Dec 2026, so nothing is added to the delivery head `7abdc526`.

**The purity test reads `<bdi>` as data.** `test_the_register_screen_is_pure_in_each_language` strips every `<bdi>`
element before it looks for Arabic, because the file's own names and its sheet title are Arabic in every language. That
is right for data, but a page sentence wrapped in `<bdi>` by a later change would be stripped with it and the test would
pass while the page carried Arabic. What it needs: strip only the elements the page marks as untranslatable for data
(`data-no-translate`), or assert that every `<bdi>` on the page holds a value the view supplied rather than a sentence.

**The file's sign-ins depend on a setting another test can leave behind.** Measured on a migrated database with the
`post_restore_passphrase_required` system setting armed: the login answers 401 with the passphrase sentence whatever the
password is, and both purity tests fail at the login helper's `assert response.status_code == 303`. Nothing in this file
arms it, but the restore tests do, and a run that stops before their teardown leaves it armed for every later run on that
database. The same class of fragility as the 429 the reviewer saw from the per-address delay: a test that depends on what
another test left in the database is not evidence. What it needs: the `seeded` fixture records that setting, clears it
for its own duration and puts it back afterwards, with the reason written beside it.

## Note: a stopped server never runs an atexit handler

Measured 15 Dec 2026 while counting the documents printed without the bundled Arabic font: uvicorn stops on SIGTERM,
closes cleanly and re-raises the signal, so the process ends by signal (exit 143) and no `atexit` handler runs. A
plain Python process that builds the same documents does run one, which is why the first measurement looked right and
was not.

So any work that has to happen when the program stops - a count, a flush, a summary line - belongs in the
application's lifespan shutdown (`app/main.py`, the `finally` around the `yield`), and a test for it has to start the
application under uvicorn and stop it with a signal, not call the shutdown function on its own. `atexit` is still the
right place for a process that is not a server, so `app/reports.py` keeps both and forgets its count after writing it.
`tests/test_font_fallback_shutdown.py` is the shape to copy.


## Lesson: a reloaded module leaves every `from ... import` holding the old object

Measured 15 Dec 2026, twice in one night. `tests/test_routes_security.py` reloads `app.config` to test a production
configuration, and `importlib.reload` fills the existing module object with a new `settings` instance. Any module that did
`from app.config import settings` keeps the object it imported at its own import time, so after the reload there are two
settings objects and the guard reads the one nobody patched. Four guard tests in `tests/test_ci_source_contract.py`
asserted against a guard they had not configured: they passed alone and failed when that file ran first in the same
process.

The rule: a test that changes a setting patches the settings object of the module it is exercising
(`module.settings`), not `app.config.settings`, because only the first is guaranteed to be the one the code reads. The
same trap waits for any other setting a reload replaces - the 401 handler's environment, the app environment, the
synthetic-register flags. A test that reads a module attribute through a second import is the symptom to look for.


## The Windows plan on the measured map: the numbers the shards run

Read from the shard logs of run 49634742762 on `d14f07f9`, jobs 152865407624 / 152865407716 / 152865408302. The same
three lines were printed by the run before it (49619410446 on `b34178ad`). The runner's own words:

```
CI shard 1/3: 54 of 162 sessions, planned 3265s (all shards: [3265, 3264, 3264])
CI shard 2/3: 54 of 162 sessions, planned 3264s (all shards: [3265, 3264, 3264])
CI shard 3/3: 54 of 162 sessions, planned 3264s (all shards: [3265, 3264, 3264])
```

So: twelve chunks, **162 sessions, 54 a shard, planned 3,265 / 3,264 / 3,264 s**, against the 1,200 s
`WINDOWS_SESSION_TARGET` and the untouched 1,500 s cap. The longest session is not printed as a plan figure; the slowest
session the log names took 691.2 s (shard 3).

A count of 161 sessions came from planning the leave group alone (903 files) and leaving the cycle file out; the runner
counts that file inside the plan, which is why its own line says 162. Quote the runner's line, not a hand computation.

The map those lines were planned from has since been replaced with the measurements of run `d14f07f9` itself
(`scripts/ci_windows_seconds.json`, 942 entries over the whole tracked set, slowest appearance per file). A different map
plans a different split, so the next run's plan is read from its own shard logs; no figure here is recomputed by hand.


## The sweep for rows that leave an import without a word

Found by the security roster defect (15 Dec 2026): a reader that drops a row or a date and records nothing. Every reader
that turns an uploaded workbook into records was walked branch by branch.

**app/security_roster_import.py** - fixed. One sheet per guard: a date a guard is missing is an issue naming the date, the
guard and the row the gap sits before; a date outside the month the file covers is refused with the month and the date; the
single grid names a day with no row at all. Nothing is refused outright and the review gate still decides.

**app/attendance_import.py** - fixed. `missing_employee_data_row` and `invalid_employee_identity` were recorded only in the
raw-evidence copy, so the ordinary reader dropped an employee whose block had no data row under it. Both are reported in
either path now. Its other `continue` branches are header scanning, encoding attempts, format attempts, blank rows and
empty cells: nothing leaves the file there.

**app/attendance_month_grid_import.py** - nothing to fix. Every day that blocks import carries a reason, the screen groups
them per row, and its `continue` branches are sheet-name matching, not row drops.

**app/legacy_department_evidence.py** (the legacy leave import) - nothing to fix. Four `continue` branches: two blank rows,
one sheet whose name states no month, and one that records `missing_month_employee_code` before it skips. Unresolved
employees and days are returned to the review screen, and the original bytes are preserved before any review is shown.

The rule this leaves: a reader may drop a row only after it has recorded why, and a reason that names nothing (no date, no
row, no guard) is not a reason - it blocks the whole workbook instead of a day.


## Known limits of the security month reader

These are limits, not defects waiting to be fixed: each is a decision with a reason, written down so the next reader does
not rediscover it as a surprise (16 Dec 2026).

1. **A one-sheet-per-guard file that spans beyond its month is refused whole.** The reader is given no month of its own, so
   it takes the month most of the dated rows fall in. A file covering, say, 28 December to 5 January has no single month,
   and the January rows are reported as outside the December file it is read as. Splitting such a file is the answer, not
   widening the reader.
2. **For a tampered export, the month named is the file's own month, not the export reference's.** A system-exported file
   whose majority of rows was moved to another month is reported against the month its rows agree on. The export reference
   is still read, but the row evidence is what the message names.
3. **In the older single-grid layout, deleting the last row of the month leaves no trace.** The grid is dated row by row,
   so a gap in the middle is named with the row that follows it; a missing final day has no row after it to point at, and
   the month simply ends earlier. The one-sheet-per-guard layout has no such blind spot: it names every date a guard is
   missing.


## The integrated synthetic Windows parser candidate is red, and why

Both variants of the workflow (`windows-integrated-candidate.yml` and its `-ifeo-off` control) have failed on every push
since 4 December: f2ccf0e9, 24e50d5c, 75c9b67c, 1e634225, 401e3a22, 3e8ac057, 45f11299, 7fde0db3, and the two heads of
15-16 December. It is not "the usual": it is a red that has not been read, and it must not travel to a hotel device as
though it had passed.

**What it is meant to prove.** A contained, debugger-observed parse of a synthetic workbook by the real parser: a pinned
Python 3.14 runtime and pinned packages acquired under a lock, a native launcher that creates the child suspended with a
restricted token in a job object, verifies the child's image path, and exchanges one bounded request and response over
duplex pipes, plus parse-equivalence against the trusted host's parser and budget checks. The `-ifeo-off` control runs the
same workload without the temporary loader-snaps registry scope, to show the diagnostics do not depend on that flag.

**What the log actually says (runs 49669773508 and 49669773497, 15 Dec 2026).** The registry setup and restore are sound:
`loader_flag_prior existed=False ... owned_key=True`, `loader_flag image_name_scope=1 readback=1 temporary=1`,
`loader_flag_restore attempted=True complete=True`. The action is what fails, and it fails identically with the loader flag
off, so the flag is not the cause: every label comes back `qual_equiv ... result=refused_nonzero`, with
`qual_refusal ... stage=duplex_wait error=121 child=3221225506`, and `qual_summary ... all_green=0`. Error 121 is
ERROR_SEM_TIMEOUT on the duplex pipe; 0xC0000142 is STATUS_DLL_INIT_FAILED. The launched runtime dies while initialising
its DLLs, and the launcher then times out waiting for a response.

The launcher starts the child with a deliberately minimal environment - LOCALAPPDATA and SYSTEMROOT only - under a job
object and a restricted token. That containment is the part that no longer starts a Python 3.14 child on the current
runner image.

**Where the proof stands.** Not established in CI. The containment has not completed a successful run since 4 December, so
nothing in this repository currently demonstrates it works. Before a hotel device, that has to be either fixed on a Windows
host and proven by a green run, or replaced by a check that runs where the product runs, and the workflow's own comment
("security/network acceptance remains separate and NOT_ESTABLISHED") kept true in fact rather than in wording.

The two workflows are now manual dispatch only (16 Dec 2026): they were red on every push from 4 December for a harness
that does not run on the current Windows runner, and a workflow that is always red teaches a team to read past red. Run
them by hand when someone works on them.


## Migration limits

0070_exact_leave_amount builds a CHECK that calls `gcd()`, which PostgreSQL has from version 14. The product targets
PostgreSQL 16 and the local and CI databases migrate to head through it, so it is not a blocker there; on PostgreSQL 13 or
older that CHECK cannot be created and the upgrade stops. Recorded as a known limit rather than left to be discovered.

There is one migration head, `0156_leave_retroactive_month`. tests/test_migration_logging.py proves it end to end: an empty
database is upgraded to head and `alembic_version` carries exactly that one revision, so a fresh install has no ambiguity
to resolve.
## A retroactive leave that ran across a month boundary

A leave entry about a month past its cutoff moves into the open month and keeps the same days of the month, with its
length unchanged (16 Dec 2026). When the leave ran across a month boundary — 28 November to 3 December, say — the moved
block sits wholly inside the open month, so the days it charges are not the days it was about. The record is kept as one
block of the same length and marked for review on the leave screen, with the original range and the new one written into
the audit row (`leave_retroactive_cross_month_review`). Keeping the shape across the boundary was considered and set aside
by the owner: one block with its length preserved, said out loud, is the behaviour to hold until a real leave of that
shape needs something better.
