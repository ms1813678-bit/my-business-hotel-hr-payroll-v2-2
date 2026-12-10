# Open items (tracked)

## Next batch, item 1: ORDER-2 — the daily and the monthly overtime paths pay a different piastre

Status: not started. Recorded here on purpose so the standing batch is not delayed (11:14 PM).

The daily award path divides twice and then multiplies: `app/overtime_day_award.py:79-81` takes the basic over 30, then
over the rate divisor, then times the hours, and the month's total is rounded once at `:210`. The monthly path is
`app/payroll_workflow.py:553`. The review on `aa5e4eb8` measured 36012 cases: the daily path is wrong in 2951, the
monthly in 1923, and the two disagree with each other in 3570. Example: basic 3004, divisor 8, 1.5 hours is exactly
18.775, which the daily path prints as 18.77 and the monthly as 18.78.

What it needs: exact rational arithmetic (`Fraction`, the way `app/leave_cash_math.py` does it), one half-up rounding at
the end on both paths, and one test that walks a range and proves both paths equal half-up of the exact value. The rule
itself is not new: M-O3, multiply first, divide once, round once half-up.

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
Nothing in the tree records why installments are exempt, so this waits on the coordinator's decision.

## Next batch, item 3: the 98 raw codes on the audit log and the sync conflict screen

Status: not started. Recorded here on purpose, after the standing batch (11:41 PM). Mo answered "look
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
3. Send the table to the coordinator for review BEFORE implementing anything.
4. Name any code that reaches the user somewhere other than the audit log and the sync conflict screen.


## Next batch, item 4: prove the clearance sheet and the payroll row agree to the piastre

Status: not started, after the standing batch (11:45 PM).

`clearance_net_dues.salary_due_line` computes the last month's salary due with `Fraction` and rounds half-up once. Payroll
is supposed to use the same rule since ORDER-1. What is missing is the proof that the two agree for the same month, to
the piastre, on the same inputs: not that they are close, that they are equal. Build the case on a migrated database
through both real entry points, not by recomputing either side by hand.

## Next batch, item 7: six audit codes raw on the audit screen, and a gate nobody runs (do it with item 3)

Status: not started (11:56 PM). Same family as the 98 raw codes; measured by running on `edfa0e6`
with real PG and HTTP.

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

The test: a complete employee (service period, salary, leave decision with a fresh digest), a POST per language (ar, en,
zh), asserting the sheet renders once, carries one letterhead, prints in the posted language only, and that the audit
row exists exactly once for a printed sheet and not at all for a refused one.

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
the coordinator's direction on 9 Dec 2026 and has now been removed back to the older behaviour (the caller names the grant), because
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
(the coordinator, 10 Dec 2026 12:31 AM: option (c) refused for now). Nothing in the code changes until he answers.

## Next batch, item 9: display only, no figure and no value changes (do it with items 3 and 7)

Status: done, measured on `0d52d2f2` (10 Dec 2026). What was already in the tree: 1 in `068a147f` (the separator follows
the page language in all four joins of `payroll_run.html`) and 2 in the same batch and after it (`|fmt_money` on the
simulation columns, `forms_clearance.html:17`, `leave_annual_settlement.html:6`, `leave_termination_decision.html:43,49`,
`employees.html:74`). What this batch did: 4 (the term is «جدول الورديات» in the threeway paragraph as it already was in
`base.html`, and `tests/test_i18n_page_purity.py::test_the_shift_schedule_term_is_written_one_way` fails on the old
spelling) and 5 (the `app/digits.py` docstring now names the two exempt forms). Item 3 measured: the four pages the
purity test covers carry no Arabic in en or zh, and the base chrome rides on all four.

