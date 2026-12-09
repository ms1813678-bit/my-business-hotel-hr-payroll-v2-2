# Open items (tracked)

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

Mo's reply "2" at 18:41:02 on 3 December 2026 (relayed by Sanad; quoted question with three options) settled the audit page: the HR and Finance accounts may open it read-only, while backup creation, restore and the passphrase stay with the HR manager (system administrator) alone. Before that answer the split came from the standing item-85 default, which Mo had never been asked about. There is no write route on the audit page, so no separate write decision is needed. Device pairing and enrollment went back to the system administrator alone by Sanad's call at 20:08 the same day (527b740); sync status, the refused list and sync-now stay open to the other two accounts.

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

Mo confirmed the ladder on 4 Dec 2026 (01:00:14, 01:00:50, 01:01:05, 01:02:25, 01:02:43, and the waiver answer "1" at 01:24:13; relayed by Sanad, checked against the WhatsApp rows). Read in code at 2d6c161:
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

Mo's rule (approved 3 Dec 2026 22:58:13, relayed by Sanad; checked against the WhatsApp rows: his «1» quoting the finance-role line of 3 Dec 21:46:42): whoever can open a leave screen can save on it, so the finance manager writes leave exactly like the HR manager. `app/write_guards.py` now separates `hr_write_guard` (HR only) from `leave_write_guard` (HR and finance); the department workbook gate keeps its HR-only rule because the export, return and compare files carry leave balances, and `/leave/departments` hides those forms from finance. `tests/test_leave_role_parity.py` pins it. Confirmed again at 3ec157a by 888a9a9: `/leave/month-review` and its `register-review`/`register-confirm` posts (and the `reconciliation-*` posts) are `require_staff_write` (HR and finance, `app/dependencies.py` 161) with no role condition in `leave_month_review.html`, so finance saves the month-review registration; `tests/test_return_register_cycle.py` now proves it completes and stays idempotent instead of expecting a refusal. That commit changed tests only, not the guard. Note for the builder: the date this rule is cited with is 3 Dec 2026 22:58:13, not 4 Dec 2026 22:58. Six code files, three tests and three docs files carried the wrong date; the docs are corrected in this batch, the code comments are not mine to change.
USER_GUIDE: the three «مدير الموارد البشرية فقط» lines for leave screens now name both roles, and a note records the department-file exception. BRG chapter 5 has the rule with its source.
Not an open item; recorded here because it changes who can save where.

## The installer port batch (3ec157a, 4 Dec 2026)

- b5b3198 parses and range-checks the port, then probes it with a 1.5 s TCP connect on the typed host and, for 127.0.0.1, on `::1` and `localhost`, all before the database name, user and password prompts and before `.env` is written (`scripts/windows/setup.ps1` 33, 133-140). Nothing answering stops the run with a fourth failure sentence pair, Arabic first: «لا توجد خدمة PostgreSQL تعمل على المنفذ {0}. إن كانت خدمتك على منفذ آخر فأدخل رقمه، أو شغّل الخدمة على هذا المنفذ، ثم شغّل المثبّت مرة أخرى.» (68, 69). It sits beside the three pairs from d884cd6 and belongs to the installer guide, which does not exist yet; USER_GUIDE does not cover installer prompts, so no guide change.
- 3ec157a makes the probe's answer decide the failure on the interactive path: nothing listening gives the port sentence, something listening gives the credentials sentence, and the `Get-Service postgresql*` lookup is not consulted (196-205). The silent install and the existing-`.env` path keep the old branch, service lookup included. No sentence, wording or role rule changed.
- 6199f18 adds `-AnswersFile` (test-only, and no answers file ships) so CI runs the real interactive branch three times: an empty port, a wrong password, and the right answers. 9c80aa2 accepts any listener count on the CI port as long as every listener is PostgreSQL. dd79b40 replaces the retired `windows-2019` label with windows-2025 (default) and windows-2022. a9b8c98 moves the UTF-8 stream reconfigure into `main()` so importing the proof script no longer breaks pytest capture. CI and proof only.
- Not run here: the Windows installer, the install job, pytest. Read in code at 3ec157a.

## Proposal only: full English and Chinese user guides (not requested by Mo)