Settled 10 Dec 2026 (the coordinator, 13:02), not changed: `/leave` in en and zh carries the Arabic leave-type names («سنوية»,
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
   them; this is a wording fix the coordinator has authorized.
5. Description only: `digits.py`'s docstring says "every language, screen and report" while the code exempts
   `/forms/salary-certificate` and `/forms/clearance` (`DIGITS_UNCHANGED_PATHS`, `main.py:738`) by Mo's 1 Dec decision.
   The behaviour is right; the docstring gets corrected.

## Measured, not implemented: the empty cell (item 10) refuses five projection tests

the coordinator asked on 10 Dec 2026 to treat an empty cell on a service day like a missing row, so the same file in two shapes gives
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
service with another employer, not only the years at the hotel, after the coordinator decided the earlier reading (hotel years only)
contradicts article 124 of law 14/2025, which says "with one employer or more". The code is still on the old reading.

- `app/leave_tier_preview.py:59-67` computes `service_year - 1 >= 10`, i.e. the hotel's years; previous service is
  ignored (docstring `:37-43`), and `docs/OPEN_ITEMS.md:460` attributes that to "Mo's decision of 30 Nov".
- The fix: the basis is the hotel's years **plus the recorded previous service** (the field that was added). First check
  that the field actually reaches the tier calculation, and say so if it does not.
- `docs/OPEN_ITEMS.md:460` gets its source: the 9 Dec 04:59 message plus article 124.
- Any employee whose balance moves because of the correction must appear in a report, so Mo sees who was affected before
  anything is carried forward.

## Next batch, item 13: absence and lateness are deducted at one month-wide day rate (with ORDER-1)

Status: not started (12:16 AM). Mo answered "2" on 9 Dec 2:50 PM to the day-rate question and was
told it would be implemented. The code still uses one rate for the whole month: `app/payroll_workflow.py:830` takes
`salary_basis` from the employee snapshot, `absence_deduction` (`app/payroll_math.py:34`) divides by the month's days at
that one rate, and nothing in `payroll_workflow.py` reads the salary change history.

The effect: if the salary drops on the 16th, an absence before the 16th is deducted at the new, lower rate.

The fix: deduct at the rate in force on the day the absence happened, so the month is split at the salary change points,
each span at its own rate, rounded half-up once at the end. The proof test is a salary change in the middle of the month.
This lands together with ORDER-1 (the absence deduction), in one commit, not twice.

Order after the push: 8, 12, 13, 5, then 3 and 7 together, then 6, then 1 and 2, then 4; items 9 and 10 ride with 3 and 7.

## Next batch, item 8: the installer and the desktop icon lose the Arabic error message on Windows (first after the push)

Status: not started (11:56 PM). First because the hotel's laptop is the machine that receives the
system, and every Arabic error message is lost there.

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

Status: not started (11:53-11:55 PM). Windows is the machine the hotel actually runs.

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

Status: not started (11:54 PM). Fix once, not one item per turn: multiply, divide once, round half-up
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

Setup pre-creates only structure rows: 8 departments (Reception, Security, Housekeeping, Maintenance, Administration, HR, Finance, Purchasing) and the approved shift patterns for Administration, Reception, Security, Housekeeping and Maintenance. It creates no employees, no balances and no sample records. The administrator account is created from the password typed at setup. `tests/test_fresh_install_has_no_business_rows_pg.py` guards only the schema step (scripts.initialize_database), which leaves three system tables non-empty. The departments and shift patterns are added afterwards by scripts.seed_departments and scripts.seed_shifts, run from scripts/windows/setup.ps1 (lines 105 to 108).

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
- 50 propagate deletes (Mo «1» 00:46:04): built for the main side on 9 Dec 2026 (the coordinator's order): a delete made on a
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

Decided 7 December 2026 (Mo, «موافق» 11:30:46, relayed through the coordinator): the payroll register prints whole pounds in the PDF and the Excel file like every other printed document, and every printed total on it is the sum of the printed lines above it. The register's summary panel and its total row print the same figures (commit 8d97347, 7c624b9). The guide now describes the register's money format.

Decided 7 December 2026 (Mo, «موافق» 11:30:46, relayed through the coordinator): the custom report prints a 33mm name column, a 22mm department column and 7pt cell text (CUSTOM_PDF_CELL_FONT = 7.0, leading 7.8), with dash-only columns at 15mm and long headers on two lines (commit 12deab8). The guide names the three sizes.


## Batch 2 on 438ce82 and the batches above it (5790eaa..1159463), 8 December 2026

Built, read in the diffs and not run:

- Everything the program writes lives under `C:\HotelHR` (Mo, 22 Nov 2026 19:27, through the coordinator 8 Dec 2026): the default backup folder is `C:\HotelHR\backups`, created and write-checked on first use, and a folder that cannot be written falls back to the per-user data folder with the shipped sentence on the backup page and in the dashboard alert list. The installer installs to `C:\HotelHR\program` with admin rights and creates `C:\HotelHR\backups`; the setup wizard offers Arabic through Inno Setup's official translation. The database directory is reported, not enforced: `database_data_directory()` asks the server for `SHOW data_directory` and `database_outside_hotel_folder()` raises the second warning, and nothing refuses to start. `docs/WINDOWS_INSTALL.md` says the data directory must be set to `C:\HotelHR\pgdata` at install time and that moving an existing cluster is a dump and restore.
- Decision 11 compares the approval against the figures the run screen recorded, not a snapshot taken at approval: `payroll_review_figures` (migration `0128_review_figures`) holds one row per item, written on every path that saves figures for a screen and rewritten each time. The refusal fires only for an entry that arrived after the reviewer's screen; a run with no record at all compares nothing, is not refused, and the refresh records what it saves (the coordinator ruled that path stands). Tests: a run with no record approves and leaves its record behind, and a reviewer who refreshed after a late entry approves without a refusal.
- Absence days: a draft or reopened run re-reads the days from the register's current weights, so a weight raised to 2 reaches the salary instead of staying at 1, and a figure HR typed is pinned by `absence_days_manual` (migration `0127_absence_days_manual`) the way `lateness_manual` pins a typed lateness deduction.
- `set_passphrase` loads the key record strictly, so a damaged record no longer reads as none and generates a new data key over the old archives.
- The silent install writes the same seven `.env` lines as the interactive one and refuses when `SESSION_SECRET` is missing or shorter than 32 characters; the install job in CI runs that branch.
- Migration downgrades: the 27 bare passes (`0001` to `0033`) now raise `NotImplementedError` naming their own revision and pointing at the backup taken before it. The real downgrades are deliberately not written: the way back is a restore, and `WINDOWS_INSTALL.md`, the user guide and the CHANGELOG say so.
- 42 of the 170 Arabic failure messages raised in code had no English or Chinese entry and now have both: `ai_agent.py` 21, `ai_gateway.py` 11, `payroll_allowances.py` 8, `bilingual_reports.py` 1, `forms_receipt.py` 1. Arabic is unchanged.
- Export and deletion (5790eaa): the export copies every key record, canonical and preserved, and the deletion guard protects the newest backup file actually on disk instead of the newest success row, and names the pre-restore copy when that is the file in the way.

Superseded, waiting for a push: the coordinator changed the export rule after reviewer3 (local `545c6d3`, not pushed). The export no longer refuses when the current key does not open the archive, because that would block carrying an older backup on a flash drive that its own preserved record opens. It refuses `key_file_missing` only when the folder holds no key record file at all, and when the current key does not open the archive it exports and the page says the backup was made with an older key whose preserved key files are in the folder and may need the old passphrase. The user guide still states the `5790eaa` refusal, which is what `1159463` does; the export line and the two upgrade lines (the machine holding an old version is removed first, and the data and backups in `C:\HotelHR` stay in place, from the installer's `UsePreviousAppDir=no`) wait for that push.

Open: Mo's wording for the remaining new backup refusal sentences is not decided, and nothing from them is written into the guide. The remaining 128 of the 170 Arabic failure messages still have no English or Chinese entry. The empty CHANGELOG heading «2026-11-25 - Local model JSON request contract by Instinct» is removed from the copy kept here; the code copy is the builder's.

Batch three (`29f4517` to `0c65975`), 8 December 2026, supersedes the export line above and settles the run screen:

- Export, on the coordinator's corrected decision: the export copies every key record the restore path tries and refuses `key_file_missing` only when the folder holds no key record at all. A current key that does not open the archive no longer blocks the export; the page says the archive was made with an older key, its preserved key files travelled with it, and the old passphrase may be needed. `EncryptionRecordError` is caught before `ValueError` with its own code and sentence.
- Installer: `UsePreviousAppDir=no`, and `docs/WINDOWS_INSTALL.md` says a machine holding an older copy has it uninstalled first, the data and backups in `C:\HotelHR` stay, and a per-user to admin move needs the same. Uninstalling leaves the per-user backups where they are.
- Decision 11 record: `payroll_review_figures` now holds the stored figures written in one pass for the whole run plus the entries that existed for the month (`0129_review_seen_entries`), because recomputing inside the save path zeroed HR's typed absence days, ran the lateness limits twice on create, and pushed the close statement count from 137 to 360 at twenty employees. An approval refuses a figure that moved before any linking, and a change caused by an entry approved after the record or by no entry at all; an entry already approved when the record was written does not refuse. A run with no record is not compared, is not refused, and the skip is written in the audit trail as `payroll_approval_without_review_record`.
- The refusal path saves the refreshed figures and links the entries as approval would, and when the carry guard refuses to move a carried deduction it saves nothing instead of turning the refusal into an error page.
- Two migration tests that walked a downgrade below `0063` now assert the refusal instead, and the chain test still covers `0129` to `0125`.

Open: Mo's wording for the new refusal sentences is still not decided. The remaining 128 of the 170 Arabic failure messages still have no English or Chinese entry. `LOW 2` and `LOW 6` of reviewer3's list are untouched because they are Mo's decisions.

## Decisions of 8 December 2026 (Mo's «اعمل الصح») that the code does not carry yet

Recorded from Mo's WhatsApp reply at 9:02:39 to the fifteen questions sent at 8:47-8:48, relayed by the coordinator at 9:03:14. The notebook holds the item-by-item record with the code evidence; this is the work list on head `0c65975`.

**Superseded in part on 9 December 2026.** Three of the bullets below were built after this list was written, and all three changed again on the head of 9 December: the salary certificate's source, the previous-service field, and the two leave flags. Read the bullets as the record of what was missing on `0c65975`; the current rule is in «State after 2ada13d».

- Certificate permission sentence «إصدار الشهادة متاح لمدير الموارد البشرية أو المدير المالي فقط.» is not in `app/i18n.py` or the certificate templates; the route is guarded by `require_staff_write`. The earlier draft of that sentence named a third role under a title the screens no longer use, so it is quoted here in the form the screens and `require_staff_write` share (9 December 2026).
- The salary certificate must print the salary on the employee's file today, falling back to the last closed month. `certificate_source` reads only the last closed month and refuses when there is none.
  **Superseded 9 December 2026 — see «State after 2ada13d»:** the certificate prints the salary in force on the first day of the month it is issued in, from the salary history, then the last closed month, then the basic salary on the file.
- Prior service at any employer as the basis of the ten years needs a new optional field; no such field exists, and the 30-day tier keys off hotel service plus the insurance counter.
  **Superseded 9 December 2026 — see «State after 2ada13d»:** the field exists since `d8e79d8` (`0130_previous_service`) and it does not add to the ten years, which are the hotel's own completed years only.
- The 45-day category for persons with disability and the +7 days for hazardous or remote work need two optional flags, default off; neither exists in `app/`. The 45-day tier is an annual entitlement like 15/21/30, computed the same way and unrelated to the balance or cash payout; the year's balance is the annual entitlement minus what was used (the coordinator corrected the question on 8 Dec 2026).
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

Held back on the coordinator's instruction of 8 December 2026 12:09, because a local batch is changing them and `d8e79d8` is not the delivery head:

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

## State after a357b30 (9 December 2026)

167 commits on top of 225b2b6, and the docs branch merged into the delivery branch. Read in the diffs; nothing was run.

- The program refuses to start on a database that is not at the code's migration head (`app/schema_version.py`): one sentence in Arabic and English saying the database needs an upgrade and to run `setup.ps1` or `initialize_database`, with its own sentences for a database that is not set up and one that cannot be reached. The check runs everywhere except an exact `APP_ENV=test`. This is the item left open on request, and both guides now carry it.
- A salary notice whose effective date is older than the last applied salary change is refused with «فيه تغيير راتب أحدث بالفعل. لو محتاج تعدّل تاريخ قديم، ده تصحيح مراجَع من شاشة الرواتب.» and a second line «آخر تاريخ سريان: <date>» (`app/salary_notices.py`, `problem_detail`).
- A device that loses a conflicting edit now receives main's value on the next pull, so it converges on what main holds, and the conflict row stays pending on the decision screen (`_answer_with_main_value` in `app/sync_executor.py`).
- An opening basis dated before the window is accepted and clipped to the window start instead of being refused, and the refusal for a missing register day names the opening date it needs.
- The three-source review asks HR for a decision on every listed day, including one settled by manual presence.
- The installer never writes an empty sync role and prints the `.env` it wrote; migration revision ids no longer appear on any screen a person reads.
- Automatic absence was added and then withdrawn in the same batch (`600f604` then `41436d1`): the guide says nothing about automatic absence, and it should stay that way until the code lands for good.
- Not run here: pytest, the app, CI. Nothing in this state is acceptance.

## State after 5ec4b80 (9 December 2026)

15 commits on top of a357b30, all sync, leave and installer. Read in the diffs; nothing was run.

- A pull row the device's own database refuses is isolated in its own savepoint, recorded in `sync_conflicts` as pending with reason `unique_collision`, and the page continues past it. Pull-side rows that cannot be used (`parent_not_found`, `value_not_decodable`, `wrong_value_type`, `unsupported_row`, `field_not_synced`) are skipped, named in `audit_logs` as `sync_pull_row_skipped`, and counted on the sync status screen; skipped rows need a manual re-push and nothing retries them yet.
- A device that has never pulled gets the current state first.
- A manager screen for sync conflicts exists, and a unique collision is rejected into it rather than applied.
- **Deletion does not travel through sync, so a record removed on one device stays on the other.** Rewritten on 9 Dec
  2026 to state what a manager sees rather than the mechanism. What sync covers: five record types only, departments,
  employees, leave types, leave records and salary change notices (`app/sync_uid.py`). What a manager can reach today: no
  screen deletes any of those five. An employee is archived, not deleted, and archiving travels to the other device as a
  status change; a leave record is cancelled, not deleted; the only delete buttons in the app are for report presets and
  backup archives, and neither is synced. So nothing on a screen can hit this today. What would happen if a synced row
  were removed on the main device anyway (a future delete screen, or a hand edit in the database): the secondary device
  keeps it. The employee, department, leave type or leave record stays in that device's lists, its days and amounts still
  count in that device's balances, payslips and reports, and nothing on the screen says it was removed. If the manager
  then edits that record on the secondary device, the push is refused as `record_not_found` because main no longer holds
  the record, and nothing is applied on main; the device keeps its own copy with the edit. Not verified: the exact
  sentence the device shows for that refusal (the "refused" badge on the sync status screen is the after-restore case).
  This stays a blocker before a second device is used for real work. Superseded 9 December 2026: deletion now travels from main to the other devices, see «State after 07df69c».
- A new deduction larger than the days the employee has needs HR's explicit approval (`OverdraftApprovalRequired` in `app/leave_workflow.py`), naming both numbers; reversing or adjusting already recorded days never asks.
- The installer keeps a failed step's own reason visible and still prints the Arabic and English sentence for a wrong database password.
- Not run here: pytest, the app, CI. Nothing in this state is acceptance.

## State after f834e50 (9 December 2026)

42 commits on top of 5ec4b80: refusals, language, the expiry pass, sync and one database per CI session. Read in the
diffs; nothing was run.

- **A refusal now says which check refused.** `app/refusal_messages.py` maps the engine's English refusal text to a short
  code and an owner sentence. The URL carries the code (`?error=fields`, `?error=year`, `?error=source`), never a
  sentence, and the screen resolves it. An unmapped refusal keeps the screen's own blanket sentence and its raw text goes
  to the log, so a new rule cannot leak English onto an Arabic page. Wired on the policy editor (preview, save, confirm),
  the manual opening review, the overtime day screen, the late-year block, the department workflow, the month preview and
  balance explanation, and the payslip receipt page.
- **The expiry pass marks, it does not record.** `app/leave_carry_expiry_auto.py` `mark_due_grants` writes
  `leave_carry_expiry_due` (migration `0144_carry_expiry_due`, unique per grant, `grant_kind IN ('carry','annual')`) and
  no ledger row; `expire_due_grants` and the automatic posting are gone. The carry-expiry screen shows each grant with
  «مستحقة الاستبعاد من <date>» (`Due for exclusion since`), and the exclusion is recorded only by the reviewed confirm
  form. `expiry_aware_balance` returns the raw ledger, so no screen or document loses a day to a machine.
- **The sheet never prints a number it cannot stand behind.** A screen waits up to `LOCK_WAIT_SECONDS = 10.0` for the
  pass lock; if the pass is still busy it returns `balance=None` and `preparing`, and the page says
  «جارٍ تجهيز الأرصدة، أعد تحميل الصفحة.» with no number. A failed pass returns `pass_failed` with no review entry, so
  "the pass failed" and "a grant waits for HR" are two different sentences. Still open: the sheet-level test (open the
  form during a start, assert the number or the message) is not written; what is proved is the read path.
- **Carry-expiry refusals are mapped, 19 of them,** in `app/leave_carry_expiry_messages.py`; an unmapped one keeps the
  blanket sentence and logs. Still open: the route-level POST test needs the full HTTP acceptance run.
- **A fresh database holds no data row.** Three migration writes are gone: the schedule export counter row (`0135`), the
  sick-ledger audit row when no sick row exists (`0141`), and the system principal row (`0143`). The counter is created by
  the first export and the principal by `app.system_guard.ensure_system_principal` on the first pass that has a grant to
  mark. The install numbers do not change: `scripts/windows_install_proof.py` still expects the eight departments, one
  administrator and the empty business tables.
- **Language:** CI now runs `scripts/i18n_audit.py --check` (every screen sentence has an English and a Chinese entry) and
  `scripts/i18n_runtime_gate.py --check` (renders the 28 parameterless GET routes in `en` and `zh` and fails on Arabic,
  which is how the `/staff-actions` `<script>` row was caught). Pages that need an id are not covered by the runtime gate.
  `scripts/i18n_backend_audit.py` is new; the overdraft approval reason is mapped in `app/ai_error_display.py`.
- **Audit and sync labels:** `app/audit_display.py` `ACTION_LABELS` gained the stored actions that printed as raw codes,
  and sync conflict codes are labelled the same way. The `carry_expiry_auto` reason label was removed with the automatic
  posting it named.
- **Sync:** main stamps `main_seq` when it writes (`stamp_main_seq` in the before-commit hook), so a correction cannot
  take a lower number than the row it corrects. A duplicate department is matched by name; a paired device creates no
  reference data of its own. A refused duplicate delete changes nothing and shows as a conflict with both sides; a refused
  record is dropped whole so one local record cannot stop the pull. Values main overwrote on rows this device already had
  are listed on the sync status screen (`sync_pull_main_value_overwrote_device`) with the old device value, main's value
  and the time.
- **One database per CI session:** `scripts/run_ci_suite.py` gave every session in a shard the same database, so one file's
  leftover opening receipt or register row failed a later file with a shape it never creates. Every session now gets its
  own freshly migrated database (`<shard>_s<number>`), created and dropped by the runner, and the CI contract tests were
  updated to that design; the Linux plan bound moved to 583 s with a dated comment because three test files joined the
  inventory.
- **Two red tests that are not this round's:** `tests/test_leave_reconciled_exact.py` was red before this round and stays
  red (not fixed here, on the list rather than dropped). `tests/test_leave_carry_consumption.py` built its opening history
  once per employee and refuses a second opening, which the per-session database removes for CI but the fixture itself is
  not changed yet.
- Not run here: pytest, the app, CI. Nothing in this state is acceptance. A full `run_ci_suite.py` is about 73 minutes and
  was not run by the builder either.

## State after 07df69c (9 December 2026)

Six commits on top of f834e50, all sync. Read in the diffs; nothing was run.

- **A delete now travels from main to the other devices.** `op` is part of every exported row
  (`app/sync_device_export.py` `_OUT_KEYS`), and a marker row (`field '*'`, op `create`/`delete`) is sent for any entity
  the device's role may read at all (`marker_entities`). The device applies it: the record goes and a
  `sync_device_tombstones` row stays (migration `0145_sync_device_tombstones`, unique per entity and uid), so a later
  row for that uid is refused as `record_deleted_on_main` instead of rebuilding the record. A delete for a record the
  device never held still leaves the tombstone.
- **A delete made on a device still does not reach main.** `app/sync_apply_writer.py` refuses `op == 'delete'` in both
  `precheck` and `apply_op` (`delete_not_supported_yet`), so the session is refused and the record stays on main. The one
  place the app deletes a synced record today is the assistant's draft-leave delete (`app/ai_agent.py`), which is an ORM
  delete so the journal hook sees it and writes the marker.
- **Accept on an edit to a deleted record is an explicit undelete.** `_undelete_ops` in `app/sync_rules.py` builds a
  marked create from `sync_conflicts.record_snapshot` (migration `0146_sync_conflict_snapshot`; the device sends the copy
  in `record_snapshots` on push, `app/sync_device_client.py`), then the record's own values, then the device's edit. No
  stored snapshot means no accept: `app/sync_status_routes.py` closes the button and the row says why. `create_on_deleted`
  accept still has no rule and is still refused.
- **The employee's branch reaches the devices as a name.** `_branch_name_for` in `app/sync_pull_routes.py` adds the
  derived `employees/branch_name` row; `branch_id` itself is still never sent.
- **Fresh install and the principal:** the migration head pin follows `0144`, and the principal tests now pin first use
  instead of the migration, so a fresh database still holds no data row. The fresh-install proof pins
  `sync_device_tombstones` empty as well.
- **Gap found while reading, not fixed:** the skipped-rows table on the sync status screen prints the refusal reason as a
  raw code (`record_deleted_on_main`, `parent_not_found`, `unsupported_row`, ...) with no label in any language, and the
  new code has no label either. Small, but it is an owner-facing screen. Reported to the coordinator, who has the builder fixing it
  and widening the language gate to render the screen with data.
- **Pending, not a rule yet:** a change to the visibility definition (`visible_columns` / `marker_entities`) needs a
  device review. The builder is still working on it, so it is not written into the guide.
- Not run here: pytest, the app, CI. Nothing in this state is acceptance.

## The refusal sentences and the balance notice, checked on 07df69c (9 December 2026)

A full pass over the guide's error sentences against the code. Three places where the guide was wider than the code;
the guide was corrected, the code was not touched.

- **17 templates branch on the reason, 22 print one general sentence for the whole screen.** Branching on the reason:
  `accounts`, `advances`, `backup`, `leave`, `leave_departments`, `leave_manual_opening`, `leave_policies`,
  `leave_tier_recalc`, `overtime_day_review`, `password`, `payroll`, `payroll_allowances`, `payroll_run`,
  `payslip_receipt`, `reports`, `staff_actions`, `sync_device_pair`. One general line: attendance import, punch review,
  reconciliation, absence weights, advance policy, employee debts, insurance years, salary notices, security roster,
  schedule weeks, three-way review, login, the forms, `print_confirm`. A third group (52 templates) has no error block at
  all: those screens refuse by raising `HTTPException`, so the manager gets the friendly 400 page, which prints the
  Arabic reason when the route wrote one and «ارجع وجرّب مرة أخرى.» when it did not. The guide now names the screens that
  identify the rule and says the rest do not yet.
- **An unmapped refusal shows the generic line, not the screen's own sentence.** `owner_message` returns code `'1'` for
  a refusal it has no sentence for, and `sentence_for_code('1', table)` returns
  «حدث خطأ غير متوقع. أعد المحاولة، وإذا تكرر كلّم مدير النظام.» because no screen table has a `'1'` key. The comment in
  `owner_message` says the screen keeps its own blanket sentence, and each template's `{% else %}` sentence is therefore
  only reachable when the link carries no code at all. Behaviour is safe (no English, no empty badge); the comment and
  the templates' fallback do not describe it.
- **The balance wait is only on the leave request form.** `expiry_aware_balance` has one caller,
  `app/forms_routes.py` `/forms/leave`, and its three notices are `preparing`, "N grants need HR" and the pass failure.
  Other screens that show leave balances (the leave sheet, cash-out, payslip, reports) read the ledger without the pass.
  The guide names the leave request form now.
- **A `create_on_deleted` conflict has no accept and no explanation.** Only `edit_on_deleted` gets the closed-button
  reason on the conflicts screen, so a `create_on_deleted` row shows reject alone with nothing saying why accept is
  missing. `resolve_conflict` refuses it by design (no undelete rule for a created record); the screen does not say so.
- Not run here: pytest, the app, CI.

## Code item recorded on 9 December 2026 (payroll review on 07df69c): the reopen function is dead and the guide described it

- **`reopen_payroll_run` has no caller, and a user-facing rule was written as if it had one.** The function is
  defined in `app/payroll_workflow.py` (closed run only, written reason required, refuses a month that carries a
  balance into an existing later month or a debt that already has a payment, then clears the typed lateness figure and
  every recorded deduction decision and recomputes each unpaid item). Nothing calls it: no route, no button, no template
  branch, no assistant action, only tests. The reopen button was removed by the owner on 28 November 2026 17:32:23
  («شيله»), and the notebook entry for that decision already says the internal function stayed behind with no entry
  point. What was wrong was the guide: §5 item 16 described «إعادة فتح المسير تمسح كل القرارات المسجلة» as a live
  behaviour, while §6أ items 1 and 8 say there is no reopen at all. The guide now states that no screen reopens a run
  and that the state is unreachable, and the discrepancy is this item. Two ways to close it, both the builder's call:
  move the function to the abandoned-code branch the way the owner's rule handles removed features, or keep it with an
  explicit comment that it is unwired and not approved for use. Deleting it silently is not one of them.
- Not run here: pytest, the app, CI.
## Code items recorded on 9 December 2026 (attendance and leave review on 07df69c): two writers with no screen

- **`record_unpaid_accrual` has no caller, so the «مستحق غير مصروف» section can only ever be empty.** The writer lives in
  `app/unpaid_accruals.py` (employee, leave year, exact days, amount, reason, who recorded it and when) and nothing calls
  it: `app/leave_month_review_routes.py` only reads `EmployeeUnpaidAccrual` and `app/templates/leave_month_review.html`
  only prints the rows. USER_GUIDE §13 item 34 said HR records the line by hand, which no screen can do. The guide now
  says the section is read-only and the writer has no route. What the builder has to decide is whether a recording form
  is built (a mockup to the owner first, as with the sync screens) or the section is hidden while it is empty; the parent
  asked on 9 Dec 2026 for the section to be hidden rather than left permanently empty, and the guide says it is read-only.
- **`complete_incomplete_employee` has no route either, so an employee created on a paired device can never be finished.**
  `app/sync_apply_writer.py` writes a device-created employee with status `incomplete` (rule 8), and
  `app/sync_incomplete.py` holds the only function that fills position, salary and daily hours and sets the record active.
  `docs/SYNC_DESIGN.md` records it as not built: no route, no screen, no banner. Meanwhile the employee list offers an
  «غير مكتمل» status filter (USER_GUIDE §2), so the manager can see the record and has nowhere to complete it, and
  payroll, attendance and the leave screens leave it out. This one is the owner's own decision, not a nicety: C9e of
  27 November 2026 (his answer 5, 4:49:16, wamid ...QTU2ODEzNUQzRjMyQkUwRkUyOUIzQ0I3QThDMTJBMzAA, recorded in the
  decisions notebook) says a new employee recorded on an assistant device without salary and position stays pending,
  marked as having incomplete data, and the administrator gets a notice to enter what is missing. The notice and the
  path are both missing, so it has to be built. Not built here.
- Not run here: pytest, the app, CI.
- **Open question, 9 Dec 2026: the passport-number length rule (5 to 20 characters) is in the guide but not found in the code read.** USER_GUIDE §16أ item 16 says a foreign employee's certificate carries «رقم جواز السفر» and that the passport number runs from 5 to 20 letters or digits, next to the 200-character employee-name rule. The certificate route does choose the passport line for a non-Egyptian employee (`app/salary_certificate.py`, `passport = (employee.nationality or 'egyptian') != 'egyptian' ...`, with the label in `app/salary_certificate_text.py`), and `passport_number` is a real field (`app/validation_labels.py`), but no minimum or maximum length for it was found in the files read here. Either the rule lives somewhere not opened, or the guide states a rule the code does not hold. Not guessed, not changed: needs the builder to say where the length is enforced, or the line comes out of the guide. Not run here: pytest, the app, CI.

## Folded in from the code branch on c312aa6 (10 December 2026): the CI database lifecycle, the offline salary question, and the i18n gate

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
date, same day included. That refusal cited the coordinator as its source and no message ID could be found for it, so the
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

**The purity standard, corrected 10 Dec 2026 (the coordinator, 13:02).** "No Arabic in an attribute" was written wider than it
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

## The two unwired writers and the one missing feature (state on c312aa6, 10 December 2026)

- **`reopen_payroll_run`: the button is gone and nothing in the app calls the function. Whether a closed run should be
  reopenable at all is still open.** What is recorded is the button, not the feature: Mo, 28 Nov 2026 17:32:23, «شيله»,
  answering a question about the button (decisions notebook, the 2026-11-28 17:40 entry). That record carries the time
  and the word and no message ID, and its scope is removing the button. Current behaviour: a closed or approved run stays
  closed and a correction is a back-dated entry in the current month. `app/payroll_workflow.py` keeps the function
  because the test suite uses it to put a run into the reopened state, and a comment above it now says exactly that.
  That comment cites Mo and the 28 Nov quote with no message ID, so under the rule applied on 10 Dec 2026 it needs a
  source or neutral wording; that is the builder's edit in the code, not the guide's. **The open question is whether a
  closed run should be reopenable (question 2 of the 10 Dec morning report), and until it is answered the guide states
  the lock as the current behaviour and nothing more.**
- **`record_unpaid_accrual`: nothing calls the writer, and the section it feeds only renders when a line exists.**
  `app/unpaid_accruals.py` now says it is unwired on purpose, with no route, screen or button, and that payroll,
  clearance and reports never write it; the month-review section therefore never appears while the writer is unwired.
  Hiding the section while it is empty is the parent's instruction of 9 Dec 2026 to this task, not an owner decision, and
  with no writer it is already the behaviour. Whether a recording form is built (a mockup to the owner first) is open.
- **`complete_incomplete_employee` is the one of the three that is a missing feature, and it is DEFERRED, not done.**
  Deferred on 10 Dec 2026 with its reason: it does not hold up the single hotel laptop, and it does hold up the paired
  devices, which the owner phased after the laptop (one to four months). The screen's mockup is to be asked of the owner
  when that work starts, not now. What happens meanwhile is safe and is stated in the guide: a device-created employee
  is stored as a waiting row with status «غير مكتمل», it shows under that filter in the employee list, and every other
  screen's employee list excludes it (`Employee.status != "incomplete"` across `app/main.py`), so it earns no payroll, no
  attendance and no leave balance until it is completed. Nothing is lost, and nothing reaches the payroll by accident.
  Present in
  `app/sync_incomplete.py`: the `SyncIncompleteEmployee` row written by a device create, the validation (position, a
  salary above zero, daily hours between 0 and 24, the administrator's name), the completion itself (position, salary and
  hours written, status set to active, the service period created from the hire date), the audit row, the journal entry
  that carries it to the other devices, and two read helpers (`open_incomplete_count`, `open_incomplete_employees`).
  Missing: a route and a screen to fill those three fields, a link from the employee list's «غير مكتمل» rows, the
  administrator notice C9e asks for (the count helper exists and nothing calls it), the screen's strings in three
  languages with their gate entries, and tests for the route. The module's own docstring says a screen needs a mockup to
  the owner first, so the owner's approval gates the build.
- Not run here: pytest, the app, CI.

## State after e16c561 (10 December 2026)

21 commits on c312aa64, 148 files. Read in the diffs; nothing was run.

- The payslip's per-day detail note now prints, beside each day, the divisor the figure was priced with and the note's own result, and the arithmetic prints as one left-to-right run inside the Arabic line so it reads in order (`_detail_lines`, `app/payslip.py:209-247`). A figure HR typed as a number still prints no basis.
- The advance deduction prints the installment it is paying: `ADVANCE_PLAN = 'قسط {number} من {count} — {amount} من {principal}'` (`app/payslip.py:54`). No linked schedule, or two advances in one month, prints the deduction line alone.
- The payslip PDF refuses to print when its printed lines are further from the stored net than half a pound per printed line (`PayslipDoesNotAddUpError`, `app/payslip.py:533`) and when a linked schedule is more than a pound from the advance deducted (`PayslipAdvanceScheduleMismatch`, `app/payslip.py:101-111`); both answer 409 with a sentence in the interface language (`app/main.py:3992-4044`).
- Absence is whole days only: a fractional figure is refused on the item edit with its own code and sentence (`AbsenceNotWholeDays`, `app/payroll_blockers.py:39`), and rows already holding a fraction stay open.
- Arabic amount words put every number ending in 01 on the accusative singular: 7,401 «سبعة آلاف وأربعمائة وواحد جنيهًا لا غير», 5,001 «خمسة آلاف وواحد», 202 «مائتا جنيه وجنيهان», 6,391 unchanged (measured with `currency_words`).
- The register measures a cell in the font it is drawn in (`stringWidth`), gives the department its own column in the Excel sheet, and titles the lateness column «تأخير / انصراف» inside a «الخصومات» block.
- The salary certificate review page prints the source month in the page's language and carries «مصدر الراتب» as a label and a value in separate nodes, so both translate.
- Payroll refusals and the missing-employee alert name the employee in the page's language, not the Arabic snapshot.
- The launcher, the launch guard and the general unexpected-error sentence say «مسؤول التشغيل» / "the operations administrator" / «运行管理员». The backup-restore sentence the owner approved verbatim keeps «مدير النظام».
- The five tests CI reported red on c312aa6 are fixed in `68b49b1d`: the schedule screen uses its own `UNKNOWN_ISSUE`, the i18n gate builds its key with `as_posix()`, the health teardown test marks itself `database_unavailable_by_design`, the shift test matches `|fmt_time`, and the role-title scan drops the launcher lines instead of loosening.
- The header language picker keeps its place in `.app-lang-bar` above the page instead of floating over the first line of content.
- Not run here: pytest, the app, CI. Nothing in this state is acceptance.

## Code items recorded on e16c561 (10 December 2026): the Excel payslip skips both refusals

**Closed on 1d4fdc75 (10 December 2026):** items 1 and 2 below are fixed. Both payslip routes answer through one `_payslip_refusal` (`app/main.py:4038-4057`), and `build_payslip_xlsx` raises `PayslipDoesNotAddUpError` itself (`app/payslip.py:978`). The text stays as the record of what was wrong.

1. `/payroll/runs/{run_id}/items/{item_id}/payslip.xlsx` has no `try` around `build_payslip_xlsx` (`app/main.py:4056-4076`), and that builder calls `deduction_lines` → `advance_plan_note`, which raises `PayslipAdvanceScheduleMismatch`. A schedule that disagrees with the deduction by more than a pound therefore returns a server error on the Excel download instead of the 409 sentence the PDF route gives.
2. The add-up refusal exists only in `build_payslip_pdf` (`app/payslip.py:525-533`). `build_payslip_xlsx` computes the same rounding gap and, when it is larger than the allowance, prints the sheet without a gap line, so the Excel payslip can still be handed out with lines that do not reach its net. The guide's item 18 in section 5 says the Excel payslip prints the same figures as the PDF; for this refusal it does not.
3. The register prints the department inside the employee cell in PDF (the owner's 7 Dec order: name, then code and department) and in its own column in Excel (`app/payroll_register.py:550-557` against `:746-778`). Not a defect by itself, but the two outputs no longer look alike, and the guide now says so in section 16أ item 15.

## State after 7d3a1f50 (10 December 2026)

Three commits on e16c561, 31 files. Read in the diffs; nothing was run.

- Both payslip files refuse the same two records with the same sentences and the same 409, in the page's language (`_payslip_refusal`, `app/main.py:4038-4057`); the workbook also refuses a net its own lines do not reach (`app/payslip.py:978`). The gap recorded under "Code items recorded on e16c561" is closed.
- A month prints only through a filter that refuses anything which is not a stored month: `fmt_month` on the payroll list, the run header, the staff actions month and the leave month pages, and `month_label` for the certificate's source month. A money figure can no longer print as a bare number through a month filter, and `tests/test_templates_guard.py` now refuses a month filter reading a field that is not a month.
- `absence_days_in_month` bounds-checks the month before the divisor is used and raises `AbsenceDaysOutOfMonth` (`app/payroll_math.py:9-26`). The simulation names the reason `absence_bounds`, and the row prints «غير ممكن: القيمة خارج نطاق أيام الشهر» instead of the general sentence.
- The certificate's passport and national-ID refusals use the wording the three-language catalogue carries, so a clerk reads the same sentence on every page language.
- Display only: «من أصل» on the punch-review screen is a `kv-connector` with a real CSS rule, and the settings language picker is static inside its row.
- The CI concurrency group goes back to the branch, without the sha (037e4ec9): with the sha no run started for the newest head, without it a push cancels the run before it. The job-level groups keep the sha, and the protection is procedural: one push, then wait for its verdict.
- Not run here: pytest, the app, CI. Nothing in this state is acceptance.

## State after 0d52d2f2 (10 December 2026)

One commit on 7d3a1f50, three test files, no product line. Read in the diff; nothing was run.

- Three Linux failures on 7d3a1f50 were test isolation, not the product: the two-first-pulls test counted every department change in the shared schema, the three-source adapter test asserted an absolute leave-register count of zero, and the discard-checkpoint walk stopped at migration `0086` because a device another file had paired left its state row behind. Each now measures its own rows, and the discard helper clears the foreign device states in the same disposable-database-guarded block.
- No screen, sentence, figure or rule changed, so the guide and the CHANGELOG are untouched by this head.
- Not run here: pytest, the app, CI. Nothing in this state is acceptance.

## `f6313333`'s message describes a job-level split that does not exist (10 Dec 2026, record only)

Status: not fixed on purpose. The coordinator's decision, 10 Dec 12:55: the message stays as it is and the code stays as it is.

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

The letter key, in the owner's own words as relayed by the coordinator on 10 Dec 2026 — «يوم شغل ومتجمعين في الاخر»: a blank cell
is an ordinary working day and the letters are the exceptions only, with the totals gathered in the last columns of the
sheet. The five letters as he listed them: `W` راحة أسبوعية (weekly rest), `A` سنوية (annual leave), `S` مرضي (sick
leave), `U` غياب بدون أجر (unpaid absence), `H` رسمية (official leave). He does not write `P` at all, because a blank
cell is already the attendance. The letters
are leave-register codes, not attendance values, so they belong on the leave path. A blank day must therefore produce a
day worked with no punch time, and the reader must not invent one. Any letter outside those five is refused with a clear
error rather than interpreted, and identity is matched on the code exactly, never by name.

Two consequences for whoever builds it: the reader needs a new day-worked-without-a-punch path in the attendance model
(the owner's answer, not an inference), and the shape check has to accept a monthly grid instead of a punch header.

## State after a3369d7b (10 December 2026)

Eleven commits on 0d52d2f2, read in the diff. Nothing was run here.

- The monthly counter no longer takes a nine-minute late: the deduction is immediate and the counter stays where it is,
  and only a permission-covered nine-minute late still counts (`evaluate_month` in `app/lateness_rules.py`). The rule
  written on 4 December, that a nine-minute late counts, is superseded in the guide and the business rules guide, with
  the date on the line.
- The installment advance is inside the monthly 25% cap together with the regular advance (`reserved_amount` in
  `app/advance_workflow.py` now counts both kinds). The 100% exception stays regular-only.
- The leaver's last month is read from that month's payroll run, not from cash in the clearance sheet
  (`PAYMENT_SOURCE = 'payroll_run'` in `app/clearance_prefill.py`).
- The carry check runs for a paid item too (88915b4e): an action entered after a reopen can no longer make its
  difference disappear from the next month.
- No route or module can put a closed month back, and a test holds it (`test_no_route_or_module_can_put_a_closed_month_back`).
- The vendor logo is gone from the sidebar and the footer, and the desktop icon and favicon are the hotel logo
  (`app/static/hotel.ico`). No guide line named the old logo, so this is a CHANGELOG and notebook record.
- The monthly attendance register import stays open and is written above with the owner's letter key; the reader that
  accepts a monthly grid does not exist yet.
- Still open and unchanged by this head: the eight questions waiting on the owner, the review findings already listed
  in the earlier states, and the CI result. Not run here: pytest, the app, CI. Nothing in this state is acceptance.

## State after d40c6a9c (10 December 2026)

Two commits on a3369d7b, read in the diff. Nothing was run here.

- Two money defects the reviewer found are fixed. A review record saved in the older list shape was read as empty, so
  the approval refused a month nobody had changed after the screen; `_seen_marks` now reads the list as the highest
  entry of each kind. A financial entry whose kind is neither reward nor sanction used to be priced on the sanction
  line; `_staff_action_target` now stops the month with a message that names the kind.
- The vendor logo is off the installer: the Start menu icon is `hotel.ico`, the five vendor logo files are deleted from
  `app/static` so they no longer ship, the setup logs are `hotel-setup-*.log`, and `test_no_vendor_logo_survives.py`
  refuses the name in any template, the installer or the setup script.
- Seventeen decision attributions in code and tests now read "a delegated decision of 10 Dec 2026" instead of crediting
  the owner with a decision he delegated. No decision changed.
- Still open and unchanged by this head: the eight questions waiting on the owner, the review findings already listed,
  and the CI result. Not run here: pytest, the app, CI. Nothing in this state is acceptance.

## State after 4c2caace (10 December 2026, the final delivery head)

Sixty-one commits on d40c6a9c, 169 files, read in the diff. Nothing was run here.

- Migrations 0149 to 0154: a refused push records any reason, a payroll run can be cancelled, a debt payment can be
  reversed, a cancelled run frees its month, a cash-out receipt can be cancelled, and a carried-in deduction is a row
  with a source and a target.
- Two rules moved twice in one day and the code now holds these: a nine-minute late never enters the counter, with or
  without a permission, and the installment advance is outside the 25% cap (the delegated widening on a3369d7b was
  withdrawn in 138f6ccb after the decision log was checked). Both are corrected in the guide and the business rules
  guide with the date on the line.
- A draft payroll run can be cancelled with a written reason, an empty month never creates a run, a cancelled run no
  longer blocks its month, a financial entry captured by a draft is released, and a carry is released by hand or
  automatically when its source run is cancelled.
- A payment recorded by mistake can be reversed: an advance confirmation, a debt payment, and a cash-out receipt.
  **The cash-out reversal is service-only: no route and no screen calls `cancel_cash_out` on this head**, so the days
  come back through the service and not through the interface. That is the one built capability with no door.
- Clearance no longer answers 500 for an employee with a saved leave decision and a carried month; the shared read
  gate is proven end to end on a real PostgreSQL server in all three languages.
- Still open and unchanged by this head: the eight questions waiting on the owner, the review findings already listed
  in the earlier states, the monthly attendance register reader (14/7 in the guide), and the CI result. Not run here:
  pytest, the app, CI. Nothing in this state is acceptance.

## عكس الصرف النقدي للإجازات: closed on 549d1741 (10 December 2026)

Status: closed. On 4c2caace the reversal existed in the service only; 549d1741 adds the door.

`POST /leave/cash-out/{employee_id}/receipts/{receipt_id}/cancel` takes a written reason and calls `cancel_cash_out`,
the leave page carries the recorded receipts with their state and the reversal box, and the receipt stays in the record
with its debit. A reversed receipt is no longer read as cash paid (3e3f2dc5), and a settlement that references it is
marked as needing review while its frozen figure stays.

## State after 549d1741 (10 December 2026, the head the docs were pushed on)

Two commits on 4c2caace, read in the diff. Nothing was run here.

- The leave cash-out is inside the earnings total: gross is basic plus allowances plus overtime plus the cash-out, net
  is gross minus deductions, and paid and remaining ride the net. The line keeps its own name. This is the owner's own
  rule (item 1 of the twelve, «موافق» 26 Nov 2026 16:32:30); the 8 December shape printed it under the net.
- A recorded cash-out can be reversed from the leave page, and the three readers that counted a reversed receipt as
  cash paid now net it against the receipt.
- Six duplicate Arabic field labels are gone, and three guards that existed but ran nowhere are wired into CI.
- Still open and unchanged by this head: the eight questions waiting on the owner, the review findings listed in the
  earlier states, the monthly attendance register reader, and the CI result. Not run here: pytest, the app, CI.
  Nothing in this state is acceptance.