`USER_GUIDE.md` is the only guide in the repository and it is Arabic. The in-app text is already trilingual (`app/i18n.py`, `app/help_texts.py`, `app/usage_guide.py`), but there is no standalone English or Chinese guide file for the hotel to print or hand to a non-Arabic reader. Scope if Mo asks for it: one file per language, section for section the same as `USER_GUIDE.md` (1 to 18 plus 16أ), using the approved AR/EN/ZH wording already in the catalogs for every label and sentence, with no new decisions and no wording invented where a term was decided; the Arabic file stays the source and every later change is applied to all three in the same commit. Estimated as a documentation deliverable, not a code change. Not started: Sanad is holding it until Mo asks about docs.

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
silently. Raised by Sanad on 4 Dec 2026.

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
- 76e4b1c reverses 26fa92e: a successor opening *source* may be confirmed after the opening is posted, because the old selection is epoch-bound and cannot verify after a restore. A second *opening* stays refused in `review_opening_apply` and `apply_confirmed_opening` (`app/leave_opening_apply.py` 111). Sanad agreed on 4 Dec 2026. USER_GUIDE §13 item 20 and BRG 5.4 item 4 corrected; the earlier wording is in مهملات 36.
- b759528 re-stamps the product pin for `app/attendance_import.py` after 3f80a77 moved it. A record of drift, not a re-proof: `tests/test_windows_candidate_product_pins.py` only proves the pins match the committed bytes.
- bb7fca2 marks the integrated Windows parser candidate superseded (harness defect, not product) and 5bc4204 opens one wording item for Mo on the dashboard payroll link in Chinese. Both are recorded in their own sections above.
- Also in f28ab22: the stale tier-policy comment now says finance saves tier policies like HR, which is what `require_staff_write` on the editor and `leave_write_guard` on the save already did (`app/leave_policy_effective.py`). The waive section test expected the unapproved Chinese 工资单 where the decided term for the payroll run is 工资表.
- Not run here: pytest. Read in code at f28ab22.
- Month preview limits (review of ab2cbcd): the route wiring that builds `posted_months` keyed by employee from `LeaveMonthEarning` has no test. For a posted month in the past, the figure shown is the current ledger, which includes every later month's posting. It is not a month-end snapshot and must not be read as one.

## Sync writes: the finance device and the refused-push list (4 Dec 2026)

- A finance secondary device now writes what a finance account writes on the main machine. `may_edit` puts finance in the
  same branch as the admin device and `CREATABLE` gives it departments, leave types and leave records beside its salary
  notice. Source: Mo's parity rule (approved 3 Dec 2026 22:58:13, relayed by Sanad) checked against the main-machine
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

## The review of 0c65975 (8 Dec 2026)

Recorded here, not fixed: the tree was held still for CI's verdict on 0c65975 and none of the three reaches a fresh
hotel installation. The first one is to be closed defensively in the first later batch that goes up for any reason.

- A review figure row written by 0bb1083 holds `seen_entries` as a list of strings, and `approve_payroll_run` reads it
  with `json.loads(keys or "{}").items()`, which raises AttributeError on a list. A database that ran 0bb1083 can hold
  such rows; the hotel's has never seen that head. The fix accepts both shapes: a dict as it is written now, and the
  old list, whose entries are the `sa:<id>` / `ai:<id>` keys themselves.
- The run screen records what it shows inside a `try` that rolls back on any error, so a failed record leaves the page
  drawn without one and the approval then refuses with no explanation of why. It is the same class of gap as a run
  built by something other than the screen, which the audit row `payroll_approval_without_review_record` already
  names; what is missing is the screen saying so.
- `test_the_recompute_paths_never_record_the_screen` reads the source text of four functions, so a rename or a move
  into a helper breaks it without any behaviour changing. Replacing it with a runtime check (call the path and assert
  no review row was written) is the durable form; until then a failure there means read the function, not the figures.

## The reviewer's confirmed defects on 77967f0 (8 Dec 2026)

Fixed in this commit, each with a test that uses the reviewer's own figures:

- The salary certificate reads the salary in force on the first day of the month it is issued in, from the same
  history snapshot payroll and the clearance prefill read (`_employee_snapshot_on_date`). It used to take the last
  payroll run's basis, so a raise effective on 1 December was ignored, and its fallback order was the employee file
  before the last closed month, the opposite of what its own docstring promised. `salary_source` now says
  `salary_history` with the issued month; `last_closed_month` and `employee_file` remain the fallbacks, in that order.
- The English words on the certificate are built from the figure that is printed, and `currency_words_en` agrees in
  number (One Egyptian Pound, Two Egyptian Pounds, One Piastre). 5,000.50 printed 5,001 beside words that said
  "and Fifty Piastres".
- The Arabic words follow the counted noun (Mo through Main, 8 Dec 2026): جنيه واحد، جنيهان، ثلاثة جنيهات، أحد عشر
  جنيهًا، مائتا جنيه، ألف جنيه، ألفا جنيه، مليونا جنيه، and 12,345 reads «اثنا عشر ألف وثلاثمائة وخمسة وأربعون جنيهًا».
  Two deviations from the message that asked for this, both approved by Main on 9 Dec 2026 00:00: 1,000 prints
  «ألف جنيه» and 2,000 prints «ألفا جنيه» (the construct dual of thousand is two thousand, so the example's pairing
  would have printed 2,000 for 1,000), and the words carry no «مصري» because the sentence already says «جنيه مصري».
- The certificate form compares the amounts it prints, so a computed 8,000.75 beside a typed 8,001 no longer warns on
  first open.
- A payslip whose net stopped at zero with money carried forward prints no «فرق التقريب» line: 1,000 earned against a
  1,001 deduction is one pound carried, not a pound of rounding. PDF and Excel both.
- A register cell that prints zero pounds prints the dash, whether it stores zero or 0.40.
- The register's actual pay date ignores a superseded payment, so a correction dated in another month cannot print two
  dates.
- The register prints the rounding gap the way the payslip prints it: a line inside the deductions when the row is
  short, inside the earnings when it is long. The same month printed 1,985 of deductions on the register and 1,986 on
  the payslip; both now print the same figure and the net does not move.

Two rules recorded from this batch:

- **Renders and screenshots never touch the suite's database.** A synthetic employee seeded for a screenshot landed in
  the shared test database and failed a language-purity test on an unrelated page; the run had to be thrown away and
  repeated on a fresh database. Renders get their own database, always.
- **Rows written before the whole-pound rule need no migration.** A payroll payment or item stored with piastres keeps
  its stored value and prints whole pounds; there is no real hotel data in that state, and nothing rewrites money.

Still to do from the same batch (next commit): the four settled decisions on leave (45-day disability and +7 hazard
days removed, the 15/21/30 record only), a reversed installment that was already deducted, service outside the hotel
counting only through insurance years, and a fingerprint more than 12 hours after a shift start.

## The four settled decisions (9 Dec 2026)

Main's four settled decisions of 9 Dec 2026, relayed by Main. The owner asked on 9 Dec 2026 (00:19, voice message,
relayed by Main) not to be brought any more questions, so these four were settled by our recommendation on his
instruction: the decisions are ours, taken under that instruction, not his. Each one is implemented here with the test
that proves it.

1. **The 45 days for the disability category and the seven days for hazardous work are removed.** Not the owner's
   decision, and the register carries 15, 21 and 30 days only.
   - `app/leave_tier_preview.py`: `annual_entitlement_days` takes the tier and returns it, so passing either removed
     fact is a `TypeError` instead of a silent extra entitlement.
   - `app/leave_day_calculations.py`: `annual_month_accrued` no longer takes `annual_days`; the month accrues the
     tier's own days by the same daily rule as before.
   - `app/leave_month_preview.py`, `app/leave_late_year_routes.py`, `app/leave_month_preview_routes.py`: the two
     facts are no longer passed through the preview.
   - `app/templates/employees.html`, `app/main.py`: the employee form no longer asks for the two facts, and a posted
     value is ignored rather than stored. `app/models.py`: the two columns stay on the record so nothing already
     entered is lost, with a comment saying they change no calculation. No migration is needed.
   - Tests replaced: `test_annual_entitlement_from_the_two_recorded_facts` became
     `test_the_year_carries_the_tier_alone`, `test_the_extra_entitlement_accrues_by_the_same_daily_rule` became
     `test_the_month_accrues_the_tier_and_nothing_else` (both in `tests/test_leave_policy_preview.py`), and
     `test_the_two_entitlement_flags_are_off_until_hr_ticks_them` became
     `test_the_two_entitlement_flags_are_gone_from_the_form` in `tests/test_employees_form_flow.py`.

2. **A reversed installment is not due.** The reversal means the money was given back, so counting the installment
   again would ask the employee to pay it twice.
   - `app/payroll_workflow.py`: the six due queries now ask for `status == "scheduled"`, and so does the merge check in
     `_move_installments_forward`. `app/main.py`'s archive guard and the remaining figure in `app/ai_hr_queries.py`
     follow the same rule.
   - The reopen path stopped producing `reversed`. `_release_advance_installments_for_run` (renamed from
     `_reverse_advance_installments_for_run`) puts an applied installment back to `scheduled`, clears its applied
     fields and keeps `payroll-run:<id>:reopened-by:<actor>` in its reference, so a reopened run collects the same
     installment again when it closes. `reversed` now means one thing only: the money was actually returned or the
     installment was cancelled, and such an installment is never due again. Mixing the two meanings left an advance
     that was never collected.
   - Tests: `tests/test_advance_installment_on_paid_item.py::test_a_reversed_installment_is_not_due`, and in
     `tests/test_g4_item4_leaver_debt.py` the reopen test now proves reopen-then-close brings the debt back while
     `test_a_genuinely_reversed_installment_is_never_due_again` proves a returned installment stays out. The four
     pins that read the post-reopen status were updated to `scheduled` (`test_payroll_routes.py`,
     `test_g4_payroll_real_pg_chain.py`, `test_g4_payroll_real_pg_flow.py`,
     `test_g4_payroll_lifecycle_characterization.py`); each still pins the release, not a reversal.

3. **Service completed outside the hotel does not count towards the ten years that open the 30-day tier.**
   - `app/leave_tier_preview.py`: the ten years are `service_year - 1` only. `previous_service_years` stays recorded
     and validated on the file, and it enters through the insurance years (`tier30_by_insurance_years`) and nothing
     else. `app/models.py`: the column comment says so.
   - Test replaced: `test_previous_service_outside_the_hotel_counts_towards_the_ten_years` became
     `test_previous_service_outside_the_hotel_does_not_count_towards_the_ten_years`.

4. **A fingerprint more than twelve hours after a shift start belongs to the shift that started, with a two-hour
   margin.** `app/attendance_reconciliation.py`: the crossing boundary after the start is fourteen hours
   (`CROSSING_AFTER_START_MINUTES + CROSSING_MARGIN_MINUTES`). The before-the-start direction keeps twelve hours,
   because the decision named the after-the-start case only.
   - Tests replaced: `test_work_date_for_punch_12h_boundary_is_exclusive` became
     `test_work_date_for_punch_gives_the_started_shift_two_hours_past_twelve` in `tests/test_shift_8_12_extra.py`, and
     the parametrised cases in `tests/test_attendance_duplicate_and_overnight.py` now carry the fourteen-hour edge
     under `test_work_date_for_punch_keeps_twelve_hours_before_the_start_and_fourteen_after`.

Change written by Instinct. CI to confirm; not acceptance.


## D32 from the muse list: gcd() in migration 0070 (9 Dec 2026)

Muse's highest-risk item said the CHECK in `alembic/versions/0070_exact_leave_amount.py` uses `gcd()`, which it
called not a PostgreSQL function. It does not reproduce on the supported release.

Checked by running, not by reading. On a fresh empty database `d32_gcd_check` on the local server (PostgreSQL 16.2),
`alembic upgrade head` completed with no error and reached `0132_employee_unpaid_accruals`; the constraint
`ck_leave_ledger_exact_amount` is present on `leave_balance_transactions`, `select gcd(4::numeric, 6::numeric)`
returns `2`, and a scratch table carrying the same predicate rejects 4/6 and 10/4 while accepting 2/3 and -2/3.

`gcd(numeric_type, numeric_type)` is documented in the PostgreSQL 16 manual, appears in the 13 manual too, and is
absent from the 12 manual: the function exists from PostgreSQL 13 onwards. PostgreSQL 16 is the only supported
database (`README.md`, `docs/WINDOWS_INSTALL.md`, `docs/PROJECT_DECISIONS_NOTEBOOK_AR.md`), so the migration runs
where it is meant to run.

Closed as not reproducible on the supported release. No early version check was added: it would be code that never
runs on a supported database.


## Open wording, and one natural difference between the two printed forms (9 Dec 2026)

- The Arabic title `EXCESS_ADVANCE_TITLE` in `app/payroll_workflow.py:1562`, «زيادة سداد سلفة مستنية موافقة», is new
  wording introduced in this batch. It has its English and Chinese translations and it is used on the run screen, but
  it is not a wording the owner has confirmed. It stays listed here until he does.
- A cell under half a pound prints a dash in the PDF and a zero in the Excel file. That is a natural difference
  between the two formats, not a defect: both print the figure the row stores and neither rounds the stored amount.
- Migration `0133_release_reopened` releases the installments an old reopen marked `reversed` back to `scheduled`,
  matched by the reference the reopen wrote, so a reopened run collects them again; a reversed row with any other
  reference is a real return and is left alone. `reversed` stays a valid status, because that state has to remain
  representable.
- Migration `0134_overtime_divisor_8_9` narrows the daily award divisor to 8 and 9, the owner's rule (5 Dec 2026,
  through Main). Before narrowing it counts the stored awards and the receipts that carry any other divisor and
  refuses with the count if there is one: an award is immutable, so those rows are HR's to review, not the
  migration's to rewrite. No database on this machine has such a row, and no code path writes 12 today.

## Batch three, first group (9 Dec 2026)

- **M3 fixed.** The advances report printed its total from the unrounded sum while the summary above it printed the
  rounded one, so one sheet could show two totals for the same rows (two advances of 100.50 gave 701.00 in the total
  and 702 in the summary). The total is now the sum of the printed lines, the same figure the summary prints.
- **M4 fixed, and the rule settled (9 Dec 2026).** The staff-actions report summed raw amounts, so its total disagreed
  with its own printed rows; the total is now the sum of the printed lines. Which rows the total covers is settled as
  well, by Main on 9 Dec 2026: the printed total is the sum of the printed lines on the sheet, and the summary keeps
  its own approved-only lines beside it. The triage's suggestion to take the total from the summary's set was refused
  for that reason, because it would print a total that disagrees with the rows above it.
- **M7 not reproducible.** The certificate reads its start date from the open service period and falls back to
  `Employee.hire_date`, which is not nullable and has no null path, so the `AttributeError` the review describes
  cannot happen. A salary basis of zero already refuses with its own message instead of printing 0, which is the
  second half of the same item.

## Batch three, the certificate (9 Dec 2026)

- **Fixed.** CERT-H, the name cap: the form and the validator held the employee name at 80 characters while the entry
  rule (`app/name_rules.py`) allows 200 Arabic letters, so a legal long name could not be certified at all. CERT-I:
  the English sheet wrote its two dates two different ways ("Date: 09/12/2026" beside "since 01 / 01 / 2024"). CERT-B,
  the part that prints: the review page printed «الشهر المصدر: None» on the employee-file path, and the month is now
  left out when there is none.
- **CERT-B, the rest, deferred by Main (9 Dec 2026).** The section heading is now the neutral «بيان الراتب», because the
  source can be the salary history, the last closed month or the employee file. The three computed source fields
  (`basic_field`, `salary_source`, `allowances_source`) are deliberately not shown: that is an addition to the review
  page, and it waits to be gathered with every other new Arabic label into one list for the owner.
- **CERT-D fixed (Main, 9 Dec 2026, under the owner's delegated authority).** A foreign employee could not be certified
  at all: the form required a 14-digit national ID while the system stores a passport and no national ID for a foreign
  employee. The passport is now accepted, and the line is named after the document it holds: «رقم جواز السفر» /
  "Passport No." / «护照号», never "national ID" over a passport number. The wording is new Arabic and sits in the
  batch-three list for the owner; the Egyptian path is unchanged.
- **CERT-F fixed (Mo through Main, 9 Dec 2026).** The sentence named the currency twice: «5,001 جنيه مصري فقط (خمسة
  آلاف جنيه وجنيه واحد لا غير)». The words inside the parenthesis now carry no currency name, so it reads «5,001 جنيه
  مصري فقط (خمسة آلاف وجنيه واحد لا غير)». The same rule went to the English and Chinese sheets, which had the same
  repetition: "(Five Thousand and One)" and «伍仟零壹整». A piastre amount keeps the names, because they are what tells
  pounds from piastres inside one parenthesis.

## Batch three, the payroll register (9 Dec 2026)

- **REG-A not reproducible.** The workbook's «تاريخ الصرف الفعلي» column already filters
  `PayrollPayment.superseded_by_payment_id IS NULL` (the same filter `payment_totals` uses), with the REG-6 comment
  from the 8 Dec batch, so a corrected payment cannot print both dates. The review's line numbers predate that fix.
- **REG-D not reproducible.** The printed register already tests the *printed* figure before it writes the dash, so a
  column of values under half a pound prints dashes, not "0" (REG-7 of the 8 Dec batch, in `num()`).
- **REG-B fixed.** The printed register carries the workbook's two notes (the zero-column note, and the
  missing-allowances note with the names) in all three languages, and the pay-date column, under the short approved
  header «تاريخ الصرف» / "Payment Date" / «支付日期», allowed to break over two lines (Main, 9 Dec 2026: the printed
  sheet must not drop information the workbook has). The column is measured on its own text, the employee column keeps
  its 40 mm, and the figures take the rest.
- **REG-C fixed.** The refusal message was Egyptian colloquial inside the code; it is now formal Arabic, and its two
  translation keys in `app/i18n.py` were moved with it, so the English and Chinese pages get their own sentence.

## Batch three, the payslip (9 Dec 2026)

- **PS-1 not reproducible.** The rounding-gap line is already suppressed whenever money is carried forward: the printed
  payslip computes it only when `carried_out <= 0`, and the workbook forces the gap to zero when `carried_out_amount >
  0` (both carry the PAY-5 note from the 8 Dec batch). So a net held at zero by a shortfall cannot also print a
  positive gap line.
- **PS-2 fixed as a payment rule (Main, 9 Dec 2026: option (b), no migration).** A remainder of half a pound or less
  counts as settled: the printed net is the ceiling for a payment, `payment_totals` reports it as fully paid with
  nothing due, and the difference is written to the audit log as `payroll_payment_rounding_settled` with the stored
  remainder and the amount settled. No stored figure is rewritten, and no migration touches item numbers. The earlier
  note is kept below for the record.
- **PS-2 as first recorded (needs a decision, and it moves stored money).** No migration rounds a stored `net_pay`: only
  `0019_payroll_runs` mentions the column, and it does not round. A run closed before 8 Dec 2026 can therefore hold
  6,000.50 while the payslip prints 6,001, and the half pound never reaches the employee, so the item never reads as
  fully paid. Two ways out, and both change stored money or a payment rule, so neither is mine to run: a migration
  that rounds the stored net on closed items of that era (and says what happens to the 0.50), or a payment rule that
  treats a remainder under half a pound as settled. Recorded for Main.

## Batch three, attendance identity (9 Dec 2026)

- **ATT-1 fixed.** An employee coded «007» and a fingerprint file writing «7» never met, in either direction: the
  clash check read identifiers through `canonical_key` (leading zeros dropped, matching the stored `canonical_id`),
  while the alias map and every lookup used `normalize`, which kept them. One canonical form now builds the alias map
  and matches the cells, so «007», «7», 7.0 and the Arabic-Indic ٧ are one employee, and two employees coded «007» and
  «7» are still refused as a clash. This settles OWNER_QUESTION_7 in `tests/test_attendance_code_mapping_extra.py`
  ("are leading zeros significant?") with the answer the 5 Dec 2026 canonical-id decision already gave for storage.

## Batch three, the three-source review page (9 Dec 2026)

- **I18N-1 not reproducible.** The page already renders in English and Chinese: `tests/test_threeway_review.py::
  test_the_screen_is_pure_english_for_an_english_reader` asserts "Three-source review", "Open days" and "Run the
  comparison" on the page and no Arabic left, and it passes. `scripts/i18n_audit.py` reports six of the page's Arabic
  strings as having no English entry, but adding them raises `app.i18n.TranslationConflict`: the file holds more than
  one catalog and the key already exists with a different value (ZH «三源审核»). The audit reads one catalog, so its
  list is a false positive here; the rendered page is what decides.

## Annual-leave entitlement and the leave-law flags (9 Dec 2026)

- **Reserved for legal review (Main, 9 Dec 2026).** The two leave-law flags on the employee file
  (`disability_category`, `hazardous_work`) may raise or change the statutory annual-leave entitlement. Egyptian law
  12/2003 was replaced by a law in force from 31 August 2025, and the earlier text counted ten years "with one employer
  or more", so previous service may count. The 9 Dec decisions (dropping the 45-day tier and the +7 days, and counting
  the ten years at this hotel only) may therefore sit below the statutory minimum. A legal review is under way, and
  the entitlement figures are frozen until it lands: nothing in the code changed them.
- **What the system does meanwhile.** Both flags stay recorded on the employee file exactly as they were, and an
  employee carrying either one shows «استحقاق الإجازة لهذا الموظف يحتاج تأكيد يدوي قبل الاستخدام» on the leave file
  screen (`/leave/workbench`), in Arabic, English and Chinese. The system neither grants nor refuses silently; the
  notice is the only change and no number moved.

## Annual-leave entitlement under law 14/2025 (9 Dec 2026)

- **The legal position (Main, 9 Dec 2026, after the legal research).** Egyptian labour law 14/2025, article 124, is in
  force from 1 September 2025 and replaced law 12/2003. It gives 15 days in the first year, 21 from the second, 30
  after ten completed years **with one employer or more** or past fifty, and **45 days for persons with disabilities
  and dwarfs** as a category of its own. Less than a year is prorated, with a floor of six months. Decree 49/2026 lists
  the hazardous, harmful and remote sectors, and hotels and Cairo are not among them.
- **45-day category restored.** Removing it was contrary to the article for any employee carrying the disability flag.
  It is a merged category: 45, not 21/30 plus 45, and it does not wait for a year of service. The rule lives in
  `app/leave_tier_preview.py` and is tested. **Wired (002cd3a):** all four callers of `annual_tier_preview`
  (`department_workbook_tiers.py`, `leave_month_preview_routes.py`, `leave_preview_segments.py`,
  `leave_late_year_routes.py`) pass the employee's flags, and the workbook source is version 2 with a full fallback to
  version 1 for a workbook that predates the columns. The manual-confirmation notice still prints for the hazardous
  flag, which stays non-automatic.
- **Ten years count previous service.** Service finished outside the hotel now adds to the hotel's completed years for
  the 30-day category; the insurance years stay a separate qualifying route. Tested, same wiring note as above.
- **45 now reaches the arithmetic (9 Dec 2026).** The category was resolved on the screens and refused by every
  calculation under them: `annual_month_accrued`, `calculate_exact_month`, `calculate_exact_month_segments` and
  `annual_settlement_split` accepted only 15/21/30, and `day_tier`/`month_segments` had no disability parameter, so a
  flagged employee's month was earned on 21/30 while the workbook printed 45. All four checks accept 45 as its own
  category now, the day tier and the month's runs carry the flag, and the workbook projection earns from the same runs
  it prints. Tested on each path: the workbook evidence (tier and segments), the month preview, the exact month and the
  annual settlement.
- **The seven days stay non-automatic.** The flag stays recorded, and the notice on the leave file and the annual
  settlement keeps saying the entitlement needs a manual confirmation. The system never grants the seven by itself.
- **Base 15/21/30 unchanged.**

## Money items from the review triage (§4.3, M1-M16), 9 Dec 2026

### Closed

- **M8, M9, M10, M11, M12 — closed in 812a281.** A value the system cannot read escaped as a Python exception from
  inside decimal, sqlalchemy or a comparison, so it left the route as a 500 instead of a rejection the page can show.
  Each now refuses by name: `printed_pounds` (NaN/infinity/non-numeric), `salary_change_problem` (missing effective or
  hire date, with the Arabic sentence for `date_invalid`), `update_payroll_item` (non-numeric entry through one helper),
  the payroll simulation (a row that cannot recompute is marked infeasible with its reason instead of throwing), and
  `saved_department_ids` (a corrupt stored list falls back to the department names). Five tests, each proved to fail on
  the old code first. No figure and no rule changed.
- **M3 — already closed in ef83032.** The advances report total is the sum of the printed lines, the same figure the
  summary prints, so one page cannot show two totals for the same rows.
- **M4 — already closed in 510552c.** The staff-actions report reads approved data only, so the total, the details and
  the summary come from the same set.
- **M1 — closed by Main's decision of 7 Dec 2026, verified in the code.** The row's printed net is its own printed
  earnings minus its printed deductions (advances included), and a carried excess is a separate column beside it, so a
  page shows one net per row. The stored `net_pay` and the money paid are untouched; this is what prints.
- **M7 — not reproducible**, see the earlier entry above.

### Left for the owner, with the reason each one needs a decision and not a patch

- **M2 — the penalty budget is reduced by the whole carried amount.** Fixing it means splitting the carried figure
  across its own items before the penalty budget is computed, which changes a computed number on a live rule
  (payroll-rules item 6). Left as it is until the owner says which figure is right.
- **M5 — staff-action amounts silently round, and approval does not repeat the creation-time refund-days check.**
  Refusing fractions changes what the screen accepts, and unifying the duplicate check changes what approval allows;
  both are rules about acceptance, not defects in arithmetic.
- **M6 — a mid-month name or position change clears the Latin/English/Chinese snapshot.** The first-of-month snapshot
  only carries `full_name`, `department_id`, `position`, `basic_salary` and `daily_hours`; the language variants are
  read from the live employee, so when the name or position changes the variant prints empty. Keeping them needs the
  change history to record those variants too, which is a schema and history change, so it is a decision.
- **M13 — the allowed overtime divisors disagree: two paths accept 12 and one refuses it.** 12 is not an allowed basis
  anywhere in the rules, but removing it touches a database CHECK constraint (migration) and changes what an existing
  saved row may hold, so it waits for the owner's word.
- **M14 — the assistant accepts a basic salary of zero while the shared limit refuses it.** Aligning it rejects an
  input the assistant accepts today.
- **M15 — the national-ID check runs always on create and only for Egyptian nationality on edit.** One validator for
  both makes the edit path stricter than it is today.
- **M16 — two tests pin opposite outcomes for the same mid-month salary change.** One expects a success at 10,548.39
  and the other a refusal. Which one is right depends on how run creation treats a mid-month change, and that is a
  rules question about which behaviour the owner wants, so neither test was moved.

## Decree 49/2026 on the hazardous, harmful and remote sectors (9 Dec 2026)

- **The source, so it does not rest on anyone's word.** Minister of Labour decree 49/2026 listing the establishments and
  sectors where the seven-day increase applies, as filed in the Official Gazette record:
  https://dspace.id.com.eg/items/f32b4a07-6598-4ed8-a170-60d631a57221 and the text at
  https://lexporta.com/law/3050622/. Hotels, and Cairo, are not in it, so the seven days stay a manual decision and
  never arrive as a tier.

## Not reproducible, verified by measurement (9 Dec 2026)

- **CERT-G — the salary certificate's difference warning showing as soon as the page opens.** The reviewer measured the
  nine pairs the server actually produces (6,000.40 / 6,000.50 / 6,000.75 / 6,100.70 / 8,000.75 / 9,999.99 / 6,000 /
  1,000 / 0): in all nine the warning stays hidden on open, and no figure differs between `printed_pounds` and the
  page's `Math.round`. Recorded here rather than changed, so no code moves on a report that does not reproduce.

## PostgreSQL client version must match the server (9 Dec 2026)

- **Four dump tests went red for the client's version, not the product.** `app/backup_workflow.py:584 _find_pg_tool`
  returns the first `pg_dump` on PATH. With a 14.24 client against a 16.2 server, `pg_dump` aborts with "aborting
  because of server version mismatch" before it reads anything, so
  `tests/test_g8b_injection_budget_memory.py::test_conversation_memory_is_in_every_database_dump`,
  `tests/test_sync_uid_roundtrip.py` and the two `tests/test_restore_fresh_install_passphrase_message.py` tests were
  red in every full run from 4 December. Measured on 9 Dec with a 16.16 client on PATH: 17 passed across the injection
  and sync files, 2 passed on the restore file, all four green.
- **This is an environment requirement, not a code change.** The CI job runs against a `postgres:16` service, so its
  client matches the server by construction. Any other machine needs client tools of the server's major on PATH before
  the full suite means anything; the local box used the jammy pgdg packages extracted to a directory and prepended to
  PATH, and the versions were 16.16 against 16.2.
- **`tests/test_m1a.py` reported "1 skipped" because xlwt was missing, not because it has no tests.** The module calls
  `pytest.importorskip('xlwt')` at import time, so without the library every test in the file is skipped and the unit
  reads as exit 5. With xlwt 1.3.0 installed: 10 passed. Nothing to change in the file; the .xls tests are real and run
  once the library is there.

## The employee-actions report showed two totals with nothing saying what each was (9 Dec 2026) - closed by naming

- **What the reader saw.** A sheet with one approved reward of 100.50 and one draft of 100.50 printed rows of 101 and
  101, a total row of 202, and a summary line «مكافآت مالية معتمدة» of 101. Both figures were right: the total row adds
  up the rows printed on the sheet, drafts included, and the summary counts approved money only. Side by side with no
  words they read as a contradiction.
- **Closed by the label, not by a decision.** The total row now says «إجمالي الإجراءات المعروضة (يشمل المسودات)»
  whenever the sheet carries a draft, and stays the plain «الإجمالي» when it does not. No number moved, and the summary
  keeps its own label. This was a naming fix under Main's delegated authority, so nothing here waits on the owner; the
  new Arabic string is in the batch he reviews.

## Muse's review of d8f8ab6 (9 Dec 2026) - three defects fixed, one question opened

- **The rounding settlement row recorded two opposite facts as one row.** Paying 6,001 against a stored 6,000.50 and
  paying 6,000 both settle half a pound, and both wrote `old_value 6000.50 / new_value 0.50` under the same reason, so
  the log could not say which way the money went. The sign now carries the direction (0.50 paid above the stored
  remainder, -0.50 left unpaid) and the reason says it in words. Two pins in `tests/test_payroll_guards.py`; both fail
  on the code before the fix.
- **The total row's label reached the PDF and both workbooks but not the page.**
  `app/templates/report_view.html` printed a fixed «الإجمالي», so the page showed the figures without the words the
  label was added for. It now prints `result.totals_label` when the sheet carries a draft, and the page translator
  renders it in the UI language like every other label on the page.
- **A failed configuration step left no reason in the setup log.** `installer/MYBusinessHotelHR.iss` `FailInstall`
  wrote the note and exited, and the message box is skipped in a silent install, so the log said only "The
  configuration step did not finish". It now writes `Log('Setup did not finish: ' + Reason)` before `ExitProcess`, which
  covers a silent install and any run with `/LOG=`.
- **Open question: a department file that starts mid-year.** Main ruled on 9 Dec 2026 that the twelve-month condition
  stays as it is. The real file for Mohamed carries twelve whole months, and the refusal names the missing months and
  the tabs it found, so the repair is exact. If a department file opened mid-year ever appears, an explicit opt-in is
  the next step, not a default change. Recorded here so the next reviewer does not read the refusal as a defect.
- **The total row's label wording stays as it is in Mohamed's batch** (Main, 9 Dec 2026). No wording moved.
