## Batch twenty-two on 549d1741: the leave cash-out is inside the total, and it can be reversed from the screen (10 Dec 2026)

- The printed total rises by the leave cash-out: gross is basic plus allowances plus overtime plus the cash-out, net is
  gross minus deductions, and paid and remaining ride the net. The cash keeps its own named line on the payslip and the
  register, so nothing is merged and the totals still add up. Printed under the net it was a figure the payment screen
  refused to pay, which is the state the owner's own rule never asked for.
- A recorded cash-out can be reversed from the leave page: the receipt table carries the reason box and the reversal
  button, the days come back through one counter credit, the receipt and its debit stay in the record, and a settlement
  that references it is marked as needing review while its frozen figure stays.
- A reversed receipt is no longer read as cash paid: the source-year half cap, the later-cash refusal and the year-2
  split all know the credit and net it against the receipt.
- Six duplicate Arabic field labels are gone, so the program says one word for an allowance instead of two.
- Guards that existed but ran nowhere now run: the backend translation audit in both CI jobs, a catalogue gate that
  refuses an Arabic value on the English and Chinese screens, and a weight check that reads the filesystem.
- Written by Instinct; CI to confirm, not acceptance.

## Batch twenty-one on 4c2caace: cancelled runs, reversed payments, and a carry that names its month (10 Dec 2026)

- A payroll run can be cancelled: a draft, with a written reason, nothing deleted, and the month is free to build
  again. A run carrying payments refuses and names the step that exists, and a month with nobody in service never
  creates a run in the first place.
- A carried-in deduction names the month it came from and can be released, by hand or automatically when the source
  run is cancelled. A later month already approved keeps the figure it paid, and the record says so.
- A payment recorded by mistake can be reversed: an advance confirmation goes back to approved, a debt payment stays
  on the record marked reversed and the debt returns open. A recorded cash-out reversal exists in the service, with one
  counter credit and the receipt marked cancelled, but no screen calls it yet.
- A cancelled month frees the entry it captured: a financial entry linked to a draft run is released and the draft
  rebuilt; once the month is approved the refusal names the opposite entry in next month's run.
- The financial manager can open a deduction and see the days behind it: the price in force, the money it produced,
  the price of a minute, the divisor the payroll uses, and a rounding difference line instead of a hidden piastre.
- The lateness counter takes no nine-minute late at all, with or without a permission, and the installment advance is
  outside the 25% cap again; both rules moved twice on this branch and these are the states the code holds.
- The payslip freezes each item's title and department at the approval, the amount in words follows one style on every
  sheet, page numbers come from the saved stack, and the footer sits 11 mm from the edge.
- Clearance no longer answers 500 for an employee with a saved leave decision and a carried month, and its print
  refusal says the reason the screen gives.
- Written by Instinct; CI to confirm, not acceptance.

## Batch twenty on d40c6a9c: two money defects, and the vendor logo leaves the installer (10 Dec 2026)

- A financial entry whose kind is neither a reward nor a sanction used to be priced on the sanction line by default,
  so a row nobody classified took money off a pay. The month now stops with a message that names the kind.
- A review record saved in the older list shape was read as an empty record, so every entry the reviewer had already
  seen looked new and the approval refused a month nobody had changed after the screen. It is read as the highest
  entry of each kind now, and the false refusal is gone.
- The Start menu icon is the hotel's own, the vendor icon and its logo files are deleted from `app/static` so they no
  longer ship with the installer or reach the hotel's laptop, and the setup logs are named `hotel-setup-*.log`.
- Decision attributions in the code and the tests say a delegated decision of 10 Dec 2026 instead of putting words in
  the owner's mouth.
- Written by Instinct; CI to confirm, not acceptance.

## Batch nineteen on a3369d7b: the late minutes stop feeding the counter, and the installment carries the cap (10 Dec 2026)

- A late arrival of nine minutes or more is still deducted at once, and no longer counts toward the monthly counter.
  The owner's example holds: a counter of eight plus a nine-minute late stays at eight, the month is not cancelled, and
  the nine minutes cost 3.75 on a 6,000 basic and an eight-hour day. Only a nine-minute late covered by a permission
  still counts, because the permission covers the event.
- The installment advance is inside the same monthly cap as the regular advance, and the cap measures both kinds
  together. The 100% exception stays regular-only, and the advance screen says «سلفة مقسطة — تخضع للحد المسجل للسلفة».
- The leaver's last month is read from that month's payroll run, never from cash typed into the clearance sheet.
- The carry check runs for a paid item too, so an action entered after a reopen can no longer make its difference
  vanish from the next month.
- The vendor logo is gone from the sidebar and the footer, and the desktop icon and favicon are the hotel logo.
- A test proves no route or module can put a closed month back, and the monthly attendance register import is recorded
  in the open items with the owner's letter key: a blank day is a working day, and the five letters are the exceptions.
- Written by Instinct; CI to confirm, not acceptance.

## Batch eighteen on 7d3a1f50: the Excel payslip refuses what the printed one refuses (10 Dec 2026)

- The payslip workbook now answers the same two refusals as the PDF, with the same sentences in the page's language:
  a net its own lines do not reach, and an installment schedule more than a pound away from the advance deducted.
- A month prints only through a filter that refuses anything which is not a stored month, so a money figure can never
  come out as a bare number where a month belongs. The certificate's source month prints through the same rule.
- A payroll simulation row whose absence days do not fit the month says «غير ممكن: القيمة خارج نطاق أيام الشهر»
  instead of the general sentence.
- The certificate's passport and national-ID refusals now read the same in Arabic, English and Chinese.
- «من أصل» on the punch-review screen is a connector with its own style, and the settings language picker keeps its
  place inside its row.
- The CI concurrency group goes back to the branch: with the commit sha in it, no run started for the newest head.
  The job-level groups keep the sha, and one push at a time is the rule.
- Written by Instinct; CI to confirm, not acceptance.

## Batch seventeen on e16c561: the payslip prints the installment it is paying, and refuses when its lines do not reach the net (10 Dec 2026)

- The advance deduction on a payslip carries the plan it is paying: «خصم السلف (قسط 1 من 3 — 500 من 1,500)». With no linked
  schedule, or with two advances in one month, the deduction line prints alone.
- A payslip whose printed lines are further from the stored net than half a pound per printed line does not print: the
  screen says the record needs recomputing, in the page's language. A difference inside that allowance still prints its
  «فرق التقريب» line.
- A payslip whose linked installment schedule is more than a pound away from the advance deducted does not print either.
- Absence is recorded in whole days only: a fractional figure is refused with its own sentence, naming the figure typed.
  Rows that already hold a fraction stay as they are.
- The per-day detail note under the payslip panels now carries the divisor each day was priced with and the note's own
  result, so the arithmetic on the sheet reaches the figure beside it, and it prints as one left-to-right run inside the
  Arabic line.
- The Arabic amount in words puts every number ending in 01 on the accusative singular: 7,401 reads «سبعة آلاف وأربعمائة
  وواحد جنيهًا لا غير». Two keeps its dual, and 6,391 is unchanged.
- The payroll register measures each cell in the font it is drawn in, gives the department its own column in the Excel
  sheet, and titles the lateness column «تأخير / انصراف» inside a «الخصومات» block.
- The salary certificate's review page prints the source month in the page's language and translates «مصدر الراتب» with
  its value.
- A payroll refusal and the missing-employee alert name the employee in the page's language, the Latin spelling on the
  English and Chinese pages.
- The startup-failure messages and the general unexpected-error sentence say «مسؤول التشغيل» / "the operations
  administrator". The backup-restore sentence the owner approved keeps his wording.
- The language picker keeps its own row above the page instead of floating over the first line of content.
- The five tests CI reported red on c312aa64 are fixed, and the CI concurrency group now carries the commit sha so a new
  push no longer cancels the run before it.
- Written by Instinct; CI to confirm, not acceptance.

## Batch sixteen on 07df69c: a deletion travels, and a record main deleted can be brought back on purpose (9 Dec 2026)

- A record deleted on the main device now disappears from the other devices at the next sync, and the device remembers
  the deletion so a stale row cannot rebuild it.
- A deletion made on a secondary device still does not reach the main device: the push is refused and the record stays
  on main.
- When a device edited a record main had deleted, the conflict screen offers the decision again: accepting the device's
  value brings the record back from the copy the device sent and writes the edit on top, recorded in the change log. If
  the device sent no copy, the button is closed and the row says why.
- A device now knows the name of its employee's branch; the branch's internal number is still never sent.
- The sync status screen lists the rows it could not use, and the reason is still printed as a code (noted as a gap, not
  fixed here).
- Written by Instinct; CI to confirm, not acceptance.

## Batch fifteen on f834e50: every refusal says which check refused, and the expiry pass marks instead of deducting (9 Dec 2026)

- A screen that refuses now names the rule that refused, in the owner's words: the leave policy editor, the manual
  opening review, the overtime day screen, the late-year block, the department file pages, the carry-expiry review, the
  payslip receipt and the month preview. The address carries a short code, never a sentence, and a refusal with no
  sentence of its own shows the screen's general wording while its raw text goes to the log.
- The automatic expiry pass no longer deducts a day: it marks a grant as due for exclusion and writes the day it became
  due. The carry-expiry screen shows «مستحقة الاستبعاد من <date>», and the exclusion is recorded only by the reviewed
  confirmation. Every balance, payslip and report reads the ledger as it is.
- A screen opened while the expiry pass is running waits up to ten seconds for it, then prints no number at all and says
  «جارٍ تجهيز الأرصدة، أعد تحميل الصفحة.». A failed pass and a grant waiting for HR are now two different sentences.
- A fresh database holds no data row written by the migrations: the schedule export counter and the automatic pass's
  identity are created the first time each is used.
- Every screen sentence has an English and a Chinese entry, and the build now fails if one is missing or if an English or
  Chinese page renders an Arabic word.
- Stored audit actions and sync conflict codes show as names in the page's language, and the sync status screen lists the
  values main overwrote on this device with both values and the time.
- Written by Instinct; CI to confirm, not acceptance.

## Batch fourteen on 5ec4b80: sync stops wedging on one bad row, and a deletion still does not travel (9 Dec 2026)

- A row the device's database refuses no longer stops sync: it is isolated, recorded as a pending conflict, and the page continues. Skipped rows are counted and listed on the sync status screen and need a manual re-push.
- A manager screen lists the sync conflicts with their reason, and a device that has never pulled gets the current state first.
- A deletion still does not travel through sync: a row deleted on one device stays on the other. Written into the guide as a limitation that has to be built before a second device is paired.
- A new leave deduction larger than the available days needs HR's explicit approval and names both numbers; a reversal or an adjustment never asks.
- The installer keeps a failed step's own reason and still says what to check for a wrong database password.
- Written by Instinct; CI to confirm, not acceptance.

## Batch thirteen on a357b30: the program refuses a database that is behind, and a stale salary notice is refused by name (9 Dec 2026)

- The launcher compares the database revision with the program's own and does not start when they differ: it prints one sentence saying the database needs an upgrade and to run `setup.ps1`, with its own sentences for a database that is not set up and one that cannot be reached.
- A salary notice dated older than the last applied salary change is refused, naming the last effective date; a reviewed correction on the payroll screen is the route for an old date.
- A device that loses a conflicting edit gets main's value on the next pull, and the conflict row stays on the decision screen.
- An opening basis before the window is clipped rather than refused, and a missing register day names the opening date it needs.
- The three-source review asks for a decision on every listed day; the installer never writes an empty sync role and prints the `.env` it wrote.
- Written by Instinct; CI to confirm, not acceptance.

## Batch twelve: a reformatted device cannot pair until the main device revokes it (9 Dec 2026)

- The install guide now carries the four steps a wiped laptop needs, in the order that was verified step by step: revoke the old device on the main device, let the second device stop at its pending fingerprint, approve on the re-pairing page, then finish on the device. Before this, the only description lived in a code comment, so a reformatted laptop could only keep retrying and read a generic refusal.
- The user guide carries the same four steps in Arabic.
- The main device's key fingerprint is now written as a step before the second device pairs: the fingerprint command, the `--key-fingerprint` flag without which pairing is refused, and the one-file certificate failure. The guide also says the network port serves six sync routes and not the application.
- Written by Instinct; CI to confirm, not acceptance.

## Batch eleven on 225b2b6: the 45-day category returns, a half pound counts as settled, and the installer owns the migrations (9 Dec 2026)

- The 45-day annual category for persons with disabilities is back as its own category under law 14/2025: it replaces the tier rather than adding to it, and it needs no year of service. The seven days for hazardous work stay a manual decision and show a notice.
- A payment within half a pound of the stored net settles the item, and the difference is recorded with its direction.
- The salary certificate's review section is titled «بيان الراتب», a passport is accepted with «رقم جواز السفر», and the amount in words no longer repeats the currency inside the parenthesis.
- The printed register carries «تاريخ الصرف» and the workbook's notes in three languages; the advances and staff-actions totals are the sums of the printed lines.
- A fingerprint code of «007» and «7» now meet as one employee.
- A fresh install is empty by measurement: no business rows, eight departments, one administrator. Database updates are applied by the installer, not at startup, and the install guide says so.
- Written by Instinct; CI to confirm, not acceptance.

## Batch ten: the older open items now say which rule replaced them (9 Dec 2026)

- Six open-item bullets that still stated a rule the 2ada13d batch changed now carry a dated line under them: the advance difference as an approved reward, the ten-year tier counting previous service, the 45-day and seven-day entitlements, the certificate's source, the previous-service field, and the register's rounding-gap column. No line was removed.
- The 8 December list of decisions the code did not carry says at its head that three of its bullets were built and then changed, so the list is not all still outstanding.
- Where the old text still called the rounding gap a column, the line now names it a line inside its group.
- Three items in the decisions notebook carry the same dated line.
- The user guide and the business rules guide needed no change: their lines already state the current rule.
- Written by Instinct; CI to confirm, not acceptance.

## Batch nine on 2ada13d: the reviewer's eight defects, four settled decisions, and money that goes back to the advance (9 Dec 2026)

- The salary certificate prints the salary in force on the first day of the month it is issued in, from the same history snapshot payroll and the clearance prefill read, so a raise effective on 1 December is no longer ignored; an inconsistent history refuses the certificate instead of printing a stale figure. Its words are built from the figure that is printed, and the form compares the whole pounds it prints.
- The 45-day disability entitlement and the seven days for hazardous or remote work are removed: the year carries the tier alone, 15, 21 or 30, and the two recorded facts change nothing.
- The ten years that open the 30-day tier are the hotel's own completed years; service elsewhere enters through the insurance years only.
- A reversed advance installment is never due, and a reopen now releases the run's installments back to `scheduled`, so a reopened run collects them again when it closes. Migration `0133_release_reopened` releases the rows an old reopen stranded, matched by the reference the reopen wrote.
- A difference in the advance deduction after approval goes back onto the advance's own balance instead of becoming an approved reward: the month's installment records what the payroll deducted, the balance falls, and coming installments are reduced, with a row that falls to nothing cancelled. A difference bigger than the whole balance waits as a draft reward for HR's approval.
- The register prints the rounding gap as a line inside the group it belongs to, the way the payslip does, so the same month prints the same deductions total on both. A cell that prints zero pounds prints the dash whether it stores zero or 0.40, the net column prints 0, and the actual pay date ignores a superseded payment.
- A payslip whose net stopped at zero with money carried forward prints no rounding-gap line.
- A fingerprint more than twelve hours after a shift start belongs to the started shift, with a two-hour margin: fourteen hours after the start, twelve before it.
- The four review findings on the previous commit are fixed too: the clearance prefill asks for a scheduled installment only, the new certificate refusal has its English and Chinese, the advance form excludes a reversed installment, and the Arabic and English currency words follow the counted noun and the printed figure.
- Written by Instinct; CI to confirm, not acceptance.

## Batch eight on 77967f0: a payment is a whole number of pounds (8 Dec 2026)

- A recorded payroll payment must be a whole number of pounds. `add_payroll_payment` refuses a fractional amount before any arithmetic, and `correct_payroll_payment` refuses a fractional correction the same way, with one catalogue sentence «الدفعة لازم تكون جنيه صحيح.» in Arabic, English and Chinese. The run route and the correction route show it as a readable banner, and the payslip receipt route shows it on its own page and records nothing.
- The receipt route can meet a row stored before this rule whose net still carries piastres. It shows the same sentence rather than rounding, because rounding would change money actually paid.
- Every path that writes a payroll payment goes through those two functions: there is no delete or void path, and no script, migration or AI path writes payroll payments.
- Written by Instinct; CI to confirm, not acceptance.

## Batch seven on 38dae5: the carried row reads in the page language, and a zero net prints a figure (8 Dec 2026)

- The row payroll writes into the staff-actions table when an advance difference is carried used to carry an English title and reason, so HR saw an English line inside an Arabic-first table. Both are now catalogue entries in Arabic, English and Chinese, the phrase is an exact catalogue key, and the month the difference came from prints beside the title from the row's retroactive month. The reason cell is its own element so the sentence translates like the title, and the audit row keeps the amounts and both runs.
- A zero net now prints `0` in the register instead of a dash: the net is the sheet's most important figure, and a dash there reads as "nothing" rather than "nothing due". The «فرق التقريب» column keeps its dash, and the Excel copy keeps plain numbers.
- Written by Instinct; CI to confirm, not acceptance.

## Batch six on 4502c8b: the carry is money, an installment moves whole, and the month still closes (8 Dec 2026)

- An item that already holds a payment now keeps the month's whole charge. Its net never prints below the amount already paid, the part the payment could not take sits on the item's carried amount, and the next month's item picks it up once as its own «خصم مرحّل من الشهر السابق» line, so nothing is deducted twice and nothing disappears when a month is skipped. The month approves and closes as usual; the audit row names the employee, the payment, the remainder, the part that came off the pay and the part carried.
- An advance installment is never split. When the unpaid remainder cannot collect it whole it moves to the next month whole through `_move_installments_forward`, stays scheduled and is not recorded as applied.
- The close refuses for one reason only: a carry that cannot be recorded, because the next month already holds an applied installment of the same advance. The sentence is now «تعذر إغلاق المسير. خصم السلفة محتاج تسوية قبل القفل.» in all three languages, superseding the wording of 91fbd4a.
- A difference between the advance the item holds and the month's scheduled installments becomes money in the next month rather than an audit line: an approved reward when the employee paid over, or a draft deduction waiting for HR's approval when money is still owed. The entry carries the month it came from as its retroactive month.
- A sanction carried out of an earlier month is marked applied when the collecting month closes, once the two months together have deducted the whole amount, with an audit row naming the employee, the amount and the run that collected it.
- The refresh docstring states the decided rule instead of an open question, and the AI payroll executor fixture records the reviewed figures the way the run screen does. No guard was widened and no other behaviour changed.
- Written by Instinct; CI to confirm, not acceptance.

## Batch five on 8733cba: a zero prints as a dash in the register, and a paid item never reads as deducted (8 Dec 2026)

- The register's «فرق التقريب» column and its net column now print through the same rule as every other money column, so a zero shows the muted dash instead of `0`. The Excel copy keeps plain numbers because it is read and summed.
- The close refusal for a changed advance deduction no longer tells HR to reopen the run. The run is approved at that moment and only a closed run can be reopened, so the sentence now says the deduction or the entry's effect changed after the run was prepared and needs a settlement before closing, in Arabic, English and Chinese.
- An approved entry on an item that already carries a payment is linked and evaluated instead of being skipped. The item takes the amount off its unpaid remainder, or an audit row names the employee, the amount and the entry ids and leaves the entry unapplied. The close marks an entry applied only when the item's figures actually absorbed it, and names the ones that were not, so the record never says an amount moved when it did not.
- The register-flow fixtures clear the monthly overtime line these tests never meant to exercise, because the monthly overtime gate refuses hours with no recorded attendance surplus.
- Written by Instinct; CI to confirm, not acceptance.

## Batch four on 0c65975: the payslip's missing Chinese lines, one print order, a rounding-gap column, and whole-pound dues (8 Dec 2026)

- The carried line and the leave-cash line were the two rows on the bilingual payslip with Arabic only. Both now print their Chinese line, and a test walks every Arabic label in `app/payslip.py` so a new row without one fails the suite.
- The payslip's Excel sheet printed its lines in a different order from the PDF. Both now print the carried line, then the net, then the leave cash.
- The register prints a «فرق التقريب» column when a row needs it, the way the leave-cash column appears only when it has a value. Whole-pound printing moves a row's lines by a pound or two, so a row of 6,000.40 basic plus 100.30 attendance prints 6,000 and 100 and totals 6,100 against a stored net of 6,101; the row now reads across: earnings minus deductions plus the gap equals the printed net. The row totals and the totals beneath them are the sums of the printed cells, so no column stands above its own lines. Reviewer3's case is a test.
- Every clearance amount payable is stored in whole pounds, and the clearance's dues equal the payroll net it is checked against exactly rather than after printing. The two assertions that compared printed values are now plain equality.
- No migration rounds a payroll net that is already recorded. Closed months stay exactly as they were recorded, which is the owner's decision relayed on 8 Dec 2026, and whole pounds apply to new runs from here on. This is the rule the printed pages already followed, now applied where the amount is stored.
- Written by Instinct; CI to confirm, not acceptance.

## Batch three on 1159463: reviewer3's two MEDIUM and four LOW (local until the owner's go-ahead, 8 Dec 2026)

- MEDIUM 1, the export refusal, corrected on the owner's behalf. Exporting a backup now copies every key record the restore path tries and refuses only when the backup folder holds no record at all (`key_file_missing`). A current key that does not open the archive no longer stops the export: the preserved records travel with it, one of them is what opens an archive written before the data key changed, and the page says in all three languages that the archive was made with an older key and may need the older passphrase. The refusal had taken away the only copy that survives a lost machine. The pin `test_export_refuses_when_the_current_key_does_not_open_the_archive` was replaced by `test_export_copies_every_key_record_when_the_current_key_does_not_open_the_archive`, and `test_the_export_page_says_when_the_archive_was_made_with_an_older_key` covers the notice.
- MEDIUM 2: the installer sets `UsePreviousAppDir=no`, and `docs/WINDOWS_INSTALL.md` says a machine with an older copy must have it uninstalled first, that `C:\HotelHR` data and backups stay in place, and that moving from a per-user install to an administrator install over an existing installation needs that uninstall.
- LOW 1: `EncryptionRecordError` is caught before `ValueError` in the export route and has its own code and its own sentence in three languages, so a damaged encryption record no longer reads as a generic export failure.
- LOW 3: the run screen calls `refresh_payroll_figures` once; it records the figures it saves by itself, so a page view is one recompute and not three.
- LOW 4: the re-entry guard is a `contextvars.ContextVar` instead of a module global, so two requests in the same process cannot make each other skip the record.
- LOW 5: an approval that finds no review record writes an audit line naming that the comparison was skipped, instead of skipping it silently.
- The five migration pins that still named `0127_absence_days_manual` now read the head from one place, `tests/migration_head.py`, and `tests/test_migration_logging.py` fails when a file in `alembic/versions/` is not reachable from that head or a `down_revision` names a migration that does not exist. Adding `0128_review_figures` had left all five asserting the old head, and nothing said so until the suite ran on a live database (decided on the owner's behalf, 8 Dec 2026). The `0128_review_figures` downgrade is exercised by the chain roundtrip test, which walks down through it to `0080_restore_epoch_rebind` and back up.
- LOW 2 and LOW 6 are untouched: both are Mo's decisions and go to him in the morning.
- Written by Instinct; CI to confirm, not acceptance.

## Batch two on 7d59c54: downgrades refuse by name, the way back is a restore, and 42 failure messages speak all three languages (8 Dec 2026)

- Migration downgrades below `0063` now refuse by name instead of pretending. 27 early revisions carried a bare `pass` downgrade, so `alembic downgrade` reported success and changed nothing; each now raises `NotImplementedError` naming its own revision and pointing at the backup taken before it. Decision (8 Dec 2026): this is a single-laptop desktop application, no downgrade runs in normal operation, and the supported way back is restoring a backup, which is already an approved and tested route; writing 27 untested downgrades would ship code that claims to work without proof. A static test holds the rule so a bare `pass` cannot return.
- The documentation says that plainly: `docs/WINDOWS_INSTALL.md` has an "Upgrades, and going back" section, and the user guide's backup chapter states in Arabic that upgrading is supported, that going back to a migration older than `0063` is not, and that the route back is restoring a previous backup rather than a rollback step on the database.
- 42 failure messages that reached an English or Chinese screen in Arabic now have both translations: `app/ai_agent.py` 21, `app/ai_gateway.py` 11, `app/payroll_allowances.py` 8, `app/bilingual_reports.py` 1, `app/forms_receipt.py` 1. The Arabic is unchanged. These are the whole measured gap out of 170 Arabic failure messages raised in `app/`; the messages in `app/main.py` and every permission sentence were already covered. A new test in `tests/test_i18n_template_language_purity.py` walks every Arabic raise in `app/` and fails when one has no clean English or Chinese entry.
- M4, corrected. Decision 11 now compares the approval with the figures the reviewer actually saw, recorded when they were saved for the run screen (new table `payroll_review_figures`, migration `0128_review_figures`), instead of a snapshot taken at approval. Both snapshots taken at approval were wrong: after the entry linking it already carried the late reward (reviewer3 M4 on `438ce82`), and before it the linking's own recompute read as a change and refused approvals that should pass (CI run 47952364360 on `7d59c54`). The screen's figures are computed with the entries approved so far linked and then rolled back, so the linking itself still happens at approval, as Mo decided on 28 Nov 2026 10:46:41, and an item holding a payment is never touched early. The refusal now fires on a real difference only: an entry that arrived after the reviewer's screen. The run screen itself links the entries approved so far and records the figures it shows, so a reviewer who refreshed after a late entry approves without a refusal, and a run with no record at all (built by a service call, or created before the record existed) records the figures it approves and is not refused, which is the one case left unprotected and is written down in the code. No expectation of `test_overtime_day_award.py`, `test_payroll_routes.py` or `tests/test_decision_11_figures_changed.py` was changed.
- Written by Instinct; CI to confirm, not acceptance.

## Batch 2 on 438ce82: the backup defects, the money items, everything under C:\HotelHR, and the test pins (all local until the go-ahead, 8 Dec 2026)

- Export and cleanup (reviewer3's two medium defects). The export folder used to be able to receive the current key file only, so a folder could hold a key that opens nothing: `_recovery_key_files()` now lists the canonical record and every `prev-*` record, both the export and the recovery-key listing read that one helper, and the export refuses with its own sentence when `encrypted_archive_accepts_key(load_data_key(db), archive)` is false. Deletion counted rows, not files: `_existing_success_runs()` counts files that still exist, and a deletion that would take the newest file present - including a pre-restore snapshot - is refused with its own sentence. Mo's added sentence stays in the refusal: the older backups are still in the folder and can be restored from there.
- M4: approval snapshots every item before `refresh_draft_run_entries` links a late reward, sanction or advance, so the "figures changed since the review" refusal can fire again. M5: the absence days are re-read from the register's current weights for a draft or reopened run, and a figure HR typed is pinned by `absence_days_manual` (migration `0127_absence_days_manual`), the same way `lateness_manual` protects a typed lateness. M9: `set_passphrase` loads the record strictly, so a damaged record no longer silently replaces the data key. M13: the silent install writes the same seven-line production env and refuses a missing `session_secret`; the install job now runs that branch and asserts `APP_ENV=production`.
- M1/H1 and M3: the payslip's words follow the printed net in the PDF and the sheet, and every printed money cell in the register is the whole-pound figure with totals that are the sums of those printed cells. L6: `employee_debts._money` uses `payroll_math.money`. L19: `set_weight` no longer commits inside the service; the route owns the transaction.
- Everything the program writes lives under `C:\HotelHR` (Mo, 22 Nov 2026 19:27, relayed 8 Dec 2026). Backups default to `C:\HotelHR\backups` with a visible fallback warning when that folder cannot be written; the installer installs to `C:\HotelHR\program` with `PrivilegesRequired=admin` and creates the backups folder; the program reports the PostgreSQL data directory it actually uses and warns, without blocking startup, when it is outside `C:\HotelHR`. `docs/WINDOWS_INSTALL.md` says the three folders and that PostgreSQL's data directory must be set to `C:\HotelHR\pgdata` at install time.
- The setup wizard now offers Arabic through Inno Setup's official translation (6.5.0+; the runner image carries 6.7.1), and `setup.ps1` stops with a sentence instead of a Windows access-denied error when it runs from inside `C:\HotelHR` without elevation.
- Test repairs, not product changes: five migration pins named `0125_item_overtime_divisor` as the head, so the chain test never walked `0126_backup_deleted_status` and its downgrade was never run; they now name the head and assert the whole new tail. The two default-folder backup tests assumed the machine has no PostgreSQL tools and passed on CI only by accident; each is now two tests, one success with the tools stubbed and one failure with the tool lookup raising.
- Written by Instinct; CI to confirm, not acceptance.

## Docs for ui-overhaul 6e07515 to 438ce82 (8 December 2026)

Read in the diffs of 8d97347, 7c624b9, 7aa6853, b5bb796, 12deab8, 1d60cb5, ae07ece, c7e9fae, de28301, 5371f7f, 6edf429, d1ce0c2, 4c9c19a, f46a910, 7e70aa6, 48f6c8d, 8f41757, bf06ad7, e7734a4 and 438ce82; pytest and CI were not run for this entry.

- 8d97347 (Mo «موافق» 7 December 2026 11:30:46; printed-money items 1, 2, 3 partial, 8 and pack fixes 1-5): the payroll register prints whole pounds in the PDF and the Excel file, and every printed total is the sum of the printed lines above it; the payslip prints the stored net_pay, the amount actually paid, in both the PDF and the Excel copy; the monthly report's totals are the sum of the printed lines; the custom report's cell text is 7.0pt with 7.8 leading; the HR workbook prints names, job titles and departments in the sheet's own language; the comprehensive and monthly workbooks print the department in the sheet's language; the Excel hire date prints DD/MM/YYYY like the PDF and the name no longer rides over the employee code; the monthly Excel chart titles and sheet title follow the file's language; the work-start receipt is unchanged because it was already consistent across the three languages.
- 7c624b9: the register's summary panel and its total row print the same figures.
- 7aa6853 (Mo's clearance and payroll-report decisions): the clearance sheet prints whole pounds while the stored form keeps the piastres that were typed; before a sheet prints with a written amount that differs from the computed dues, the page shows the written amount, the computed dues and the difference in that order in the page's own language, and the print is two steps, the second carrying a confirmation button, with the confirming user recorded in the audit and never printed on the sheet; negative computed dues cannot print at all; the payroll report carries its own warning above the figures that it counts draft payslip lists or attendance that was never approved, in the preview, the PDF and the Excel file.
- b5bb796: the clearance screen prints its computed figure in whole pounds like the warning, and the two stacked warnings are one.
- 12deab8: the custom report's name column is 33mm and its department column 22mm, dash-only columns 15mm, cell text 7pt with 7.5pt headers, and its totals are the sum of the printed cells.
- 1d60cb5 (the clips the 287-page pack reported, and the review of the same pages): the custom report's Excel detail columns take their width from the header text capped at 64 characters with a wrapping header, titles and long notes print whole across the sheet, the register's employee column wraps at 46 units with a taller row instead of running into the salary column, the custom report's Excel money follows the whole-pound rule (superseding batch 48 item T on that column), report titles use the middot separator in all three languages, and a single merged group prints no group row. Two guide lines were corrected to match: the register's employee column wraps at 46 units rather than widening to the longest cell, and the custom report's sizes are stated for the printed page while the Excel copy sizes its columns from the header text.
- ae07ece (Mo's answers to five review items, 7 December 2026): an empty translated field no longer blocks a printout — the salary certificate's Latin name is optional and the English sheet prints the Arabic name in its place once, the clearance Chinese panel falls back to the English job title and never to Arabic, and the experience certificate falls back Arabic then Latin for the name and English, then stored, then Chinese for the title, still refusing only when the employee has no name at all; the employee card prints past one page with the hotel name and page x of y on the second page instead of refusing; the register and the payroll report print the net before the carry with the carry column beside it, so a carried row prints a negative net, superseding the 6 December rule; western digits are pinned from the printed pages; and the Excel-only attendance flag belongs to the HR manager and the HR assistant, not finance. The guide's card item is corrected once more by c7e9fae: one page always, with the change log cut and the approved sentence under it.
- c7e9fae (Mo's «صفحه واحده» for the card): the employee card is one page always, and the change log is what gives way — up to eight rows, stepping down to six, five, four, three, two, one and zero until the page fits, with the approved sentence «آخر N تغييرات فقط. السجل الكامل في النظام.» naming the rows printed, in the PDF and the Excel card. This supersedes the ae07ece reading that let a long log push the card onto a second page.
- de28301: thirteen note cells on the monthly Excel chart sheets are merged and wrapped so each note prints whole; one deviation from the instruction, measured and recorded in the commit: the merge stops one column short of the chart because the chart object is drawn over the note's last column.
- 5371f7f (reviewer3's five findings on de28301): the card's change-log ladder stops at one row and never at zero, the approved sentence is inflected for the count printed (Arabic and English; Chinese keeps the count), the test asserts at least one row, the Excel card prints the count the PDF settled on, and a caller's row height for a chart note is a floor so a longer note grows its row instead of clipping.
- 6edf429: two payroll refusals carry their own reason code and facts instead of the generic «attendance not approved or the month already exists» — a daily-hours change effective inside the month, and absence days beyond the month's days, the second refused before it is stored.
- d1ce0c2: the overtime divisor is stored on the payroll item (a new column and migration) and no longer follows the live department; lateness keeps the employee's own daily hours, with a comment naming Mo's answer so it is not «fixed» later.
- 4c9c19a (Mo's picks): the register takes variant A — the summary panel and the note under the table are gone, a column that is zero for every employee stays off the page including the deduction total and the carry, and the employee cell prints the name then the code and department as two paragraphs; the payslip prints «فرق التقريب» only for a rounding-sized gap, as an earning or a deduction, with the net left as the stored paid amount; the two approved refusal sentences are built in Python so each page carries one language.
- f46a910, 7e70aa6, 48f6c8d (tests and pins only): the mid-month refusal pin expects its own reason code with the employee code and date, a route-level test reads the approved sentence on the page in all three languages, and variant A is pinned — the all-zero columns, the deduction total and the carry coming back when a row needs them, and the employee cell printing the name above the code and department. No wording, figure or rule changed.
- 8f41757 (Mo, 7 December 2026): there is no always-connected external drive — backups go to a folder on the machine's own disk, an unconfigured install uses the default folder «M.Y. Business Hotel Backups» under the user's local application data, the page prints the target, the free space, the count and the total size and warns below 5 GB (that threshold is the implementer's pick, one constant), an export copies a chosen archive with the key file into one dated folder and is refused when encryption is on and the key file is missing, nothing is deleted automatically and a deletion needs the exact file name with the newest verified backup protected and the row kept as «محذوفة», the 3-day notice also leaves through Telegram at every start behind a 20-hour floor, and the dashboard now says the default folder will be used instead of asking for a drive.
- bf06ad7, e7734a4: the delete form sits on one line, the missing-key warning shows only where encryption is on, and the red line reads «التشفير إلزامي: لن يتم إنشاء أي نسخة احتياطية قبل تعيين كلمة سر التشفير.» in all three languages.
- 438ce82: the English and Chinese registers print their own title in the footer instead of the Arabic one, and the payslip sheet's net cell carries the printed whole-pound figure so the sheet, the words and Remaining agree with the page.

Docs in this batch: USER_GUIDE adds the register to the whole-pound rule with the printed-total and stored-net rules and the 333 / 333 / 334 installments, adds the clearance print rules and the approved three-figure sentence, names the custom report's 33mm, 22mm and 7pt, and adds the payroll report's warning line. docs/OPEN_ITEMS.md closes the two questions Mo answered, with the decision and its source. The notebook records the decision, its source message and what was read. No reconciliation line was added to the register: the difference was in display data, not in the program, and every row matches after the fix.

## Docs for ui-overhaul 0821719 to 6e07515 (7 December 2026)

Read in the diffs of 2a4dc0a, 86455fa, b163073, 019852c, 9bfdb22, 1aa59b1, f18628b, 88c80d2, ad97933, 7275c54, 572b5a3, ff92186, cb98e37, ed2e2ca, 4e19a97, d25583d and 6e07515; pytest and CI were not run for this entry. The four CI groups were green on 6e07515 (Python on Linux and Windows, PostgreSQL, Extra, the installer), confirmed on 7 December 2026.

- 2a4dc0a (Batch 48, items P, Q, R, S, T, U, V, Y, Z1-Z4): the dashboard red banner prints Mo's own sentence «آخر نسخة احتياطية ناجحة منذ N أيام.» and the generic refusal sentence leaves the backup page (P); the report preview builds in the page language (Q); the one-sheet refusal sentence goes through the page translator (R); the application title reads M.Y. Business Hotel in every language (S); a money column carries two decimals and every other numeric column the general format in the register and the reports (T); the 500 page declares its language and direction (U); the refusal label on the one-sheet print page is translated (Y); a partial-month detail is translated and its raw-date crash fixed forward (Z1); the clearance Chinese panel prints a neutral dash (Z2); the Telegram day count agrees with its Arabic number (Z3); signing out deletes the language cookie (Z4).
- 86455fa, b163073, 019852c, 9bfdb22, 1aa59b1, f18628b (Batch 50 Tier 1, items 3, 4, 8, 9, 10, 11, AB): every printed page carries the hotel, the sheet title, the period and page x of y (3); the register measures its figures instead of sharing the width evenly, so a figure never breaks across two lines (4); the Excel register no longer forces one page tall and prints A4 landscape over as many pages as the staff need (8, AB); a payslip row is measured inside its cell padding (9); an Arabic paragraph moves whole to the next page (9); the clearance Word download and the money check on the one-sheet print (10, 11).
- 88c80d2, ad97933, 7275c54, 572b5a3, ff92186, cb98e37 (Batch 50 Tier 2, items 12-18): the employee card is refused when it would spill instead of printing a cut page (12); the certificate is measured by the layout it prints, and only for the sheets that print (13); every workbook sheet gets the logo, A4 and title rows, and the hotel name is printed as text beside the logo (14); the HR report PDF measures its columns from its cells so nothing splits inside a word (15); the form header carries the hotel name once, the end-of-service reason is marked X on screen as on paper, and a table wider than the sheet counts as not fitting (16); a change-log field uses the app's field vocabulary in the sheet's language (17); a full test run gets a fresh database through scripts/run_full_suite.sh, and docs/TESTING.md records the hang and the shared database it leaves in place (18).
- ed2e2ca, 4e19a97, d25583d, 6e07515 (Batch 50 follow-ups): all four PDF builds go through build_document, which answers a report reportlab cannot lay out with the approved refusal instead of a 500; the report table is proven to sit inside the A4 landscape frame; the custom report's cell text size is one named line, still 7.5pt, ready for Mo's choice; a paragraph taller than a page is refused, and the splitting test records the approved behaviour.

Docs in this batch: USER_GUIDE corrects three statements it carried (the backup banner, the register's one landscape page, and the scope of the whole-pound rule) and adds the page footers, the preview language, the translated refusal, the language cookie, the employee card's one page, the report column widths, the custom report's columns and the leave-type translation marker. The payroll register PDF's own money format is deliberately not described: Mo's answer on the register question is still open. docs/OPEN_ITEMS.md carries the two open questions, and the notebook records the correction and what was read.

## Docs for ui-overhaul 3e8ac05 to 0821719 (5-7 December 2026)

Read in code on 3e8ac05; pytest and CI were not run for this entry. Do not read any item below as green until CI finishes on 0821719.

- 0821719 (reviewer batch, no decided rule or wording changed): the app's own 500 page in the interface language with a reference id in the log and no exception text; days since the last successful backup always shown on the dashboard and the backup page, red past Mo's 3 days; a 20-minute idle timeout with the 8-hour absolute maximum unchanged; the attendance upload's own 5 MB limit reported in the refusal; the Excel payslip printing paid and remaining the PDF's way; A4 for every PDF and Excel export, landscape where the width needs it; the logo beside the hotel name on the payslip and the register; a wider Arabic payslip label column; Latin names and the page's department name in EN and ZH reports; the English and Chinese job titles stored on create; one spelling of the hotel name and dd/mm/yyyy with thousands separators and whole hours in the printed reports. Read in the diffs; CI still running when this was written.
- scripts/pack_builder/ (tooling only, no app code and no tests): the generator that rebuilds the synthetic demo database and renders the printed-forms pack PDF from a given head, with its README and rebuild order. The demo password and the session secret come from `PACK_DEMO_PASSWORD` and `PACK_SESSION_SECRET`; no credential is stored in the repo.

- 68b49b8, 473aff6, 2f35636 (Mo 6 Dec 2026 18:30:53 «3»; sentences 19:12:19 «تمام»): a payroll report over a partial month is refused, the page names the months that must be whole, both exports answer 400, attendance columns still cut to the chosen days; the payroll report opens on the last complete month (this month = last complete month, last 3 months = the three ending with it) and the page shows the payroll period as last month.
- 55c118e, 54c740d, fd520c4, de2a96b, 8015684, d64ac35 (Mo 6 Dec 2026 22:17:28 items 1-4 and 22:19:02 items 6-7): the all-modules workbook is built for the chosen period with the payroll item as its whole month and a Period column; the comparison is the whole calendar months immediately before; one deductions basis with advances inside the total, every printed row tying to its printed net, nothing rounded twice; whole pounds in every printed table, the salary certificate, the employee card and the advance form, and the last installment absorbs the rounding; the prorated base prints «الأساسي بعد التناسب».
- 2cdefa4, deb9d3e, 99c9ada (Mo 6 Dec 2026 18:46:40 «موافق» for the 17 sentences): the department export names the employee and the missing evidence and links the screen that records it; the three balance files are the HR manager's alone; a one-sheet form needing a second page is refused and names the field; the payslip never prints a negative net; a refused staff action names the field; the blockers link the department files screen; dead lateness code removed.
- 49defed, 05cf3d4, 62b77fb, 82dce5e, a602fa1, 66b4aa0, 07a824a, 9d20838, 9d9a8ff, a1a78ec, c5f106d (no new decision): the payslip prints when nothing is paid yet and its remaining ties to its net; every library card exports with its resolved dates; an inverted range shows the date message; one casing for the hotel name; the logo sits beside the hotel name in the Word letterheads; the receipt prints the Latin name in Chinese; one language picker on login, settings, password recovery and the error page; a one-sheet form that cannot fit is refused on the page (advance form 400, clearance print button disabled past 90%); printed installments sum to the principal.
- 40f87e1: CI timing weights for all tracked files, plan-time cap refusals, the Linux job raised to 160 minutes, and a test pinning the expired-session answer. No app change.
- 28e72a8 (no new decision): basic salary 0 refused on create and edit; department-file screens show their own reason; a form POST after the session ended goes to the login page with the reason and back to the same screen (typed values are not kept, API calls keep 401, session rows older than 7 days pruned at sign-in); the backup manifest records the installation id and app version and a restore refuses another installation's archive or one a newer program wrote (archives without the two fields still restore); the payslip receipt label prints in the page language (EN "Employee Receipt Signature", ZH 员工签收签名; both strings already sat in the catalog under the dotted variant "توقيع الموظف بالاستلام: ........" and the fix restored the two bare keys, so no new wording and no new decision); the advance form header prints the hotel name once.
- 82342f3 (Mo 6 Dec 2026: four limits approved 11:33:51 «موافق علي الكل»; the salary cap number settled 14:22:51 «2»): basic salary must be above zero and at most 1,000,000 EGP; one manual leave-balance adjustment at most 60 days either way, refused not trimmed, openings unlimited; a program-vs-fingerprint clock-in or clock-out within 60 seconds is the same event (61 s or more still a mismatch); a three-guard OFF day is approvable when the other two guards cover 24 hours with no gap or overlap (already the behaviour; tests now pin it). History in one line: the proposal he approved at 11:08:43 said 100,000, the confirmation and the code said 1,000,000, and he chose 1,000,000 when asked.
- 590a065: five reds from 82342f3 fixed on the test side (bare-request guard in `_session_ended`, role-matrix pin moved, CI chunk bound 565 s).
- 1802660, 8a755ad, 148fef5 (Mo 5 Dec 2026: sheet names «2» 22:18:52, ledger wording delegated 22:39:02): every sheet of the comprehensive report carries the title block (label and «شامل», period, blank row, header on row 4, logo in A1, rows 1:4 repeated per page); the sheets «أرصدة الإجازات» and «الأقسام» replace the two older names; leave ledger movements print as words (opening, adjustment, «خصم إجازة», «إرجاع إجازة»; Chinese 期初余额, 调整, 休假扣减, 休假冲回); days print without padding zeros, nothing rounded; the employee card's third signature column is 22 wide and the register's employee column fits the longest name; wrapped headers get the height of their lines. 8a755ad and 148fef5 are test-only (the second pins the Cairo month clock in three November tests). Read in the diffs; pytest not run here.
- 61de449 (Mo 5 Dec 2026: advance form «1» 19:36:50, transparent header logo 19:35:49, white paper 19:37:34, cream labels 19:37:16): a printed sheet keeps the direction of its own content (the Arabic and Chinese salary certificate and the experience certificate stay right to left in every UI language; an English-only sheet is left to right); the print button of both certificates follows the UI language; the clearance and receipt Word files are one page each (Arabic block, then Chinese block, one letterhead and logo); payslip, employee card and register workbooks carry the logo in A1; the register prints on one landscape page, the payslip on one portrait page, and the card loses its near-empty second page; the advance form header carries the transparent logo with no plate on explicit white paper. Read in the diffs; pytest not run here.
- 156a0aa, a0c3e1f, d418cb1, 4051262, 0d31aa3 (Mo 5 Dec 2026: rule 15:41:48, language 18:36:15, look 18:15:33 and 18:19:19, declaration blocks 18:46:34): request forms print in English only in the English UI (advance form included); English sheets use "To", "Overtime Request Form" and dates as 05 Dec 2026; clearance and work-start receipt are one sheet with both languages (declaration as one Arabic block then one Chinese block); the department prints from the employee file; the band logo sits on a white plate; a sheet taller than A4 steps down to 90% once; the old two-sheet print page was archived on mohmalat-tmp (39e9f8a); a test pins one box per active leave type. Read in the diffs; printing not run.
- df47e06: the security roster upload reads the month of a system-exported file and refuses a date outside it; a file with no export reference passes with a warning; weekday headers are skipped only in the day column.
- Decision, no code yet (Mo, 5 Dec 2026 18:36:15, «1»): request forms keep the Arabic+Chinese (Arabic and Chinese UI) and English (English UI) language rule of 2 Dec; the one-sheet look is the change. The code at 324f38e still prints Arabic+Chinese in every UI.
- e530409, 683d369: leave, permission and overtime request forms become one sheet with one field set (Arabic label, Chinese beneath, tick boxes), the same in every UI language; new leave form `/forms/leave` (blank, prefilled, or from a draft: balance before and after, return date the day after the last leave day; nothing stored). Chinese strings final in code. The advance form is not reworked yet. Mo's rule: 5 Dec 2026 15:41:48.
- acb6188: the salary certificate prints the Arabic plus Chinese sheet in the Chinese UI as in the Arabic UI; English UI stays English. Mo, 2 Dec 2026 1:05:20.
- b698c0d, 324f38e: the security month sheet follows the exporting UI language (text, tab name, reference, weekday column; label 天数); the roster upload reads Chinese and Arabic and English date and day-name headers and takes the date from the date cell; audit labels for `schedule_security_month_exported` in three languages; the new value is stored as the code `empty_month_sheet_exported`.
Read in the diffs; not run.
- 9338fe9: the security month export refuses a month not written YYYY-MM instead of exporting the current month, and writes an audit row `schedule_security_month_exported` (no Arabic label added in this commit). df9ae8e: the payslip, payroll register and employee card workbooks store typed text as text (`neutralize_formula_cells`), so a name or position starting with a formula character cannot become a live formula. f43c19a: device sync refuses a new or written name, title or department that opens with = + - @ tab CR or LF; untouched old values and the placeholder position are exempt; the full letter-only rules are not applied on that path. abbcc63: the advance form docstring now says the rule is the implementer's instruction, not Mo's. Read in the diffs; not run.
- 8a26b16: `POST /schedules/security-export` returns an empty monthly Security sheet (day 1 to month end, one column per active guard, protected, time or OFF validated, hidden manifest, stores nothing); the returned file uses the existing security roster upload. Route roles: HR, finance and assistant (`require_schedule_access`, Mo 13:04:51 «2»); the commit text saying HR only is mistaken. Mo, 4 Dec 2026 18:20:16 and 18:22:48.
- 993efe1: the experience certificate prints Arabic plus Chinese in every UI language (Mo, 5 Dec 2026 15:12:10). c1469b4: Arabic audit labels «إصدار شهادة خبرة» and «إصدار شهادة راتب» (implementer wording). 578a32d: the advance form prints the Arabic plus Chinese sheet in the English UI too (the implementer's instruction, not a Mo message).
Read in the diffs; not run.
- Decision, no code yet (Mo, 5 Dec 2026 15:41:48, voice note): printed request forms (leave, permission, overtime, advance) become one sheet with one field set, Arabic labels with Chinese beneath, tick boxes for choices; the experience certificate is excluded. No leave request form exists in code at bae17a9; the layout rework waits for the mockup Mo sees first.
- bae17a9: experience certificate screen and print: `/forms/experience-certificate` (review) and `/forms/experience-certificate/issue` (confirm and print), HR and finance write access, six-month gate, periods summed, leaver dated to the last working day, signature and stamp box, one audit row per issue. The six screen strings were approved by Mo, 5 Dec 2026 15:31:55 «موافق». Audit labels for the two certificate issue actions are decided by the implementer; in code since c1469b4. Decision after the commit (Mo, 5 Dec 2026 15:12:10): the certificate is Arabic plus Chinese in every UI language, never English-only; fixed in code by 993efe1. Read in the diff; not run.
- 534aff6: the acknowledgement warning on `/payroll` and its English line use the approved standard-Arabic wording; Mo approved the nineteen strings, 5 Dec 2026 11:53:27, "موافق عليهم كلهم".
- af4feb7 (replaces 4d79823): the three `/schedules` routes open to HR, finance and the assistant through `require_schedule_access` and `schedule_write_guard`; the assistant gets no other screen. The screens show no salary or leave balance. 6e19b23 moves the role-parity test to match.
- 192695b and 76d95ca: the experience certificate paragraph in Arabic, English and Chinese (`app/experience_certificate_text.py`), hotel name M.Y. Business Hotel in all three. The screen came with bae17a9.
- 9291963: Excel reports carry the logo in A1 beside the title, landscape, one page wide, title rows repeated on each page; the monthly workbook sheets carry the logo too.
- 941d9ab: request forms prefill today's date in Cairo time, not the server date; the day-review divisor help entry was removed; leave-draft tests moved to the current year.
- 2ee2079: test-only pins aligned (sick days move no annual counter; 100% exception default; PDF stream probe).
Read in the diffs; not run.
- f4d167c: creating a payroll run after the three-source acknowledgement writes a `payroll_threeway_acknowledged` audit row in the same transaction (none when no item was open). Wording pending Mo's approval.
- b396475: the overtime divisor type check in `app/pay_basis_preview.py` now accepts 8 and 9 only (12 removed). A recorded overtime day award keeps the divisor it was made with; only a new award is compared with the department rule (`app/overtime_day_award.py`).
- 924f471: salary, advance, balance, audit and report screens send `Cache-Control: no-store` through the security middleware (`MONEY_PAGE_PATHS`), unless a route sets its own value.
- 506a40b: test-only change (archive overtime tests use a Maintenance-named department).
Read in the diffs; not run.
- c013115: the payslip amount in words follows the printed net and never goes below zero; before, a month where deductions exceeded earnings raised an error instead of printing (`app/payslip.py`, read in the diff; not run). The shortfall keeps its own carried-out line. Two test pins were updated to Mo's 4 Dec 21:49 and 22:04 words (absence and sick leave do not reduce annual) and to the whole-pound rule; tests not run.
- Overtime rate divisor: one rule, 8 hours for everyone and 9 for the departments the payroll user names on the advance-policy page (`app/overtime_divisor.py`, migration 0124). Until a list is saved, departments whose name holds "صيانة" or "Maintenance" count; a saved list wins even when empty. The daily review screen shows the number and no longer asks for 8, 9 or 12. Source: Mo, 5 Dec 2026 WhatsApp replies (see notebook).
- Advance cap exception ceiling: 100% of the cap basis, was 50% (`CAP_EXCEPTION_MAX_RATE`, migration 0123). Stored requests keep their own rate. Source: Mo, 5 Dec 2026 WhatsApp replies (see notebook).
- Payroll creation: open three-source review items no longer refuse the run. The page asks for an acknowledgement and creates the run on the confirmed post. An unapproved attendance month or a missing fingerprint batch still refuses it. Source: Mo, 5 Dec 2026 WhatsApp replies (see notebook).
- Printed money is whole pounds, rounded line by line, with totals equal to the sum of the printed lines: payslip PDF and Excel, payroll report PDF and Excel (`app/print_amounts.py`). The report summary has its own advances line. The report PDF has tighter spacing so a three-employee month fits one page.
- Leave draft: the current year only (refusal code "year"); this was the assistant's decision, not Mo's quote, and he did not object. Annual cash: the half-year cap applies to the year-end settlement, less cash already paid for the same year; a manual cash-out keeps the released-balance cap.
- Schedule return: the `approved` week status was never set by anything and was moved off the app line to the archive branch, not deleted. Re-returning a week replaces its earlier return.
- Startup: an invalid DATABASE_URL stops with one line in Arabic, English and Chinese naming PostgreSQL, SQLite for tests and that sync needs PostgreSQL.
- Forms: blank clearance, blank salary certificate, blank payslip (`blank=1`), overtime and permission request forms, clearance on one page. The experience certificate has its mechanics only; its text is pending from Mo.

## Two provisional decisions of 5 December 2026, 01:40 (decided overnight on the owner's behalf; Mo confirms in the morning)

- Same-day rehire (pending Mo's confirmation): `POST /employees/{id}/rehire` accepts a start date equal to the previous service end date, so an employee archived today can be rehired today and be active again. The rule was "after the end date", which item 55's future-hire rule made impossible to satisfy on the archive day. Item 55 itself is unchanged: a hire date later than today is still refused. `tests/test_routes_security.py::test_employee_archive_and_rehire_preserve_service_history` now archives and rehires on the same day.
- English salary-certificate lines (pending Mo's confirmation): the approved English sentence ships verbatim, the date line reads `Date: 05/12/2026` in the same DD/MM/YYYY form as the printed forms, and the salary line is the faithful translation of the approved Arabic one.

## Four owner decisions of 5 December 2026, 00:38-00:40: hire dates, one fingerprint number, 12-hour times, Western digits everywhere

- Hire date (Mo 00:38, "1"): a hire date after today is rejected with one clear message, and the wording is his, approved 00:40 in Arabic, English and Chinese. `app/hire_date_rule.py` holds the sentence and the check; the employee form, the rehire form and the AI create/rehire plans all call it. Tests: `tests/test_hire_date_rule.py`.
- Fingerprint number (Mo 00:39, "1"): one fingerprint has one form. `app.attendance_import.canonical_id` converts Arabic-Indic and Persian digits, drops leading zeros from an all-digit value ("007" is "7") and reads "7.0" as "7"; `canonical_key` adds case folding for matching. The clash check, the alias map, both employee save paths and the AI paths use it, so a second employee carrying the same number is refused by name. A code that is not all digits (HK-007) is untouched. This replaces the pin `test_text_fingerprint_preview_and_real_write_preserve_zeros`, which required "0042" to stay "0042". Tests: `tests/test_identifier_canonical.py`.
- 12-hour times (Mo 00:40, "1"): the program-report reader already honored AM/PM; the fingerprint evidence reader and the matrix reader stored "02:30 PM" as 02:30 and flagged "PM" as unreadable. Both now strip the marker and apply it, so "02:30 PM" is 14:30 there too, 12 AM is 00:00 and 12 PM is 12:00, and two times with one marker keep their 24-hour reading. Tests: `tests/test_meridian_evidence_time.py`.
- Digits in every language (Mo 00:39, "in all languages"): the app shows 0123456789 only. Arabic-Indic digits are gone from `app/i18n.py` (112 characters inside approved Arabic strings), nine templates (47 characters) and the workbook heading in `app/department_workbook.py`; digits only, no other wording change. Input readers keep converting Arabic-Indic input, which is what makes the Western display possible.

## Proven tree and documentation above it

- The proven tree is ebed88a: the Python suite (Linux job re-run after a session timeout, Windows job), PostgreSQL acceptance, Extra groups and the Windows installer proof all concluded success on it. Every commit above ebed88a changes documentation only (docs/, USER_GUIDE.md, CHANGELOG.md), so the tip sha and the proven sha differ on purpose.
- ebed88a: the clearance salary line carries the month's absence and lateness deductions (Mo, 4 Dec 2026, option 1), through payroll's own item lines or functions.

## Opening source: a successor source can be confirmed after the opening is posted (rule change)

- 26fa92e refused `confirm_opening_source` once an opening receipt existed. That removed the only reviewed way back after a restore: the old selection is epoch-bound and cannot verify, the successor is confirmed and then bound to the old one by `apply_opening_rebind`, whose lineage is what makes it verifiable again. The guarantee is "one applied opening", and it is enforced where it can be enforced - `review_opening_apply` and `apply_confirmed_opening` still refuse a second opening for an employee who already has a receipt. Agreed on 4 Dec 2026, on the ground that a system that cannot restore after a year of real data is worse than the risk the check was guarding.
- The nine restore/epoch-rebind cases in `tests/test_restore_epoch_rebind.py` and `tests/test_zero_independent_review.py` were not touched: they were written for this behaviour. `tests/test_leave_opening_apply.py` asserted the confirm-time refusal and now asserts the rule that holds - the successor is confirmed, the second opening is refused at review, and the original receipt still replays.

## Installer: the port answers, so the port decides the sentence

- `scripts/windows/setup.ps1` asks the typed database port with a 1.5 second TCP connect before it writes `.env` and before `scripts.initialize_database` runs, on `127.0.0.1` and, for that host, `::1` and `localhost`. Nothing listening stops the install with the approved pair, Arabic first: `لا توجد خدمة PostgreSQL تعمل على المنفذ {0}. ...` and `No PostgreSQL service is listening on port {0}. ...`. Mo's laptop already runs an old PostgreSQL, so the port he types may hold nothing (a new server installed but not started) or a different server, and "nothing on 5433" is a different sentence from "wrong password".
- When the port was probed, its answer governs the failure that follows: something listening means the credentials or the database itself, and the `Get-Service postgresql*` lookup is not consulted. A server started with `pg_ctl`, in a container or from a portable install answers on the port and has no service entry, and run 47278661519 hit exactly that - a wrong password was reported as a stopped service. When no probe ran, which is the silent install and the existing-`.env` path, the old branch including the service lookup is unchanged. No wording, sentence or role rule changed; only which of the existing sentences is chosen, and only on the interactive path.
- `-AnswersFile` is a test-only JSON source for the five prompts. Without the parameter the prompts are exactly as before, and the installer ships no answers file. The install job runs the real interactive branch three times through it - a dead port, a wrong password, the correct answers - so the branch Mo actually uses is proven by execution and not by reading.
- Tests: `tests/test_setup_port_probe.py`, `tests/test_setup_answers_file.py`, `tests/test_powershell_encoding.py`.

## Finance writes leave like HR: the date of the decision

- The finance-parity decision is Mo's «1» at 3 Dec 2026 22:58:13, replying to the permissions line sent 3 Dec 21:46:42. Several code comments and test docstrings carried "4 Dec 2026 22:58", a time that had not happened yet; they now read 3 Dec 2026 22:58:13 in `app/write_guards.py`, `app/department_preparation_workflow.py`, `app/department_workbook_store.py`, `app/insurance_years_routes.py`, `app/leave_termination_decision_routes.py`, `app/leave_tier_recalc_routes.py`, `tests/test_leave_role_parity.py`, `tests/test_return_register_cycle.py` and `tests/test_leave_type_translation_roles.py`.
- The commit message of 888a9a9 still says 4 Dec 2026 22:58. Pushed history is not rewritten for a date; this entry is the correction of record. Batch 13 (28366d7) corrects the same date in `USER_GUIDE.md`, `docs/BUSINESS_RULES_GUIDE.md`, `docs/PROJECT_DECISIONS_NOTEBOOK_AR.md` and `docs/OPEN_ITEMS.md`, and keeps the old wording in `docs/SUPERSEDED_RULES_AR.md`.

## The whole total reads one rule, and the record keeps its amount (4 Dec 2026)

- One helper, `payroll_workflow.deduction_line_amounts`, returns the effective amount of each deduction line: a cancelled line reads zero there and keeps its stored figure on the item. The payslip, the register, the report export, the report builder totals, the pre-payroll review, the run screen's financials, the assistant's payroll report and the engine's own net all read it, so gross minus the printed lines equals the net. The payslip keeps a cancelled line visible at zero, marked `ملغى`.
- Each decision stores the amount it was made on. When a later recompute or a typed edit moves that figure, `_record_decision_amounts` writes `cancelled amount changed from X to Y` (or the approved wording) and updates the stored amount. It runs after a decision, after a typed edit, after overtime approval, in the draft-entry refresh, in the allowance review, in the daily overtime award and wherever the figures are re-run. Approve no longer recomputes at all.
- Reopening writes one audit row per cleared decision (`payroll_deduction_decision_cleared`).
- `verified_annual_release_ledger_ids` (H5) now also compares the row's transaction type, leave type, earning year, release day and source digest, and scopes its audit query to the employee. **Known limit:** an audit written before this build carries no `released_on` or `source_digest`, so those two comparisons are skipped for it; the other three always apply.
- Tests: `tests/test_payroll_deduction_totals.py`, `tests/test_payroll_deduction_amount_audit.py`, `tests/test_payroll_deduction_routes.py`, `tests/test_leave_carry_source.py`.

## Payroll: approve or cancel a deduction line (Mo, 4 Dec 2026, mockup 1) - the record and the money

- The four deduction lines HR can already change - late/early, absence, other deductions and staff sanctions - now carry a recorded decision: approved or cancelled, with the reason, the user and the time, on the item and in the audit log (`payroll_deduction_approved` / `payroll_deduction_cancelled`).
- A cancelled line keeps its amount on the item for the record and leaves the deduction total and the net (`cancelled_deduction_total`, applied in `recompute_payroll_item`). Approve records the decision and never moves money by itself; the pin still comes only from typing a different figure.
- Insurance share and taxes are outside this control: the law computes them and cancelling one would produce a payroll that is simply wrong. The advance deduction is outside it too: waiving an installment belongs in the debt module, where the balance lives.
- Reopening a run clears every decision, exactly as it clears a typed lateness figure, and the month recomputes from the rules.
- Migration 0121 adds `payroll_items.deduction_decisions`. Tests: `tests/test_payroll_deduction_decisions.py` (cancel leaves the net and keeps the amount, approve moves nothing, a reason is required to cancel, the statutory and debt lines are refused, reopen clears the decision and the rules own the figure again).

## Reopen: the typed lateness figure is cleared only after every refusing step

- `reopen_payroll_run` validates the items, then `drop_debts_for_reopened_run` can still refuse (a debt of the month with a payment recorded) and the advance-installment reversal can still fail. The pin clear now runs last, after both, so a refused reopen leaves every typed figure exactly as it was.
- Tests: `tests/test_lateness_after_draft_refresh.py` (a debt with a recorded payment blocks the reopen; the pin and the run status are untouched; the earlier test for a later month blocking the reopen still passes).

## Carry consumption: a standalone annual release is proven by its audit (H5)

- `_derive` in `app/leave_carry_consumption.py` refused with `Annual grant release lacks monthly receipt proof` for any grant whose held days were released by `apply_annual_release`, because that release records its rows only in its `leave_annual_released` audit and never in a monthly receipt. The check now falls back to `verified_annual_release_ledger_ids`, the same proof cash-out, carry source and carry availability already use.
- Tests: `tests/test_leave_carry_source.py` pins the evidence the fix relies on: after a standalone release its rows are proven by the audit and appear in no monthly receipt.

## Opening source: a replacement cannot be confirmed once the opening is applied (H4)

- `confirm_opening_source` had no applied check, so a second selection could be confirmed after the first had been applied. Then nothing worked: the first selection was no longer the head so its receipt could not verify, and the second had no receipt and could not be applied either, because apply refuses any employee that already has one. The posted opening sat in the ledger and every path that verifies the manual opening failed for that employee for good.
- It now refuses once a receipt exists, reusing the existing wording `Existing opening receipt; use a reviewed adjustment.`, so the reviewed adjustment is the only way forward. The receipt check is one helper, `opening_receipt_exists` in `app/leave_opening_apply.py`, used by both the apply evidence check and the confirmation.
- Tests: `tests/test_leave_opening_apply.py` (apply, then a replacement confirmation is refused and the posted opening still verifies; the two tests that used to characterize the deadlock now assert the refusal).

## Payroll: what a typed lateness figure does (recorded, behaviour unchanged)

- The pin engages only when the typed figure differs from the computed one. Typing the same number leaves the item unpinned, so the lateness rules keep re-running for it on the next refresh or approval attempt. A reviewer who retypes the figure already on screen has not overruled the rules.
- Once the typed figure differs, the item is pinned: a later waiver, a later permission and the pre-approval re-run all leave it alone, and reopening the run clears the pin so the rules own the item again (4 Dec 2026: a figure nothing could ever clear would be a trap, and reopen is already the start-over action). A new run for a later month is a new item and recomputes from the rules.
- Both are deliberate; this entry only writes them down.

## Termination cap: expiry receipts are bounded by the service period (H10)

- `expired_days` summed every annual carry-expiry receipt for the employee, while `cashout_status` is bounded by the service period, so a rehired employee had an earlier period's expiry subtracted from the new period's cap. It now takes the same bound, using the receipt's date from its ledger row (`released_on`), which `verify_expiry_receipt` already checks against the receipt's own evaluated date.
- Tests: `tests/test_termination_decision.py` (a rehire's old-period expiry stays out of the new period's cap and the new one out of the old; without a bound both still sum).

## Lateness: the tolerated allowance scales with a partly worked month (Mo, 4 Dec 2026)

- The six tolerated 4-8 minute lates were fixed at six while the cancel threshold scaled, so a 15-of-31 month cancelled at 5 while still allowing 6: the cancel arrived inside the allowance, which a full month never does. Both figures now come from one function, `app/lateness_rules.month_lateness_limits`: `floor(9 x employed_days / days_in_month)` and `floor(6 x employed_days / days_in_month)`, each never below 1. A full month keeps 9 and 6, a 15-of-31 month gets 4 and 2. P15 and P120 stay unscaled on top.
- Both figures round down, not up. Rounding up was in the first version of this change and was rejected the same night: 5 events in 15 days is 0.333 a worked day against 9 in 31 at 0.290, so ceil would have made a half month harsher per worked day, which is the thing the scaling exists to prevent; 4 in 15 is 0.267.
- Both paths that run the rules take their figures from that one function: the payroll close (`create_payroll_run`) and the pre-approval re-run (`_refresh_item_lateness`). The re-run used to fall back to the full-month 9 when an item had no employed days in the period; zero days now takes the floor of 1, as the close already did.
- The stale notes are corrected: the `_attendance_lateness` waiver comment no longer says a waived day is counted toward the 9 (a waived day counts for nothing), and the comment in `evaluate_month` no longer says a late past the allowance is not counted while `SEVENTH_TOLERATED_LATE_COUNTS` is True.
- Tests: `tests/test_lateness_rules.py` (both figures at 31/31, 15/31, 16/31, 1/31 and zero days, a tolerated allowance below 1 refused, and a per-worked-day rate test that fails if either figure is ever rounded up) and `tests/test_lateness_partial_month.py` (three lates in a 15-day month cost 5 minutes and do not cancel, four reach the threshold of 4 and cost 20, eight in a full month cost 10 and do not cancel; the close and the re-run both call the one function; a re-run with no employed days uses the floor).

## Carry expiry: a verified cash-out or exact adjustment no longer blocks it (H6)

- `app/leave_carry_expiry.py` `_derive` refused to expire a grant whenever any ledger row for the employee and leave type was not provably sourced, and a cash-out debit or a reviewed manual exact adjustment had no source it recognised. One such row blocked expiry of every grant for that employee and type forever.
- Both are now added to the proven set, each only after its own verification: a `LeaveCashOut` row through `_verify_cash_receipt`, and an adjustment row through the new `app/leave_exact_adjustment.verified_exact_adjustment_ledger_ids`, which accepts an `adjustment` row only when its source digest matches the audit row written with it. A row without that audit row is still unverified and still blocks expiry.
- Tests: `tests/test_leave_carry_expiry.py` (a reviewed exact adjustment no longer blocks expiry, written and annual).

## Termination cap: opening basis and posted expiry (H9/H10)

- `app/leave_termination_decision.py` `cashout_status` counted every annual cash-out receipt in the service period, including one dated before the opening basis, which is already inside the opening balance, so the cap was understated. It is now bounded by the opening basis date.
- `info_from_evidence` never subtracted a posted carry expiry, so expired days stayed payable. `expired_days` sums the verified `LeaveCarryExpiry` receipts and the cap is `through - cashout - expired`, never negative.
- Tests: `tests/test_termination_decision.py` (expiry subtracted, cash-out and expiry together never negative); the termination and clearance PG suites still pass.

## Tier preview: ten completed service years give tier 30 (H1/H2)

- `app/leave_tier_preview.py` `annual_tier_preview` never applied Mo's 30 Nov 2026 rule that ten completed service years earn tier 30, which `department_workbook_tiers.py` `day_tier` does apply. A 10-year employee under 50 with under 10 insurance years therefore previewed tier 21 while his day segments said 30; `leave_month_earning.py` saw segments that did not match the whole-month shape and wrote a one-segment `day_exact_v1` receipt, and `leave_tier_recalc.py` then read `segments[1][1]` and raised IndexError.
- The preview now returns 30 at service year 11 and up (ten completed years in the anniversary-month classification), including when age or insurance are unknown, because service alone settles it.
- `leave_tier_recalc.switch_day` reads the switch day only when a receipt carries two runs, so a receipt already written with the old one-segment marker cannot crash the preview.
- Tests: `tests/test_leave_tier_preview.py` (tier 30 at ten completed years with low age and insurance, with both unknown, and fewer than ten years unchanged) and `tests/test_leave_tier_recalc_pg.py` (a single-segment receipt has no switch day).

## A waived day is forgiven completely (Mo, 4 Dec 2026)

- Supersedes the earlier "money only" answer. A waived day no longer counts toward the 9 counter, no longer uses one of the six tolerated slots and no longer raises the warning; it stays visible on the record and costs nothing. Forgiving 15 of 20 late days now leaves the 5 he kept at 5 instead of letting the forgiven 15 push the month into a cancel.
- `app/lateness_rules.py`: the waiver check is now the first thing the loop does, and the per-branch `0 if e.waived` guards are gone.
- Tests: 20 late days with 15 waived read 5 on the counter and do not cancel; a waived 9+ minute late counts and deducts nothing; a month of only waived events reads zero on both counters; waived events do not consume the six tolerated slots.

## Leave cash-out: a confirmed then cancelled record no longer blocks it (LL-H8)

- A cancelled leave record keeps its `leave_use` row, so `app/leave_cash_out.py` refused every cash-out for that employee and leave type forever. A use row whose record is cancelled is now accepted when its reversal row sits in the same ledger with the same days; the pair cancels out exactly.
- A cancelled record with no reversal row is still refused as an unverified source.
- Tests: `tests/test_leave_cash_out.py` (confirm, cancel, then cash out 3/7 at 42.86; an orphan use row still refused).

## Attendance import: a 12-hour text time keeps its PM (LL-H11)

- `app/attendance_import.py` matched only 24-hour `HH:MM`, so a text cell "02:30 PM" imported as 02:30 and the whole afternoon shift sat 12 hours off, which feeds late and early minutes and therefore money. A single AM/PM marker (also "a.m." and "p.m.") now applies to the one time token a cell holds. Real Excel time cells, datetime cells and day fractions are untouched, and a cell holding two times with one marker keeps its 24-hour reading because it is ambiguous.
- Tests: `tests/test_attendance_import.py` (`_time_tokens` cases plus a program-report workbook whose afternoon cells import at 14:30 and 23:00).

## Lateness cancel scales with a partly worked month (Mo, 4 Dec 2026)

- The 9-event cancel no longer applies unchanged to a month the employee worked only partly. The threshold is `ceil(9 x employed_days / days_in_month)`, never below 1: `app/lateness_rules.py` `proportional_cancel_threshold`, used by the payroll close and by the refresh re-run, so a full month still keeps 9 and a 16-day month in October cancels at 5.
- The warning counter (5) is unchanged and still unscaled.
- Tests: `tests/test_lateness_partial_month.py` (full month at 9, a 16-day month at 5, either side of the boundary, the same five lates cancelling only under the scaled threshold) and the formula tests in `tests/test_lateness_rules.py`.

## Lateness re-run before approval (0120)

Deploy note: run `alembic upgrade head` (new column `payroll_items.lateness_manual`). After HR adds a P15/P120 permission or a waiver, the draft payroll shows the new lateness figure on the next refresh or approval attempt instead of keeping the figure it was created with.

- The lateness rules ran only when the run was created, so a permission or a waiver added afterwards changed its own table and nothing else: the draft and the approval kept the old deduction, and decision 11 never fired because nothing recomputed. With the 9-counter cancel one added event can flip a whole month, so the stale figure could be far off.
- `refresh_payroll_figures` now re-runs the month's lateness rules for every draft or reopened item before the recompute, from the same approved attendance rows, permissions and waivers the close uses (`_refresh_item_lateness` in `app/payroll_workflow.py`). A change now shows up as a changed figure, so approval refuses it and the reviewer sees the refreshed number.
- A figure HR typed is never overwritten: editing `lateness_deduction` sets `payroll_items.lateness_manual`, and a pinned item is skipped by the re-run. Excel-only employees keep their zero, and an item with a recorded payment stays frozen.
- Tests: `tests/test_lateness_after_draft_refresh.py` (permission after the draft, waiver after the draft, approval refusal, reopened run, typed figure kept, untouched month reports no change, approved run not re-run). Migration head constants updated in the four migration tests.

## Excel-only attendance setting (0119)
Deploy note: run `alembic upgrade head` (new table attendance_excel_only). HR manager and assistant manager set it per employee on /attendance/excel-only. After any change, recalculate the draft payroll run.

## 2026-12-02, Deploy note: P15 is for a late arrival only (migration 0118)

- Migration 0116 had dropped the arrival-only check on lateness permissions; migration 0118 restores it. A fresh install has no rows, so nothing to move. If a database somewhere holds a P15 permission on an early leave, 0118 refuses to run with a clear message: change that row to P120 first. No such data exists today.

## 2026-12-01, Automatic AR/EN/ZH suggestion in the multilingual forms (Mo, 1 Dec 12:36)

- `app/translation_glossary.py` (approved list moved out of the backfill script, which imports it) and `app/translate_suggest.py`: glossary first (any direction, instant), then the local model with every answer checked for script and length, else nothing. Reverse lookup prefers the standard Arabic title (محاسب, نادل).
- `POST /translate-suggest` (system admin and assistant, CSRF, 30 per minute per user, no-store): returns suggestions only, saves nothing.
- `app/static/translate-suggest.js`, forms for departments, branches, job titles, leave types and the employee Latin name: fills only empty target fields (or an untouched earlier suggestion), marks them for review, never submits. The three languages stay mandatory.
- No migration. Tests: `test_translate_suggest.py`, `test_translate_suggest_route_pg.py`, `test_translate_forms_pg.py`. Checked in a real headless browser against the demo app (glossary fill in both directions, manual edit kept, unknown term with the model absent leaves the fields empty).

## 2026-11-30, CI red fixes on the combined tip (one code line, the rest tests and CI config)

- `app/salary_notice_routes.py`: the finance salary page used `date.today()` for its date field; it now uses `today_cairo()` from `app.open_month` like the other screens. Confirmed by `test_no_production_module_reads_host_date` failing on the combined tree.
- `tests/test_sync_uid_roundtrip.py`: counts updated for the fifth synced table added by migration 0103 (`salary_change_notices`): 10 constraints, 5 triggers, 2 functions, 5 defaults (was 8, 4, 2, 4). The code was right, the test was stale.
- `tests/test_salary_change_notices.py`: the `screens` fixture registers its routes first and the device case patches `screen_settings`, so a test that reloads `app.main` (`test_routes_security`) cannot make the device case read a stale settings object. Reproduced with a reload test run before it, fixed.
- `tests/test_allowances_no_rows_characterization.py`: the PDF byte guard is now environment-gated. The money fields are always compared to the fixture. The payslip PDF hashes are compared everywhere except GitHub Actions (skipped there unless `ALLOWANCES_FIXTURE_PDF_BYTES=1`), because the GitHub Linux and Windows runners produce other PDF bytes for unchanged code (capture at d6e868b and at the combined tree is byte-identical here). This weakens the PDF byte check on CI; the independent Decimal oracles still run.
- `.github/workflows/tests.yml` (Windows job only): `faulthandler_timeout` so a stalled test prints its stack, and an early non-gating run of `tests/test_return_register_cycle.py` on its own database `synthetic_cycle_probe`, after an item 4 Windows run stopped logging with that file's tests never recorded. The cause of that stall is still unconfirmed.

## 2026-11-30, Installer: compile fix and stop the program on uninstall (item 1; installer script and one text test only)

- `SourceRoot` is now `".."` (relative to the .iss folder). The old `__FILE__` form gave `\..` on the Windows runner and the compile failed with "No files found matching".
- New `[UninstallRun]` entry runs `scripts\windows\stop.ps1` hidden before uninstall removes files (flags `runhidden waituntilterminated skipifdoesntexist`, `RunOnceId`). No `[UninstallDelete]`: data, .env and var stay. Test added in `tests/test_packaged_file_reading.py`.
- Source: Muse diff 1c784178 (sha256 6cd77274f5b9c96f9856cffed5d85983c15686bf41cac3d914015709c4c75cd9), independent review CLEAR, 30 Nov 21:43. Compile succeeded on GitHub Windows (temp branch run 46497335877); not run or installed on a hotel device.

## 2026-11-30, Leave: 2026 tier recalculation review (migration 0103, number to be set by the integrator; i18n EN/ZH; HR Manager approval)

- Mo's Q9 answer "2" (WhatsApp, 30 Nov 2026): recalculate the 2026 months posted before the day-exact rule, show the differences, and let the HR Manager (internal role system_admin) approve per employee before anything is applied.
- Migration `0105_leave_tier_recalc_batches` (down_revision `0104_drop_job_applications`): immutable `leave_recalc_batches`, `leave_recalc_items`, `leave_recalc_decisions` with update/delete/truncate refusal.
- Screen `/leave/tier-recalc` (employee cards, accept or reject per employee). Preview is read-only; creating a batch freezes the numbers; an accept re-checks the evidence and applies through the existing month correction (reversal plus replacement), or reports the item stale. Closed, payroll-locked and held-annual months are shown as blocked and never applied. No money is shown.
- Routes are exempt from the shared restore gate (they take their own bounded exclusive gate, 3 s lock timeout); pin tests updated.
- Engine fixes needed to recompute earlier months: leave_month_earning `_derive` compares only receipts up to the selected month and knows verified correction ledger rows; leave_month_correction no longer mixes Decimal and Fraction on a downward correction.

## 2026-11-30, Arabic vocabulary change (text only; no migration, no route; EN and ZH values unchanged)

- Change recorded as Mo's approval of 30 Nov 2026 15:36 (original message not found by me in phone_messages; plan file from the AI team): سنين -> سنوات, شريحة -> فئة (leave tier), التسوية -> المخالصة only where it means the end-of-service settlement.
- Forms done together with their derived forms: السنين -> السنوات; الشريحة/شرائح/الشرائح -> الفئة/فئات/الفئات; "التسوية مفتوحة", "التسوية النهائية", "القرار عند التسوية", "عند تسوية إنهاء الخدمة" -> المخالصة. The Arabic text is the key of the EN and ZH dictionaries, so the keys moved with the text (key set checked old vs new: no collision, all EN/ZH values identical).
- Kept as they were: تسوية meaning a value correction (leave balance adjustment, attendance adjustment, pre-payroll review), التسوية السنوية (annual leave settlement) and التسوية النقدية في نهاية السنة. Old history files (ledger, notebook, evidence register) and old CHANGELOG entries are not rewritten.
- New test tests/test_vocabulary_2026_11_30.py: old words absent from app text, new keys present in EN and ZH, other meanings kept.

## 2026-11-30, Leave: insurance years entry screen and history (migration 0100; i18n EN/ZH; routes need the two main.py lines)

- Migration `0100_insurance_entries` (down_revision `0099_debt_repayment_plan`): append-only `employee_insurance_entries` (baseline copy of each employee's three values, then HR entries with the first month that has no earning receipt as their effective month). Row and TRUNCATE refusal, baseline-first and monotone insert check, and a commit-time guard that an employee with an HR entry carries the latest entry in the employees columns (an employee with only the baseline copy is not guarded, so secondary-device mirror pulls keep working). Downgrade refuses once an HR entry exists.
- Service `record_insurance_entry`: locks the receipts and entries tables and the employee, checks receipts are contiguous, validates (whole years, years and date together, no future dates, reason required, a real change), writes the entry, the mirror and an audit row. system_admin and assistant_manager write, finance reads, main laptop only.
- The workbook source reads the entry in force for the month; an employee with an HR entry never reads the mirror (a baseline-only employee reads the mirror as before), and the `insurance_entries` key exists only when an HR entry applies, so older digests stay byte-identical.
- Screen `/leave/insurance-years` (option 1, standalone table: review, then save). Birth date: admin and assistant type and see it, finance sees it. Secondary devices show an unavailable state.
- Device pushes of the three fields are refused for every role (writer default, see docs/SYNC_DESIGN.md).

## 2026-11-30, Leave: annual settlement on the earned basis (no migration; i18n EN/ZH text updated; stacked on day-exact v3 and the counter patch)

- Mo 30 Nov 2026 1:01:09 AM "يبقي 2" and 1:03:26 AM "توصيتك" (option 1): cash is up to half of the annual days actually earned that year, day-weighted, for every employee. A part-year hire who earned 7.5 gets cash up to 3.75.
- annual_settlement_split still takes earned_year_days (exact Fraction) or an explicit 15/21/30, but only the earned basis is reachable from the service: review_annual_settlement, review_annual_settlement_apply and apply_annual_settlement refuse any explicit full_annual_entitlement (ValueError, at the store door before any read). Payload carries settlement_basis=earned_year_v1 and earned_year_days, and no full_annual_entitlement.
- Earned days = sum of the verified monthly receipts' annual earned entries for the source year (year_earned_annual_days). The recorded-plan check recomputes it and refuses a forged value or a plan that carries both bases.
- Verify-only: a recorded plan must carry settlement_basis=earned_year_v1 and no full_annual_entitlement, or it is refused ('violates the settlement rule'). This closes the forged downgrade (marker stripped, entitlement 15, cash 15/2 on a part-year plan). Older unmarked plans are therefore refused too; believed none was ever applied, not verified (no record found in memory or observations); nothing from this lane was delivered or applied, and a completed proof replayed after deploy refuses safely (request_json mismatch). The review/confirm routes pass no tier; the screen shows the earned days. HTTP test covers a 1 July 2025 hire: earned 7.5, cash 3.75, carry 3.75.
- Unchanged: November/December hire preservation, zero or debt remainder must carry, 12 equal shares, basic salary for the cash value.

## 2026-11-30, Item 8ج: work-start receipt Word download from the employee screen (built, independently reviewed CLEAR by reviewer 5, patch sha256 e59db160a35328e90189e81c2d2e762923cfffb3c02252d824061dc02325f5fb; CI to confirm; not acceptance)

- New route `GET /employees/{employee_id}/work-start-receipt.docx` (app/main.py), system_admin only like every other
  receipt surface, fills `app/templates/forms/work_start_receipt.docx` from the employee record via
  `app/forms_receipt.py` (`receipt_filename` helper added; module docstring updated). Issue date = today (Cairo),
  start date = hire date (writer defaults, not owner decisions). A clean translated 400 when no national ID is
  recorded; 404 for an unknown employee; 503 if the template is missing. Cache-Control: no-store.
- Audit row `work_start_receipt_downloaded` (entity employee, id only, no personal data) with its Arabic label in
  app/audit_display.py and EN/ZH entries in app/i18n.py.
- Button "إيصال استلام عمل (Word)" in the employee card quick actions (app/templates/employees.html), system_admin
  only, disabled with an explanatory title when no national ID is recorded; EN/ZH strings added.
- tests/golden_route_guards.json entry; tests/test_employee_work_start_receipt.py (9 tests: filled values of that
  employee only, audit row, roles 403, unauthenticated 401, missing-ID refusal in three languages, 404, button
  visibility, filename sanitizing).
- Docs: docs/FORMS_SCREENS.md "Not built" section updated. Wording stays the LABELLED DEFAULT provisional text, not
  the owner's sample.

## 2026-11-30, Docs: batch 15, decisions and builds of 29-30 Nov 2026 (docs only; record from the tree and Mo's WhatsApp channel; tests not run; not acceptance)

Base: ci-next-counter 38e89f9 (ui-overhaul 4ad643e is an ancestor; the stack runs through 2b2af2f). Batch 14 (550f50a) is kept as written; the one line in it the owner changed is marked SUPERSEDED there, not deleted. No test was run by me and nothing here is acceptance.

Built, independently reviewed CLEAR, stacked in CI, not pushed to ui-overhaul: [SUPERSEDED header 30 Nov 2026: at dc74f41 this stack is pushed to ui-overhaul. Re-committed there as 602484c (rebaseline), 2a1018d (day-exact tiers), 71264d0 (blank form), cd44195 and ba4d42b (insurance counter), 705feba (docs v3); the hashes quoted below are the earlier CI-stack hashes, kept as history. Pushed is not accepted: no item here is marked finally accepted.]
- Print logo on every output (4ad643e): reports, monthly report, HR report, payslip, the clearance and job-application Word templates, print forms and the Excel workbook output. Owner 29 Nov 22:33 "طبق بقي موضوع اللوجو ده علي كل التقرير" and 22:54 "1" (add it to Word and Excel too).
- Backup alert (195ff85): red banner on the home page and one Telegram message when no backup has succeeded for 3 days, the message repeating at most once per 20 hours. Owner 29 Nov 20:25 "3". app/backup_alert.py (STALE_DAYS = 3), app/telegram_alerts.py ("backup_stale"), app/main.py:879. The 3-day threshold was the assistant's proposal; the owner did not change it.
- Leave tier schedule from 2026 (bd6597a, migration 0096). Owner 30 Nov 00:08:51 "2026 كمان". Supersedes the batch 14 line "tier changes apply from 2027 only".
- Day-exact tier change (d3c81e7, Lane B v3): the tier switches on the anniversary day, the 50th-birthday day and the day the 10th year completes, prorated by day inside the month; 10 completed service years give 30 days on their own. Owner 00:35:25, 00:41:15 "1" and 01:24:49 "اه بعد اتمامها".
- Insurance-years counter (38e89f9, migration 0097): the entry date per employee, one year added each completed year, 30 days at 10 insurance years or 10 service years whichever comes first. Owner 00:43:22 and 00:45:45 "عداد ثانوي". The HR entry screen for the date and the prior years is not built.
- Blank job-application form print, one page, guide section 16 (2b2af2f). Owner 01:27:19 "1" (that message carries no reply link), 01:33:46 "1" and 01:33:54 "وتكون ورقه واحده". The no-link decision is the owner's 00:15:39 "لا الاستماره دي بتخرج بس ومش مربوطه باي حاجه".
- Work-start receipt as a Word download (014a583). Owner 01:13:30 "8. ابني". [Receipt mapping, 30 Nov 2026 at dc74f41: the owner's words are "8. ابني" (01:13:30), the number 8 being an item in his own free-standing numbered list. His list number does not settle which ledger sub-item it maps to. That the item means the work-start receipt, and the ledger item 9أ, are the writer's inference and numbering, not the owner's words; the ledger has no 9أ row yet. The commit 014a583 labels itself "10/8ج" and 7521a7a "Item 8ج"; those commit labels do not match the ledger and are superseded here, not removed. Built in 7521a7a (014a583 is its earlier CI-stack form), pushed to ui-overhaul at dc74f41; not accepted.]
- Sync device rebaseline after a restore (006971c). Writer default, not an owner decision (docs/SYNC_DESIGN.md:272).
- Launcher local health check ignoring proxies (b5d2335). Writer default; no owner decision.
- Department rehearsal on the existing sample file (3هـ). Owner 29 Nov 23:26 "ابدء ب 1 ممكن تستخدم نفس الملف"; no new screen.

Decided, not built at 38e89f9:
- Year-end cash is half of what the employee actually earned in the year, not half of the full annual entitlement (owner 01:01:09 "2" and 01:03:26 "توصيتك"). Patch A in progress; the code still pays half of the full entitlement (app/leave_annual_settlement.py:55).
- Sync group B, five answers: unsent changes on a dead secondary device are lost and re-entered by hand, and the old device is rejected for good (01:16:15 "1"); a "sync now" button with the pending count and the last result, plus automatic sync every 30 minutes from 08:00 to 18:00 (01:19:08 "1" and "مزامنه كل نص ساعه من 8 صباحا حتي 6 مساءا"); a manager screen for changes rejected after a restore, record and field names without values (01:20:42 "1"); LAN access off by default and, when on, encrypted with a key fingerprint written on the secondary device at pairing (01:22:10 "عايز حاجه امان عالي"); one Windows firewall allow prompt for the private network (01:23:36 "أ"). B4 build is starting; B2-B5 screens and TLS are not in the tree. [SUPERSEDED label 30 Nov 2026: part B4 (TLS transport) is built at dc74f41 (app/sync_tls.py, app/sync_lan_gate.py, app/sync_lan_server.py, tests/test_sync_tls_transport.py). The commit text says an independent review was CLEAR; that is repository text, not verified by this writer. Pushed to ui-overhaul (dc74f41 is the tip); not accepted. B2, B3 and B5 stay not built.]
- Security principle (owner 01:22:10, 01:22:16 and 01:23:04 "علي كامل النظام", 01:22:30 "من اي تكفل أو دخول غير مرغوب فيه من الشبكه"): high protection across the whole system against unwanted access from the network, not only on the sync screens.
- AI phase 1 (owner 01:13:30 "7. ابدء"): understanding the questions; in review, nothing in the tree.
- Blank form extra fields "job title applied for" and "start date" (owner 01:30:40 "موافق ضيفهم"); in progress, not added. [SUPERSEDED label 30 Nov 2026: the two fields are built at 394e9f6 (position_applied and start_date in app/templates/job_application_form.html lines 25-26, tests/test_job_application.py). Review CLEAR is per commit text only, unverified here. Pushed to ui-overhaul (394e9f6); not accepted. Tests not run by this writer.]

Open or ambiguous in the channel record:
- First month for a mid-month hire: the question went at 00:47:29 and "1" came at 00:48 with no reply link. The decision notebook records that answer at 12:48:18 as "the hire month is counted by days"; I did not verify the link, so it stays outside the decided list here.
- 2026 months already recorded: the writer default leaves them untouched; the owner has not answered.
- Blank-form question at 01:27:19: the "1" has no reply link. The question above it offered the blank-form print as option 1 and the employee-record link as option 2, so it is read that way, but the link itself is missing.

Not checked by me: any test run, any screen in a browser, Windows behavior, and whether the sync decisions can be built as written.

## 2026-11-30, Leave: insurance-years counter (migration 0097; stacked on the day-exact tier patch 3f608764; tests below)

- New nullable employees.insurance_years_entered_on (0097_insurance_entered_on, down 0096_leave_policy_year_2026; downgrade refuses when any row has a value). Delivered, not applied.
- counted_insurance_years = prior_insurance_years + completed years since the entry date; None before the entry date or with no entry date (then the per-month value rule stays). Owner 30 Nov 2026 12:43:22 AM and 12:45:45 AM (secondary counter, whole years).
- The key enters the source and the earning binding only when non-null, so older digests are byte-identical.
- Decided by Mo (his own reply at 5:12:20 AM, "1 وجوبت قبل كدا علي ده", to the 5:08:48 AM question): when HR edits the insurance years, the latest entry date wins. Decided by Mo (5:08 AM, "28 فبراير", for the hire anniversary): a 29 Feb anniversary counts on 28 Feb in a non-leap year. Writer extension, not asked: the birthday and the insurance entry date follow the same 28 Feb rule.
- Adding an entry date to an employee with a receipt already posted this year blocks further earning for that employee until a correction ("Prior earned source changed"); posted receipts stay valid.
- Validation to build in the HR screen: entry date not in the future; before the hire date is allowed (prior employment). 29 Feb entry dates complete a year on 28 Feb in a non-leap year (extension of Mo's 28 Feb answer for the hire anniversary).
- Known gap: the what-if previews (leave_late_year_routes.py, leave_month_preview_routes.py) read prior_insurance_years directly, so they ignore the counter and the day-exact switch and can differ from real earning.
- No HR entry screen exists for prior_insurance_years, birth_date or the entry date; that surface belongs to another lane.

## 2026-11-29, Docs: batch 14, owner decisions of 29 Nov 2026 written against the combined tree ci-assembly 550f50a (docs only; record from the tree and the owner's channel; tests not run; not acceptance)

This entry replaces the unmerged batch 10, 12 and 13 diffs and the item 1 guide patch. Base: ci-assembly 550f50a255a97e580f99bd1ad9660850767098fe. ci-assembly is a temporary CI-only branch; nothing here is on ui-overhaul.

- Basic salary only (owner, 29 Nov 2026 12:39:02 AM "يبقي كدا الأساسي بس هو اللي هيدخل في جميع الحسابات الاستحقاقيه والاستقطاعاتيه"; 12:41:54 AM "1" for the advance cap; 12:43:29 AM "1" for leave cash and the information amount for six months or more; 9:06:51 AM "1" for overtime).
   In the tree:
   advance_cap_basis (app/advance_workflow.py), calculate_leave_cash (app/leave_cash_math.py), overtime_hourly_rate (app/payroll_math.py), app/leave_termination_decision.py and app/clearance_dues.py.
   USER_GUIDE sections 5, 6 and 13 and BUSINESS_RULES_GUIDE 3.4, 4.1, 4.5, 5.8, 5.9 now say basic only. The performance bonus stays a separate line in gross earnings.
   Old tests that pinned the earlier basis were not run.
- Advance cap exception (owner 12:42:42 AM, 12:44:47 AM "1", 1:57:32 AM "جوبتك 50%", 1:58:45 AM "1"):
   system administrator (system_admin) and finance manager only (our reading:
   the owner's word at 12:42:42 AM was "المدير ومدير الماليه", with no "النظام"), regular advances only, written reason required, upper limit 50% of basic, tick-box always visible to those two roles.
   Replaces the guide line that said it was not built.
- Leaver debt and payment methods (owner 2:05:03 AM to 2:24:16 AM):
   own page /employee-debts linked from payroll; no write-off; four methods cash, bank transfer, wallet, WeChat for the whole system. New USER_GUIDE section 6b.
   Clearance dues, net amount received and the clearance form are backend modules with no screen yet; the guide says so.
- Backups after noon (owner 9:08:38 AM "النسخ خليها 2 ظهرا", 9:15:44 AM "1"):
   daily 14:00, weekly Sunday 14:30, quarterly 15:00 (scripts/windows/install_backup_tasks.ps1, app/templates/backup.html).
   Failure alert after three missed days is still undecided (question 6 re-asked 9:16:43 AM, no answer in the channel).
   The restore-failure screen shows the pre-restore file path (owner 9:06:29 AM "1").
- Attendance:
   name-clash handling in the fingerprint punch review (owner 9:13:53 AM "1"), odd-punch and short-day warnings (9:12:43 AM "3"), no fixed company rest day (9:13:30 AM) with a note on punches on a registered leave, rest day or holiday (9:16:54 AM "1"), "البصمة الرقمية:" label on the legacy leave import (9:14:21 AM "توصيتك" = option 1).
- Leave:
   tier changes apply from 2027 only (owner 28 Nov 6:32:42 PM "2- تسري من العام 2027 و 2026 كما هي"; latest saved edit of a year wins, 1:25:36 AM "اخر واحد") [SUPERSEDED 30 Nov 2026: the tier schedule now applies from 2026 as well, owner 00:08:51 "2026 كمان", commit bd6597a; see batch 15]; release day after the last work day (9:07:15 AM "1"); sick counter sums register S days and confirmed program-entered sick leave without double counting and warns about program-only days (1207e39 and 778f5d0 entries below).
- Device re-pairing (owner 9:15:02 AM "2", 9:15:25 AM "1", 9:17:11 AM "1"; role chosen at each re-pairing 12:24:56 AM "1"):
   approval page /sync/pairing/pending with an 8-digit fingerprint, approve or reject; sync is off unless SYNC_ENABLED. No link to the page was found in any template.
   New USER_GUIDE section 15.
- 1207e39 (staged, item 2 NOT closed):
   the termination annual-leave decision screen (app/leave_termination_decision.py, app/leave_termination_decision_routes.py, system administrator only, POST CSRF-protected).
   Basis: owner messages 28 Nov 11:23:31 PM to 11:27:09 PM. Its information amount is now basic only / 30. Clearance dues (item 9) are not built on a screen.
- 778f5d0 (sick counter): see above; writer defaults, not the owner's: per-day warning with the count and first five dates, draft and cancelled records not counted, year-boundary clipping.
- 0ee17c9: a change request with an effective date before the hire date is refused with a 400 message (app/main.py).
- Window: closing the app window stops the program (owner 12:33:20 AM "2"); closing a plain browser tab does not. USER_GUIDE section 1 lines 4 and 5.1 updated.
- Not checked by me:
   any test run; screens in a browser; Windows behavior; whether odd-punch and short-day warnings render in the review screen; the sync field restrictions beyond reading their definitions.

## 2026-11-29, Instinct (lane E): HR form screens, local build, not pushed, CI to confirm; not acceptance
- Add system_admin screens for the clearance form and the work-start receipt with Arabic, English and Chinese pages and a two-sided print page (Arabic front, Chinese back). Stateless: nothing stored, no money value changes. Receipt wording and the Chinese clearance labels are provisional. See docs/FORMS_SCREENS.md. Tests: tests/test_forms_screens.py.

## 2026-11-28, Docs: batch 8, guide label for the six-month classification

- USER_GUIDE section 13, termination evidence bullet: the label now reads «أقل من ستة أشهر» or «ستة أشهر فأكثر» (was «أقل من ستة أشهر أو أكثر»), as the screen and the equality rule in aad1d02 define it. No code change.

## 2026-11-28, Docs: batch 7, termination six-month classification, window packaging, decision records (record from commits, tests and Mo's channel; CI to confirm; not acceptance)

- aad1d02: the termination evidence screen now computes the six-month classification from the hire date and the service end (app/leave_termination_evidence.py, six_month_boundary_date). Mo's channel, 23:17:41: the classification must come out automatically. The arithmetic is a writer default, not a Mo decision: boundary is hire date plus six calendar months, day clamped to the last day of the target month; a service end strictly before the boundary is under six months; equality counts as six months or more (not under); a missing hire date, or a hire date after the service end, shows "incomplete" and is never guessed. The screen still shows evidence only. No amount, no deduction. USER_GUIDE section 13 updated.
- f2dcca0: tests only (leave screens adversarial tests, item 2).
- f53661d (item 1 v5, app window): browser lookup also reads the Windows App Paths registry keys, accepted only under Program Files or LocalAppData (app/app_window.py); the app window starts with --disable-background-mode so closing the window can stop the program; if no app window can open the default browser is used, a message says closing the page does not stop the program; a window opened while the program already runs never stops it (a writer default, not a Mo decision, in the code comment); the favicon is added to base, login and recover pages. The commit says Mo decisions 6 and 8 stay open. USER_GUIDE section 1 line updated. Windows behavior is still a CI-machine claim only.
- Decision record, Mo's channel 23:23:31 to 23:27:09 (the replies in between are not Mo's): at end of service there is no fixed annual-leave rule; HR decides the days at settlement; the days come from the employee's remaining balance up to the last work day under the fixed leave rules; once decided they are added to that employee's end-of-service dues; the half-entitlement rule stays for year end only. Mo confirmed the recording option at 23:25:36 ("بالظبط"). This is NOT in the code on ui-overhaul yet: the termination screen still shows evidence only and the code docstring says the annual-leave amount rule is undecided. Implementation is reported as in progress and not pushed. Not added to the user guide until it is in the code.
- The ledger files and notebook decision lines are writer-owned for the ledger; the same decision text is for the writer to record there.
- Not checked by me: test runs.

## 2026-11-28, Docs: batch 6, leave workbench links, legacy evidence in backup, cloud model block (record from commits and tests; CI to confirm; not acceptance)

- 0850941: the leave workbench page ("ملف الإجازات للموظف") shows links to the six leave screens for the system administrator only: month preview, late-year review and legacy import as buttons; manual adjustment, carry grant and termination evidence per employee or completed year. The Arabic placement and names are confirmed in Mo's channel (22:51:27 approval, then 22:51:55 "انت اقترح", the names proposed to him, 22:53:43 "موافق" with a question about button 6, answered, no objection after). The English and Chinese names are writer choices, not Mo's decisions. USER_GUIDE section 13 updated.
- Correction to batch 5: legacy evidence backup scope is now checked. Commit 2e49961 and app/backup_workflow.py: the folder var/legacy_leave_evidence is in the backup archive (LEGACY_EVIDENCE_DIRECTORY line 45, files added at lines 578 to 582, count and hash written to the manifest at lines 561 and 562). Verifying an archive checks each file name equals its own sha256, checks the manifest hash and count, and refuses undeclared legacy files (lines 443 to 460). Restore of this folder copies back only files not already on disk and never deletes from it (lines 725 to 731); this says nothing about the rest of the restore. Encryption: new backups are always encrypted. Without a backup passphrase the run is refused (app/backup_workflow.py lines 507 to 516). The whole ZIP, including the legacy files, database dump and manifest, is written first and then encrypted as one file (lines 570 to 595, encrypt_file at line 593), with AES-256-GCM and a scrypt-wrapped data key (app/backup_crypto.py line 1, encrypt_file at line 280). So the legacy evidence is inside the encrypted payload. Not checked by me: archives made before encryption was required, and test runs.
- 94a52e8 (item 8b): in app/ai_local_config.py a local AI model name that contains "cloud" (Ollama cloud tags run on Ollama's servers) is refused with a warning and the default model is used instead. docs/AI.md also changed in that commit. The commit notes that docs/AI_CONFIG_ROUTING_1747.md could mention the cloud rule; I did not change it. No guide change: the guide has no assistant section.
- d4bc925 adds tests/test_sync_adversarial.py (tests only). be43dcb removes Arabic text that leaked into the English and Chinese balance-type selects and the carry-grant review summary. 308489d (zh i18n test fix) and a5f4e31 (carry edge tests) are tests only. 674dcbc marks ledger item 7 (mobile) cancelled in the ledger files, which are writer-owned and not touched by me.

## 2026-11-28, Docs: batch 5, mobile cancellation marked in notes, window line in the guide (record from commits and Mo's channel; CI to confirm; not acceptance)

- Mo's own channel, 20:37:08: "الغي الموبايل نهائيا" (cancel mobile for good). Marked as superseded: docs/PROJECT_DECISIONS_NOTEBOOK_AR.md lines 47, 174, 175 and 191 (line 191 keeps the desktop and small-screen responsive part), docs/PROJECT_HANDOFF.md line 58, docs/WINDOWS_INSTALL.md line 38. The original wording is kept; a note is appended. docs/CENTRAL_EXECUTION_LEDGER_AR.md and .json are writer-owned and not touched: item 7 (7أ, 7ب) there is for the writer to mark.
- App window: Mo's channel has "موافق" at 20:49:56, a reply to the 20:49:11 message (option 2): closing the app window stops the whole program (background mode later when the other PCs arrive). Confirmed in Mo's channel; not acceptance. A GitHub Windows machine run (46181789118, commit 91c10e1) shows the window opens in its own profile, stays alive, and closing it stops the program. That is a CI machine, not the hotel laptop. The run is a claim from the commit text: the reviewer did not open it, and I did not either. One line added to USER_GUIDE section 1 with that limit.
- Notebook C1 (line 46, runs as a service, does not stop when the window closes) is marked superseded for now by the 20:49:56 decision. C3 (line 49, main device need not stay on) is left unchanged: it is about sync timing, and the conflict with window-close stopping the program, if any, is a question for Mo, not decided here.
- Item 3a: Mo's "2" at 20:43:53 answers the 20:43:10 "decision 1 of 10" message (option 2): confirmed in Mo's channel, not acceptance.
- Sync stage 4c: incomplete employees are hidden from AI, punch review, month-close readiness and close-day preview. Other screens were not checked.
- Legacy import (leave screen 6) keeps the uploaded original at var/legacy_leave_evidence/<sha256>.xlsx. It may hold real staff data. Whether the backup includes this folder is not checked yet, so it is not stated in the guide.
- Not checked by me: test runs.

## 2026-11-28, Docs: batch of pushes 21:06 to 22:07, sync stages 3 and 4, leave screens 1 to 6, app window, forms engine (record from commits and tests; CI to confirm; not acceptance)

- Sync stage 3 (b8bbaab, migration 0088): device pairing and device token, JSON only, no screen, routes only when SYNC_ENABLED is true. Writer defaults, not Mo's decisions: code lifetime 10 minutes, 5 wrong tries lock the code, no token expiry (revoke instead). Open decision recorded in docs/SYNC_DESIGN.md: TLS is not decided; the token travels over plain HTTP, so test on localhost only.
- Sync stage 4a (05c0e45): GET /sync/pull, own-rows pull from the change log, filtered by device role. Stage 4b (8484055): POST /sync/push, one session in one transaction or not at all; edit policy is a writer default (administrator device changes everything except salary, assistant device edits leave records only, finance device read-only). Stage 4c (3788067, migration 0089): an employee created on an assistant device is kept as incomplete, hidden from AI, punch review, month-close readiness and close-day preview until the administrator completes it; service code only, no screen. Sync harness engine in 2d6cbcc is tests. No user guide change: sync has no screen and is off by default.
- Leave screens 1 to 6 (9e30506, c14272f, 2303309, 724a06f, 070ec4a): routes /leave/adjustment/{employee_id}, /leave/carry-grant/{selection_id}, /leave/month-preview, /leave/late-year-preservation, /leave/termination-evidence/{selection_id}, /leave/legacy-import. All are guarded by require_system_admin in app/ and in tests/golden_route_guards.json. Adjustment and carry grant are review then confirm; the other four are read-only, and the legacy import keeps the original file and has import disabled. Added to USER_GUIDE section 13.
- Item 3a (0a7ec12): read-time badge "matches department file" on the HR daily review, no hours, no payroll effect. The code comment cites Mo's reply "2" at 20:43:53; I found that message in his channel, but not the question it answers, so I record the behaviour from the code only. Added to USER_GUIDE section 4.
- Item 1 (9d746d4, 010842e, eb5b217, 91c10e1): the launcher opens the app in its own Edge or Chrome app window (separate profile under var/window-profile), falling back to the default browser. CLOSE_WINDOW_STOPS_PROGRAM is True in the code: closing the window stops the program. The comment cites a WhatsApp reply at 20:49:56; Mo's channel has "موافق" at that time but the question it answers is not visible, so this is documented as the code default, not a Mo decision. Windows behaviour is unproven until the probe workflow runs. Not added to the user guide until it is confirmed on Windows.
- Item 5 (a5a70e5): Telegram login alerts go through a queue sent in the background, with a drain at exit (known limit: it does not run under forced Stop-Process); tests for backup verification failures. Items 2, 4, 10, f00a960 (sick-year source test pin) and restore_lock/acceptance fixtures (39812dd, efb20e4, d894acf, d5d9d2f) are tests or comments only.
- Item 9 (1ae9f1e): forms engine, blank clearance docx template and receipt skeleton, no routes wired, so nothing user-visible and no guide change.
- Not checked by me: test runs.

## 2026-11-28, Docs: pushes 20:22 to 21:06, sync stage 2 hook and local assistant limits (record from commits and tests; CI to confirm; not acceptance)

- 1c189ec Sync stage 2: app/sync_journal_hook.py, installed from app/main.py only when SYNC_ENABLED is true (default false; when off nothing is registered and nothing runs on save). When on, field edits on four tables (departments, employees, leave_types, leave_records) are written to sync_change_log on this device in the same transaction as the business change, so both commit or both roll back; a failed journal write blocks the save. branch_id is never journaled (branches have no uid). New setting SYNC_DEVICE_ID (1 to 64 letters, digits, dot, dash or underscore, default main): with sync on, the main device must be named main and a secondary device must not. No network, no data moves. Limits stated in docs/SYNC_DESIGN.md ("Stage 2 writer defaults"; these are writer defaults, not Mo's decisions): bulk update/delete and raw SQL bypass the hook, scripts that edit these tables in a separate process (backup and restore, importers) are not journaled, discarding a returned session and 30 day retention are not implemented. Tests: tests/test_sync_journal_hook.py (13 test functions) and 5 test functions added to tests/test_sync_stage1_status.py (device id checks).
- ef2dea6 Local assistant (Ollama) limits (writer defaults, not Mo's decisions; changed in app/ai_assistant.py and in app/ai_agent.py, the plan path): model keep-alive 30 minutes, generation timeout 90 seconds (was 30), status probe timeout 3 seconds (was 0.8), fixed sampling options (plan: temperature 0, 4096 context, 1024 tokens; answer: temperature 0.2, 4096 context, 768 tokens). The commit title says "loopback-only hardening"; the loopback pinning already existed (see the earlier local assistant entry), and this commit adds the limits above plus tests/test_g8b_fake_ollama_server.py, which runs the assistant against a fake Ollama server on a loopback socket and includes a test that nothing but loopback was contacted. No real model ran: answer quality, Arabic and Chinese fluency, speed and memory on the hotel laptop are not proven (the test file says so).
- bfad91e Tests only: tests/test_g8a_report_period_bases_pg.py (staff-action and advance report periods, Cairo midnight boundary, payroll report department snapshot on PostgreSQL) and tests/test_g8j_search_settings_language_review.py (employee and audit search, language control, no Arabic left on English and Chinese settings page).
- Not checked by me: test runs. Docs flagged, not changed:
   docs/AI.md and docs/AI_ASSISTANT_ARCHITECTURE.md hold no timeout figures to correct (grep found none); the user guide has no assistant section, so nothing to update there.

## 2026-11-28, Docs: login lockout wording follows the code (3 attempts, 1 hour)

- app/login_security.py has FAILED_ATTEMPTS_LIMIT = 3 and LOCKOUT_DURATION = 1 hour, and the locked-out message carries the wait in minutes (LOCKOUT_MINUTES). Mo chose "3 attempts and 1 hour" (his WhatsApp reply "2" at 2026-11-28 18:26:28 EET to the 18:12:46 question, and his earlier voice note of 2026-11-26 19:12:40 EET, wamid.HBgMMjAxNTAwMDY5Mzc1FQIAEhggQTVBNjVDRERBMTRGRUJEOERBMkI1NzBGNjVGOTk3MEUA: every three failed attempts lock for one hour, per employee, replacing the earlier two attempts and two hours; both read from his own channel). The CHANGELOG entries of the November 22 hardening batch that say "two failed attempts, two hours" describe an earlier state and are kept as history; the current rule is 3 and 1 hour.
- USER_GUIDE.md section 1 step 3 and docs/ACCEPTANCE_CHECKLIST_AR.md (lockout line) now say 3 attempts and 1 hour. docs/LAPTOP_TRIAL_CHECKLIST_AR.md already said so.
- Not changed: docs/PROJECT_DECISIONS_NOTEBOOK_AR.md and the ledger files (owned by the writer) may still hold the old 2 and 2 hours wording; check them.

## 2026-11-28, Docs: batch of pushes 19:38 to 20:20 (record from commits and tests; CI to confirm; not acceptance)

- 3f74000 Leave page: new column "مرضية سنة" (sick days this calendar year) with an alert column at the 90 and 180 day thresholds and a one-line warning of sick days without a medical certificate. Display only: app/leave_sick_counter_view.py reads register entries coded S and writes nothing, rejects no day, sends no alert, and does not touch balances or payroll. Thresholds come from the owner default policy because the leave page has no selected policy version (writer default in the commit, not a recorded owner choice). AR, EN and ZH text; tests/test_leave_sick_counter_column.py (4 tests). Not verified here: the test run.
- 071ab49 Three item 4 payroll tests on synthetic data: assistant payroll approval needs the separate review receipt and a fresh snapshot (tests/test_g4_item4_ai_payroll_two_step_pg.py); one full October month checked against a hand calculation with a 400.00 shortfall carried to November (tests/test_g4_item4_full_month_manual_oracle.py); a 900 installment advance deducted one part per run over three runs and closed only after the third (tests/test_g4_item4_installment_advance_three_runs.py). No app code changed.
- d657b20 Device sync stage 1: settings SYNC_ENABLED (default false) and SYNC_DEVICE_ROLE (main or secondary, default main). Only when enabled, GET /sync/status exists for the system administrator and shows the device role and restore epoch. No data moves and no sync table is read or written. b7729d8 adds that route to the golden route-guard matrix (require_system_admin). The Python CI job was red from d657b20 until b7729d8 (the new route was missing from that matrix; reported by the reviewer's CI check, not checked by me).
- 7c1996c Chinese PDFs (payslip, reports, custom report) now embed the bundled Droid Sans Fallback font for Chinese text and use the Latin font for digits and letters, instead of the non-embedded STSong-Light font.
- Earlier same day, test-only: a4453e5 chained synthetic run of leave cash into payroll, 39ad0f9 completed-year baseline guard message pinned.
- User guide: section 13 item 1 and section 14 item 1 updated for the sick counter (see USER_GUIDE.md).

## 2026-11-28, Instinct: sync pure modules, rules, pairing, test harnesses (CI to confirm; not acceptance)

- New pure modules app/sync_rules.py and app/sync_pairing.py, an optional received_at on SessionOps, and randomized and guard test harnesses. They are not wired into any route, screen or startup path, so no visible text or behavior changes.
- Independent reviewer cleared the five diffs by sha256 (rules-v4, harness-v2, pairing-v3, received-at, guard-v2). This entry is a record, not an approval.

## 2026-11-28, Instinct: attendance adjustment form for a closed month (CI to confirm; not acceptance)

- New card on the staff-actions page: an attendance mistake in an earlier month is corrected in the current month, with no attendance reopen. HR picks the employee, the month, the type (days counted by mistake = deduction, days missed = addition) and the number of days (half days allowed); the suggested amount is days x basic salary / days of that month, HR can edit it, a reason is required.
- It creates a normal draft staff action (category attendance_adjustment) labelled retroactive for the attendance month, so approval, the month rules and the draft refresh work as for any entry. The reward and sanction type lists are unchanged.
- Mockup shown to Mo and answered "موافق" at 2026-11-28 10:47:13 EET (WhatsApp, read in meaning); this entry is a record, not an approval.
- AR, EN and ZH text added; the route is in the golden guard list with the same guards as POST /staff-actions.

## 2026-11-28, Instinct: entries approved while the month is a draft join the draft (CI to confirm; not acceptance)

- A bonus, deduction or installment that becomes approved while its month's payroll is still a draft or reopened is added to that draft: the staff action is linked to the run, and the item's reward, sanction and advance deduction are rebuilt, then the net is recomputed (Mo's text of 28 Nov 2026 10:46:41, option 1, read in meaning). It also runs when the run is approved. Items that already hold a payment are not touched.
- At approval, an approved entry of that month whose employee has no item in the run moves to the next month with the original month as the retroactive label and an audit row; nothing is lost.
- tests/test_payroll_routes.py now expects the late reward to be in the net (8452.60).

## 2026-11-28, Instinct: late entries and the advance payment date (CI to confirm; not acceptance)

- Advances: HR enters the real payment date when confirming; its month decides the first installment month. A date in month M is accepted until the whole 5th of the next month; after that, or when M's run is approved or closed, the first installment goes into the current month with a required reason and a retroactive label. Future dates and dates before the request are refused. Unpaid approved schedules move at confirmation; used installments never move; the regular-advance limit is re-checked in the real month. The HR's date is stored and audited as HR's claim.
- Bonuses and deductions follow the same rule at create and approve (app/open_month.py); migration 0085 adds the nullable columns. Labels are stored but only shown on the advance confirmation banner so far.
- Fixed translated messages for the new advance refusals.
- Installment advances: HR may start deducting 0 to 2 months after the placed month (never earlier); regular advances refuse a delay. The delay is audited with the entered payment date (Mo's text of 28 Nov 2026 03:46:24, read in meaning; the 2-month maximum is his text of 10:26:41).

## 2026-11-27, Instinct: sync core part 1a, the append-only change log (not sync, not acceptance)

- Migration 0084 adds the table sync_change_log. It adds no column or row to any business table. app/sync_change_log.py writes and verifies it (per-device counter, hash chain, canonical UTC time, main_seq stamping, export of the new value only). Nothing in the product calls it yet.
- app/sync_apply.py (sync core part 1b-i): a pure decision step for one incoming device session. It plans, writes nothing and is not called by the product. A change to a field the role cannot see returns the whole session with a warning naming that change (Mo's 22:27 voice note on Rule 6, in meaning); duplicates are no-ops; a broken counter or hash chain is refused; same-field, delete-against-edit and edit-on-deleted go to a conflict list. It requires an explicit edit policy, because edit rights per role are not decided.
- `/attendance/manual` and `/attendance/{id}/approve` now show a known business refusal (for example a missing reason) as a translated sentence in the page language, where they showed the internal code. A refusal that has no translation is shown as before.
- A bad date or time sent to `/attendance/manual` or `/attendance/{id}/approve` now returns a fixed message in Arabic, English and Chinese instead of Python's own error text. Nothing else about those routes changed.
- The schema head is now 0084_sync_change_log; the three tests that pinned 0083 as the head now pin 0084.
- Design additions and open items: docs/SYNC_DESIGN.md section 8. Mo's 21:22 voice note is worded there as it was said, not as a yes to a specific scope.
- Review status: not claimed here.

## 2026-11-27, Instinct: changelog catch-up for the pushes since the cleanup B entry (facts from commits and CI runs; not acceptance)

Review status: this entry makes no claim about independent review of any listed push. The Windows adapter b87a4bf was pushed after Mo's WhatsApp answer of 2026-11-27 03:50:39 to the 02:46:32 question that listed it as item 1 (Windows fingerprint reader), together with b5e8cea and the move of two old probes to the branch.
Earlier pushes (details in `git log`, listed because they had no entry): b87a4bf Windows Job Object adapter for the parser gate (8 Windows-only tests pass in CI); b5e8cea g4 test fix; 5ad820f 11 CI sessions, pins, CRLF `-text` rules, ratio contract 1.35 to 1.45 and decision notebook C9a to C9f; acfda4b CI job timeout 105 minutes and an MSYS2 poppler step; 2b91f15 UTF-8 in the pdftotext tests; affd06b windows_parser_rev9 runs from its own folder in the extra test groups workflow.
Later pushes on ui-overhaul, made under Mo's standing note (WhatsApp voice note 2026-11-27 07:27:33, wamid.HBgMMjAxNTAwMDY5Mzc1FQIAEhggQTUyNUJGRTU4MUFBRjJERkVFNkNFMERFRjAyM0QxMDgA):
- 3775a3e: `display_days` handles exact fractions. e834c15: the approval page shows the exact fraction plus a display-only decimal; adds docs/OPEN_ITEMS.md.
- 1c6fe39: PG acceptance tests run in CI (pg-acceptance.yml, scripts/run_pg_acceptance.sh). 21ba79e: the month review test writes captures to tmp_path.
- 45ae139: housekeeping (stale report-email settings removed from .env.example, alembic path_separator, split_bilingual wrapped in main(), fetch-depth 0 for the ordinary-ac1116 workflow, -text for windows_parser_rev9). 5eb85e3: migration 0035 downgrade refuses to delete named accounts, rotated-archive check requires a synthetic_ database, advance approve/reject/paid lock and re-read the row. e25f864: security roster department rule matches the attendance history rule. 304c126: CI test that a fresh database holds no business rows. 4564014: follow-ups and what setup seeds.
- 69cffeb: new installs default to APP_ENV=production with ALLOW_INSECURE_LOCAL_COOKIES=false; a setup rerun skips the administrator step when one exists. bdd8bce: setup installs only from the hashed requirements.lock (Python 3.11), with a Windows install check workflow. ddb3e8d: three-device sync design and test plan (nothing built). e610abd: unused imports and duplicates removed, pyflakes CI gate.
- The ordinary-ac1116 measurement run 46024337299 on 45ae139 read the reviewed archive from git and then refused with "ACL readback differs" (measurement only, product not activated); that is a Windows result, not an infrastructure fault.

## 2026-11-27, Instinct: move the two oldest one-off Windows probes to the branch "مهملات" (nothing deleted)

- Moved off ui-overhaul: .github/workflows/windows-lpac-probe.yml, .github/workflows/windows-policy-controls.yml, verification/windows_lpac_probe/ (3 files) and verification/windows_policy_probe/ (4 files). They stay available at the same paths on the branch "مهملات", created from the commit just before this one.
- Reason: no test, document, installer script or other workflow refers to them (checked by search), so removing them changes no test and no behavior. Mo's WhatsApp reply of 2026-11-27 02:41 chose this smaller cleanup first; the larger probe group waits until the Windows parser is fixed.
- Not acceptance of anything.

## 2026-11-26, Instinct: second ETW trace result (inconclusive)

- Result of the second run (head 2c6b56c, run 45786648985, job 139794976377): capture complete (364,033 events, 0 lost, ETL 32,505,856 bytes), child result unchanged (exit 122, refusal_error=5, worker 0xC0000022), 4 child PIDs found, 0 denied events matched by the analyzer. The printed image-load and exit lines contain only the XML header (cut at 400 characters), so no object name and no ExitStatus were captured, and the analyzer's ability to match the NtStatus text is unverified. Cause not established. Inconclusive. Both approved runs are spent; no rerun without a new approval from Mo.

## 2026-11-26, Instinct: second bounded ETW trace packet (design by the independent reviewer; Mo's second single run approved by voice 10:42:43)

- Diagnostic only, disposable runner, no downloads, no rerun. Capture narrowed to process, img, fileio, fileiocompletion (thread, file rundown and registry dropped), buffers 64-256 x 1024 KB, cap 48 MB, ETL size printed at stop. The full tracerpt event-count table (max 120 lines of 160 chars) is printed so the dominant providers and lost events are visible. The analyzer is rewritten to stream one record at a time (2 GB and 420 s caps, bounded memory, bounded IRP map) and prints the last 40 image loads, exit records, per-event counts and denied events matched to their open by IrpPtr. Unverified here: logman keyword and buffer options, tracerpt XML field names, runner behavior. A result can still be inconclusive.

## 2026-11-26, Instinct: tests and isolated modules batch, purity fixes, backup fsync (credited authors; all characterization, none is acceptance)

- Record the first ETW trace result (head a8012a2, run 45784883642, job 139789033950): capture worked (618,091 events processed, 1,955 lost), the child result matched earlier runs, the session was stopped and verified gone, and analysis was refused because the XML dump was over the 400 MB cap. No denied-event reading exists. Cause not established. Inconclusive.
- Add tests only, characterizing current behavior (authors: the payroll, leave, mobile and reviewer agents, relayed by the coordinator; reviewed independently): g4 payroll month and chain on real PostgreSQL, 5ت restore-security tests on real PostgreSQL (not covered: pg_dump/pg_restore, schema swap, rollback, HTTP route), 9ت restore interruption tests, 4أ separate-confirmation pins, 3ب/3ت/3ج/2ب/2ز extra tests (some assertions are STATIC source-text pins, not behavior coverage), 2ب carried-cycle PG test (cash-out and expiry of an expired carry are refused until usage is attributed per day), 5أ route matrix (static, declared guards only) and 7ت firewall subnet test (a Python MODEL of the script, the script was not run).
- Add unwired isolated modules: app/leave_sick_rolling_window.py (sick year = calendar year, source: Mo's WhatsApp voice 2026-11-26 10:36:04), app/leave_cash_payroll_view.py (read-only view of cash-out, no payroll consumer exists), app/sync_visibility.py (per-role column allowlists following current route access, not a confirmed policy; OWNER_QUESTIONS kept in code).
- 9ت backup: fsync the archive before os.replace and the directory after. The directory fsync is best-effort and a no-op on Windows, so no full power-loss durability is claimed there. The "Owner decision (November 2026)" text in the code is repo text, not user evidence.
- Language purity: EN/ZH catalog entries (wording not yet read by a native reader), list separator helper, translated 403 prefix, report-builder labels. Arabic output is unchanged except one message: the duplicate-employee 409 now shows an Arabic field name (الرقم القومي / رقم البصمة / رقم الباسبور) instead of the raw column key.
- Findings (not changed): the payroll item update form resets unposted fields to 0, including lateness_deduction; no payroll consumer of LeaveCashOut exists (2ذ needs owner decisions: where cash appears on the payslip, whether a run must consume it before approval, rounding per receipt); restore runs no post-restore check that leave balances, receipts or payroll totals still verify; an archive-only account keeps its old password hash on the row and is protected by the lock and pending_credential_reset flag.
- Ledger corrections (code facts): the settlement year is calendar (leave_policy_edit.py:28); the performance-bonus source is covered by test_overtime_production_basis; old monthly overtime is guarded (overtime_day_award.py:220, payroll_workflow.py:493). Sources for what Mo said: cash days are computed on 30 days always (WhatsApp 2026-11-23 19:01:20, wamid ...QTU2OUEzNUQ0QTdBNzMwRThFRDFDRDc0N0ZGM0QxNjgA); cash-out and overtime use basic plus performance bonus only, other bonus names excluded (2026-11-23 19:18:47, wamid ...QTUxQzExQ0ZCOTZEQkZDNDMwRkQwMjQ5NTJEOUQ0MEQA). That the 25% question belongs to 4ب is the author's note, not a statement by Mo.
- Open owner questions (5أ): the assistant manager cannot open the employee list; finance can download attendance import files. Open (9ت, design only): BaseException mid-swap, history-append failure after a successful restore, photo directory deleted before copy.

## 2026-11-26, Instinct: forwarder probe result and bounded ETW trace packet

- Record the forwarder-probe result (commit 778196c, run 45782515063, job 139781154278, as read by the log reader): 4 targets, all full loads succeeded, baseline python314.dll load and both full-path loads failed, exit 0x2000000F, cleanup verified. Pre-declared reading: forwarders and search path excluded, instrument exhausted. No cause named, no acceptance.
- Add one independently reviewed ETW trace diagnostic of the real stage (unchanged python.exe, worker and nodebug flow) through built-in logman/tracerpt on the disposable runner only: pre-launch refusal if not elevated or another kernel session exists, session stopped right after the qualify call and in finally with verification, 64 MB cap, read-only text analysis with bounded output. No downloads, no system file copy, no ACL/registry/system change, launcher, watchdog and AAP unchanged. Portable tests only; Windows, logman and tracerpt output format unverified. One run, no rerun.

## 2026-11-26, Instinct: bounded forwarder probe packet (design by the independent reviewer)

- One bounded investigation of the python314.dll denial: runner-side read-only dumpbin text parsing to list forwarded-to system DLLs (depth 3, cap 20, fixed order), then a kernel32-only probe image that does full-resolution loads of each target and two full-path loads of python314.dll with different search flags. The parse is guarded by pinned per-DLL named-import counts and the export header name count, and refuses before launch on any difference. Interpretation rules are fixed in the decoder before the run. One launched run, no rerun, no ETW, no system file copied, nothing in System32 or the registry written. Portable tests only, MSVC and Windows unverified.

## 2026-11-26, Instinct: final probe result, option A and year-2 composition test

- Record the final dependency-probe result (commit d6d922a, run 45777908685, job 139765972747): compile ok, all 7 top-level loads ok, python314.dll loaded last failed with GetLastError 5. The cause inside python314.dll load is not named. Diagnostic only, no acceptance.
- Record the decisions separately from facts: at 10:01 the owner said to pick the safest option, and A was chosen (Windows operational parser stays off and fails closed, parsing on the Linux/other path); at 10:09 the owner said no other device exists and the laptop must read alone; at 10:11 the owner approved ONE further bounded experiment. No loosening of any protection. No code change: the posix-only gate and its fail-closed tests are unchanged.
- Add tests/test_l8_year2_composition.py: year-2 net, recorded completed-year v1, carry expiry, annual cash settlement and post-cash v2 compose exactly. Test only, no app change. Independent review ran it once on PostgreSQL 16 (py3.10 shim) and passed. It does not pin the cap branch when the net exceeds half the entitlement.

## 2026-11-26, Instinct: bounded dependency probe observation (final instrument)

- Record the startup-probe result (commit afb04d7, run 45776968973, job 139762852947): exit 0x200147F8. Step 1, a full LoadLibraryExW(python314.dll) with import resolution and DllMain under the container, failed with GetLastError 5. Steps 2 and 3 follow from it. BCryptGenRandom, reads of python314.zip, python314._pth and candidate_worker.py, and the three std handle types all succeeded. The failing dependency is not named. Diagnostic only, no acceptance.
- Add one independently reviewed final probe: kernel32-only full-resolution LoadLibraryExW plus FreeLibrary of each direct dependency of python314.dll (version, ws2_32, advapi32, vcruntime140, api-ms-win-crt-runtime, api-ms-win-core-path, the other 11 crt API sets), then python314.dll last. Interpretation rules are fixed in the decoder. Security settings, AAP opt-out, account lock and System32 ACLs unchanged. No ETW, no staging of system DLLs. Portable tests only (45 passed), MSVC and Windows unverified.
- One observation, then no further instrument. The next step is an owner architecture decision with options.

## 2026-11-26, Instinct: bounded startup probe observation

- Record the loader probe: 9 of 9 first-level Python dependencies map in the container (exit 0x200001FF), so a file-read denial at that level is not what stops them. Python startup itself remains unproven.
- Add one independently reviewed startup probe: kernel32-only image that loads python314.dll with imports and DllMain, calls only Py_GetVersion, BCryptGenRandom, reads three stage files and checks std handles, returning a step mask and first failing step in the exit code. Security settings unchanged, no ETW. Portable tests only (47 passed); MSVC and Windows unverified. One observation, then stop.

## 2026-11-26, Instinct: bounded loader probe observation

- Record the substitute exit77 positive: a kernel32-only image starts and exits 77 through the same launcher/AppContainer path, so the earlier 0xC0000022 is tied to Python startup, cause not located.
- Add one independently reviewed measured probe: kernel32-only LoadLibraryExW(DONT_RESOLVE) over a dumpbin-computed name list, returning a bitmask exit code. Security settings unchanged, no staging of system DLLs, no ETW. Portable tests only (42 passed), MSVC and Windows unverified. One observation, then stop.

## 2026-11-26, Instinct: fix substitute exit77 compile

- The substitute exit77 job failed at compile (C4702 under /WX) before any launch, so no observation was consumed. Make the entry `void` with no statement after ExitProcess(77). Flags unchanged. One more attempt only.

## 2026-11-26, Instinct: bounded substitute exit77 diagnostic

- Record the entry77 Windows result: child status 0xC0000022 (not 77), same as the earlier native run; inconclusive, no cause claimed; trusted cleanup and profile/root removal confirmed.
- Add one independently reviewed packet that replaces python.exe only in a derived runtime copy with a pinned kernel32-only ExitProcess(77) image. Launcher, watchdog, ACLs, canonical stager, original worker and product are unchanged. Signature/version checks cover the acquired original, not the substitute.
- Portable controls only: 14 new plus 15 existing passed; independent review executed 42 and read the rest. MSVC compile and Windows load are unverified. No adapter, security or hotel acceptance. One observation, then stop.

## 2026-11-26, Instinct: bounded entry77 diagnostic packet

- Prepare one independently reviewed source-copy diagnostic with an import-free marker worker, unchanged canonical stager and native/security inputs, owned-root guards and strict existing process-time/postresume capture.
- Portable controls only at publication: 73 passed; independent 30 passed plus static review. Marker77 is positive changed-copy entry evidence only, negative inconclusive. No operational adapter, security or hotel acceptance.
- Record the separately completed Windows g8a all-seven qualification and its isolated-order/cleanup evidence limits in the Arabic notebook and ledger.

## 2026-11-25, exact monthly leave and source-bound release

- Exact one-ledger rational amounts, immutable monthly earning and held/release/usage, HR signed review and confirmation with exclusive-first transaction guards.
- Bounded evidence and incomplete cross-year/correction scope: docs/EXACT_MONTH_LEDGER_1764_CANDIDATE.md.

## 2026-11-25, Instinct with Muse-origin candidate: typed snapshot codec

- Adopt the isolated Muse-origin standard-library canonical typed codec and its78 portable regression nodes. Instinct independently reviewed and repaired huge-number controlled failures and Python3.11 subsecond-offset datetime roundtrip, adding17 regression nodes.
- Preserve source provenance and bounded independent review. Final shared codec/UID/snapshot selection123pass. No codec callers, journal, authorization, device channel or live sync activation.

## 2026-11-25, Instinct: explicit internal UID snapshots

- Add a SELECT-only explicit-field internal snapshot for the four existing UID entities, joining parent UIDs without ORM row loading or default-all export. No role policy, network, route, revision journal, apply or business-data change.
- Add sixteen actual migrated-PG cases and qualified caller authority/transaction limitations; final focused selection28pass with independent exact-source static review.

## 2026-11-25, Instinct: preserve typed text in XLSX exports

- Integrate the independently reviewed minimal formula-safety candidate in HR/custom workbook final saves. Formula-typed values become literal strings; numbers, dates, booleans and calculated values retain their types. No database, role or report-policy change.
- Add nine regression cases and qualified historical review dispositions, with exact shared-tree155pass and separate migrated-PG/LibreOffice evidence limits.

## 2026-11-25, Instinct: existing login-gate regression and protection limits

- Add actual migrated-PostgreSQL HTTP/CSRF concurrency tests for the existing login advisory gate, persisted two-attempt/two-hour lock and single audit event. No product authentication/policy change.
- Document the bounded evidence, archive-versus-live-database encryption protection and unresolved Windows scheduled execution-path trust checks. No ACL, task-account or crypto redesign.

## 2026-11-25, Instinct: monthly period history and evidence truth

- Include former employees with monthly record evidence and show current service status without changing custom defaults, state/date filters or roles.
- Render existing comparisons or disclose their unavailability; distinguish absent approved payroll evidence from zero and remove unsupported unresolved-day zeros from approved-only monthly sections.
- Clarify chart employee-day counts and missing-payroll gaps, add matching locale notes and keep like-for-like tables together. Preserve unresolved audit leads with explicit dispositions. Targeted mixed SQLite/migratedPG qualification only.

## 2026-11-25, Instinct: literal and bounded local AI employee reports

- Escape literal name substrings, preserve exact code priority and deterministic five-person selection with truthful overflow warnings in all six report families and AR/EN/ZH.
- Never widen unresolved individual attendance to other people. Keep ordinary general-register questions general and explain failed text matching without claiming a person does not exist. Retain documented limited grammar rather than guessing names.
- Correct smart-scan labels for leave drafts and pending-or-approved advances without changing predicates, permissions or business state. Targeted migrated-PG and SQLite qualification only, not real-model or hotel-device acceptance.

## 2026-11-25, Instinct: controlled local AI input and approval boundaries

- Reject malformed action types, missing required executor keys and whitespace-only required values before review. Keep optional executor defaults. Preserve null edit fields as unchanged and omit them from proposed changes.
- Treat fingerprint references as stripped text, preserving leading zeros and existing50-character model limit, rather than generic integer foreign keys. No blank-clearing semantics added.
- Reject malformed review receipts before lookup; retain actor/token/plan binding. Normalize OSError model failures and malformed command JSON to controlled errors; request model status in the selected language.
- Add synthetic and migrated-PostgreSQL parity/atomicity plus authenticated route regressions. No real-model, full language-purity or absolute transport-closure acceptance.

## 2026-11-25, Instinct: exact monthly leave charge totals

- Keep monthly detail and all-status aggregate charge totals as exact Decimal values using the existing bounded leave arithmetic, independent of ambient precision/traps. Preserve the custom report and default aggregate legacy behavior. No ledger or payroll effects.
- Add fractional/start-month/status/all-worker regression, rendered aggregate paragraph identity exclusion in AR/EN/ZH and a direct writer negative-opening no-ledger/no-audit regression. No unknown-status fallback or new role permissions.
- Record current Claude short-task/new-chat and no-duplicate-team-task owner instructions in the maintained notebook.

## 2026-11-25, Instinct: current-entry status correction

- Correct stale README daily-overtime status and label old CI results as historical, not current acceptance. Refresh the source publication chain and keep isolated UID preparation separate.
- Record the owner-backed four-stage work order and distinct peer-model review request in the maintained notebook. Documentation only; no new feature, schema or permission change.

## 2026-11-25, Instinct: maintained project decision notebook

- Preserve the corrected Arabic decision register, seven-group remaining-work index, full91-item history and timeline in one canonical project document, with source gaps and acceptance limits intact.
- Record ongoing owner-requested maintenance and partial-supersession rules. Correct recovery-code chat prohibition, reject negative manual opening balances and retain the isolated UID1687 qualification boundary. Historical access descriptions do not settle the unresolved field-policy matrix.
- Point README, current status and historical ledger to the notebook. Documentation only, no permissions, schema, runtime or hotel-device acceptance changes.

## 2026-11-25, Instinct: shared operator leave recording and overlapping-create protection

- Apply the owner's existing no-request workflow: remove the request-only72-hour notice gate from operator leave recording, including historical entries. No employee/department-manager submission flow or new permissions.
- HTTP and local-AI draft creation use one service with existing caller-specific audits, validation/error surfaces and caller-owned transactions. Draft creation does not debit balances.
- Serialize overlapping leave creates per employee using PostgreSQL FOR NO KEY UPDATE, with consistent table intent ordering against the existing AI gateway. Preserve integer IDs, confirmation/cancellation and balance history.
- Add actual disposable-PostgreSQL cross-entry, rollback and gateway-lock-order regression with backend wait evidence and negative control; targeted integrated qualification recorded in current source status. This is not whole offline sync, global concurrency or hotel-device acceptance.


## 2026-11-25, Instinct: monthly leave status and historical employee reporting

- Monthly leave PDFs show confirmed, draft and cancelled records in separate sections; assistant aggregates remain identity-free and split by type/status. Employees with overlapping leave are included with their current active/left status. Custom report defaults and approved payroll/attendance filters are unchanged.
- Cross-month calendar days remain clipped, and recorded charge days appear once in the leave-start month. Reporting does not execute balance deductions.
- Monthly AR/EN/ZH labels use stored leave-type translations, localized missing/unknown markers and distinguishable missing-type IDs. Chinese monthly PDFs embed an unmodified licensed Droid font with mixed-script fallback; custom Chinese PDF portability is not changed.
- Targeted developer qualification, source and visual limits are recorded in docs/CURRENT_SOURCE_STATUS.md. No Windows, hotel-device, whole Item2/4 or isolated0066 acceptance follows.


- Ask the local command-planning endpoint for JSON format, matching the existing local query path. Keep strict JSON parsing, action/value validation and the human approval gateway unchanged. No prose-wrapper extractor.
- Add scripted loopback HTTP request-contract and malformed-output tests. The exact candidate plus the existing AI suite passes 151 tests with 4 skips under the configured migrated PostgreSQL guard. This is fixture and application regression evidence, not a real-model behavior, model installation or whole-AI acceptance claim.

## 2026-11-25 - Recovery gate fixture import-order repair by Instinct

- Patch the legacy recovery-gate fixture at the helper's actual unwrap lookup instead of its original definition module, so early helper imports do not bypass the fake. All five original behavioral tests and assertions remain unchanged; no product, configuration or skip changes.
- Reproduced the old relevant order as one failure / 13 passes. On the actual repository bytes, the corrected helper-then-gate order passes 14 tests, and the broader gate, real-crypto proof, recovery and hardening set passes 22. This is not a Windows parser fix or a green whole-suite claim.

## 2026-11-25 - Windows restore procedure correction by Instinct

- Use the project .venv interpreter explicitly in PowerShell restore examples, matching setup/start scripts; activation is not required. Stop the running app before recovery as an operational precaution.
- Distinguish normal setup's current-target-admin login from the separately provisioned accountless one-use proof path. Archive-only accounts require re-enablement and password reset; re-activation alone is refused. Do not delete accounts to reach the accountless path.
- Align the Windows acceptance restore example with the same interpreter and configured-target prerequisite. Historical changelog commands describe their earlier version, not the current procedure.
- Keep the archive-era active-encryption limitation explicit. Documentation only, source/script checks only; no Windows run, hotel-device or whole-project acceptance claim.

## 2026-11-25 - Current source index correction by Instinct

- Point the operational index to published recovery commita9fb08b1 and0065 schema. Keep the unpublished0066 assertion candidate and held admission dependency separate.
- Record exact recovery and internal-slice verification boundaries, without treating source-only review as runtime acceptance. Historical archive recovery remains an open evidence gap, not a first-step blocker for independent work.
- Documentation only. No new product, permission, device or whole-project acceptance claim.

## 2026-11-25 - One-use disaster recovery login proof by Instinct

- After an encrypted restore into an accountless target, allow the exact validated newer recovery record used to open the archive to prove possession once. Keep the account password, sensitive-action throttle, forced password change and recovery-code regeneration restrictions. Login and account recovery consume the proof only with their complete successful transaction.
- Keep the active backup encryption record at its documented archive-era value. New proof stores only a bounded public wrapped record and digests, not the supplied phrase or raw key. Corrupt present proof fails closed; absent proof preserves legacy behavior. No new route, admission layer, lock or migration.
- Developer qualification:77 targeted tests passed,2 warnings, mostly SQLite/handler fixtures, plus one dedicated real PostgreSQL source/target archive restore and distinct-key forced rollback test. Independent review read source/hashes, not runtime. This is not whole-project, Windows, external-media or hotel-device acceptance.
- Clarify configured target encryption prerequisites and remove the unsupported technician-reset promise. Normal setup with an existing administrator keeps the current-credential restore path; the one-use proof is for the accountless disaster path only.

## 2026-11-25 - Bounded daily overtime follow-up by Instinct

- Fix English/Chinese dynamic daily-review labels and unavailable-review error text. Suppress the source warning when proof is valid; use a read-only notice when proof is unavailable on noneditable runs. No new layout, history link or reopen permission.
- Align guide/checklist terminology and preserve historical CI references as historical evidence only. Remove optional hardcoded test screenshot output.
- Targeted final candidate:31 passed,19 warnings on Python3.11.18. Four runtime/test file hashes unchanged before/after tests and fixture rendering, not a whole-source claim. Independent source/log/pixel delta review found no remaining concrete blocker within this scope; reviewer did not run tests or certify Chinese semantics.
- Separate earlier encrypted archive fixture preserved seeded-attendance daily receipts/correction chain/monthly items through restore and one forced rollback. It did not execute original-file import/reconciliation. No new mobile/native/hotel-device acceptance or whole Item2 completion claim.

## 2026-11-25 - Narrow local-model transport correction by Instinct

- Ignore environment/registry proxies for the local AI client, refuse redirects and validate http/https plus all resolved loopback addresses before opening. No network configuration, new framework or HTTPS restriction.
- Seven local canaries plus existing AI/gateway/UI/HR/i18n tests:68 passed,2 deprecation warnings on Python3.11.18. Same canaries before correction:5 failed,2 passed. POST307 was already fail-closed. Synthetic local listeners only; no observed real-use disclosure is established.
- Localhost resolution check and connection remain separate, so this is not absolute egress closure or whole Item6 acceptance. Source patch exactly matches independently reviewed SHA25664129874ba2d4533fe511bdd8c20d9f493abfc91878e408f5fa2681b787b74df.

## 2026-11-25 - Daily overtime review source checkpoint by Instinct

- Add authenticated, source-bound manual daily review with explicit confirmation, append-only corrections, 8/9/12 hourly-rate divisors and explicit monthly aggregation. Basic plus performance basis, monthly sum of unrounded day amounts rounded once. No automatic awards.
- Add additive0065 receipt/award migration with immutable predecessor scope, stale source/session/restore checks and serialized review/monthly/AI lock ordering. Preserve finance payroll access without finance leave-ledger writes or assistant payroll access.
- Protect paid/closed snapshots, mixed paid/unpaid reopen and corrected historical payment chains. Approval/close require fresh sources; installment recording uses frozen proof without re-reading mutable attendance. Unpaid monthly-only bypass is refused.
- Owner-selected stacked Arabic/English/Chinese desktop/mobile review preview inspected. Developer qualification spans five disjoint runs:1775 passed,44 skipped of1819 collected nodes; mixed PostgreSQL/SQLite, not one full-suite run. Independent source/artifact review accepted bounded backend, not independent runtime/native/hotel-device acceptance. See CURRENT_SOURCE_STATUS for exact limits.

## 2026-11-25 - Reviewed inert1102 replacement by Instinct

- One separately reviewed/approved replacement attempt. Exact1102 source corrects win32file reparse-flag namespace and definite lstat absence checks. Previous1057 attempt failed preflight before create, no native ACL/service/probe acceptance. No product install/start or fallback.

## 2026-11-25 - Reviewed inert installer experiment by Instinct

- Add exact independently reviewed1057 source and single disposable Windows CI attempt. No product install/start, database/TLS/network settings or generalized installer readiness. Fixed stopped/disabled inert fixture, restricted-token approximation, retained-ownership rollback and absence checks.

## 2026-11-25 - Distinguish unqualified parser platform by Instinct

- Valid operational parser requests on non-posix platforms now return a distinct platform-readiness refusal before subprocess launch. Boundary stays closed; no Windows parser adapter or fallback enabled. Review/month-review use existing no-store503 error response with Arabic/English/Chinese message.
- Add input/platform/localization checks and migrated review zero-effect regression. Shared missing Windows adapter explains the broad48failures, not48independent defects. This improves diagnosis only; parser acceptance and Item1 remain open.

## 2026-11-25 - Qualify normal native landscape choice by Instinct

- Disposable report fixture selects the exact native Landscape radio once and verifies selection before unchanged normal readiness/scroll captures, then Cancel. No product CSS change, physical print or persistent user-device setting. Previous portrait6employee content case remains qualified; landscape result awaits visual inspection.

## 2026-11-25 - Bounded native preview observer repair by Instinct

- Native UIA tree may replace elements while preview opens. Snapshot each entry type/name once and skip only ElementNotAvailableException, keeping original deadlines, normal readiness waits, exact Cancel identity and no-print behavior. No product or print CSS change. Follow-up visual qualification pending.

## 2026-11-25 - Native print flow refinement by Instinct

- Six-employee actual preview established full component inclusion but exposed grid fragmentation and excess card spacing. Use print-only block flow with compact unframed cards and readable 11px main / 10px component text. Do not force PDF sheet count or alter native paper settings. Comparison shows actual selected scope rather than a fixed all-employees caption.
- First six-employee native run passed export byte parity and unchanged financial/session/audit/cleanup checks. Follow-up visual qualification still required for this refinement.

## 2026-11-25 - Selected paper option 1 and shared content by Instinct

- Paper payroll output includes all 16 components beneath each employee in paired lists, independent of collapsed screen controls. Custom PDF uses the same arrangement instead of a wide appendix. Shared scoped component/comparison/optional membership/signature policy; ordinary comparison added to PDF; preparation/reviewer signatures only.
- Synthetic native fixture expanded explicitly to six employees via real payroll creation, retaining primary financial/session/audit/cleanup assertions. Capture normal print preview and bounded native UIA scroll evidence; no physical print. Native qualification and hotel acceptance remain separate from local renderer checks.

## 2026-11-25 - Honor optional membership comparison in custom exports by Instinct

- Custom PDF and Excel now check the existing like-for-like enabled flag before showing continuing/joiner/leaver separation. Add off/on output regressions; ordinary model comparison and values remain. No paper layout, signature, scope or financial-write change. Full print-content parity remains open.

## 2026-11-25 - Observe normal print preview readiness by Instinct

- Disposable authenticated fixture waits and captures actual preview at2,8,20 seconds, then invokes only Cancel. No physical print, settings change, alternate renderer or product UI change. Export/chosen-filename and state/cleanup gates stay distinct.

## 2026-11-25 - Inspect native popup managed-wrapper identity boundary by Instinct

- Trace locates refusal at NewWindow wrapper inequality, followed by documented invalid post-assignment reset during cleanup. Inspect only wrapper null state and fixed field names/types/COM flags before choosing a native identity comparison. No pointer values, raw exception text, changed guard or fallback.

## 2026-11-25 - Observe suppressed native popup exception boundary by Instinct

- Actual same-origin native handoff failed and existing guard refused the host. Test-only callback tracing retains fixed source method/line and exception type, no raw native message or altered handler/fallback. Recovered production bytes unchanged; no popup acceptance claimed.

## 2026-11-25 - Exercise exact native guarded popup with synthetic login by Instinct

- Extend the isolated visible fixture to observe same-origin login popup handoff and exact environment/profile, parent DOM marker preservation, foreign popup guard refusal and popup close with owner. Production guard/window source untouched. Retain popup pixels only; not authenticated PDF/print, general unsaved-editor protection, network containment or language acceptance.

## 2026-11-25 - Match observed cleanup label whitespace by Instinct

- Bounded character evidence confirms the removal dialog has whitespace before the label colon. Accept that label whitespace only; retain exact full normalized 40-digit SHA1 equality, owned helper PID/dialog and IDYES checks. Synthetic formatting check passes. No trust-policy or identity-check relaxation.

## 2026-11-25 - Observe cleanup label structure without trust relaxation by Instinct

- Removal label exists but SHA1 regex does not match. Retain bounded label-character codes and redacted value shape to identify formatting, never bypass the exact fingerprint guard.

## 2026-11-25 - Retain fixed cleanup guard diagnostics by Instinct

- Preserve only numeric/boolean fingerprint and button-match flags, plus fixed locally authored refusal text, to locate the cleanup guard that refused. No raw dialog text, external exception text, relaxed match or policy change.

## 2026-11-25 - Confirm exact owned CA cleanup warning by Instinct

- Actual owned-window pixels show a separate Root Certificate Store deletion confirmation. Apply the same helper-Job ownership, exact displayed SHA1, fixture label and IDYES checks to removal. Prior functional window checks passed but the whole gate remains refused until CA removal is verified. No trust-policy or store-scope change.

## 2026-11-25 - Confirm only exact owned synthetic CA warning by Instinct

- Actual owned-window pixels show Windows certificate confirmation blocking the test import. Confirm only one Security Warning dialog in the owned helper Job, with exact displayed SHA1 equal to the newly generated test CA, expected fixture label and IDYES button. Refuse mismatches. No trust-policy bypass, machine-store change or wider click. Keep original 20-second bound and independent cleanup.

## 2026-11-25 - Observe only owned timed-out trust windows by Instinct

- Retain bounded window crops only for visible windows whose PIDs are in the exact helper Job at timeout. No full-desktop image, automatic confirmation, deadline relaxation, store-scope change or trust-policy bypass. Existing cleanup remains independent. This observation distinguishes a visible OS prompt from an unlocalized hang.

## 2026-11-25 - Own trust-operation process trees by Instinct

- Start each test-store shell suspended, assign a fresh kill-on-close Job, then resume exactly once. Bound descendants as well as shell; verify signaled process and Job active zero before the next store inspection. Prevent a timed-out import helper from racing cleanup.

## 2026-11-25 - Bound current-user test certificate import by Instinct

- Explicit store Add timed out, with no import confirmation. Use documented certutil current-user Root import with unchanged exact public-certificate validation. Cleanup independently verifies absence even when an armed partial import left no matching certificate. Prior failed gate remains failed. No machine-store or policy fallback.

## 2026-11-25 - Open exact current-user certificate store explicitly by Instinct

- Visible qualification stopped before trust/DNS mutations because the certificate provider drive was unavailable in the invoked shell. Use explicit .NET X509Store Root/CurrentUser with unchanged exact identity checks and independent cleanup. No UI acceptance inferred from setup refusal.

## 2026-11-25 - Qualify actual visible window with disposable trust fixture by Instinct

- Run exact production window/guard against actual NetworkService HTTPS backend with fresh synthetic DB. Test-only current-user CA and unique hosts marker require absence/import/exact independent removal and byte restoration. Preserve only synthetic login-window pixels/result for inspection. No TLS bypass or user/hotel profile changes, no interactive acceptance inferred before visual inspection.

## 2026-11-25 - Qualify combined actual SCM HTTPS chain by Instinct

- Reuse isolated real app/DB/TLS fixture under unique demand-start NetworkService and exact service adapter. Grant only owned source/config/key read and var modify. Check strict HTTPS DB readiness after ordinary independent process closes, clean SCM stop/removal and synthetic PostgreSQL stop. Not visible-window, installer or hotel acceptance.

## 2026-11-25 - Independently verify HTTPS fixture cleanup by Instinct

- Real HTTPS/DB/TLS checks passed but immediate fallback TerminateProcess failed after Job termination, and skipped owned PostgreSQL stop. Wait for exact process signal first, require positive exit/Job-zero proof even after a termination error, and always run PostgreSQL stop as an independent cleanup phase. No cleanup success inferred from runner disposal.

## 2026-11-25 - Qualify real HTTPS application backend by Instinct

- Use exact desktop server/config/certificate/origin source against actual application in fresh synthetic tree and migrated SCRAM loopback PostgreSQL. Use RFC1918 runner bind, ephemeral CA/leaf and explicit SNI/CA validation without trust-store/hosts/firewall changes. Check real DB health, foreign-origin refusal and no-store, then owned process/cluster teardown. Not combined SCM/window/hotel acceptance.

## 2026-11-25 - Qualify isolated native SCM adapter by Instinct

- Use exact recovered service adapter with synthetic configuration/server seams, unique demand-start NetworkService name and owned fixture ACL grants only. Verify running heartbeat, independent ordinary process completion, clean explicit stop and exact service removal. Not real backend, desktop-window, hotel or production service acceptance.

## 2026-11-25 - Check original wheel payload projection by Instinct

- Pair NEW read-only projection builder and isolated verifier after fresh offline install. Check original site-packages payload bytes, explicitly exclude 54 transformed/rewritten members in current 50 artifacts. No exact full-installed-tree, manifest authenticity or runtime security claim. Writer corrected paired mapping/schema contradictions; real artifact inert payload verification passed 3267 files.

## 2026-11-25 - Qualify actual offline wheel closure by Instinct

- Download only hash-pinned dependency origins, build pinned proxy-tools sdist with separately pinned build tools, record exact per-run wheel hash, then install all exact wheels in a second fresh venv with no index. Check dependency closure, metadata-only paired verifier and native imports. No wheel binary upload or release-security/byte-integrity claim.

## 2026-11-25 - Use actual Inno Pascal directory check by Instinct

- Native stager verified all 285 committed source files. The first actual staged-consumer compile refused an unknown DirectoryExists identifier. Correct only the NEW verification recipe to documented DirExists; retain all existing preflight refusal semantics. No installer executed.

## 2026-11-25 - Qualify inert stager with native source fixture by Instinct

- Preserve NEW refusal-qualified stager under verification only. Stage all 285 committed public source files with explicit synthetic wheel/vendor bytes, verify exact output and compile its actual ISS consumer. Never install or upload fixture outputs. No operational overlay or rollback claim.

## 2026-11-25 - Respect native Job binding name contract by Instinct

- Hidden root-hook harness stopped before child creation because pywin32 requires a string Job name. Use an unpredictable session-local name and refuse an existing Job before setting limits or assigning a child. Preserve all suspended assignment, deadline and cleanup gates. No root-hook acceptance inferred from the failed setup.

## 2026-11-25 - Hidden native root-hook qualification by Instinct

- Add bounded disposable-runner initialization of an actual hidden WebView2 control and exact recovered root guard hooks without remote start/navigation.
- Synthetic origin and separate profile, exact child suspended until owned kill-on-close Job assignment. Verify root control disposal, message loop return and owned process-tree cleanup.
- Headless fatal-report seam is test-only. No visible UI/PDF/print/service/network-security or runtime-release approval is established.

## 2026-11-25 - Remove informational compiler-help exit gate by Instinct

- The compiler printed help but returned nonzero, stopping the harness before compilation. Remove that unnecessary help invocation; retain compiler SHA256 and strict actual compile exit checking. SourcePath repair remains unproven until the next compile result.

## 2026-11-25 - Correct source-staging recipe root by Instinct

- Actual Windows source verification, nine PowerShell syntax checks, pinned dependency installation and24module imports passed. ISCC rejected the recovered root-script path expression before producing a package.
- Preserve exact recovered ISS, label a NEW compile candidate and use documented SourcePath for its root-script directory. No installer execution, release, service/UI acceptance or security relaxation.

## 2026-11-25 - Exact source bytes for desktop qualification by Instinct

- First Windows prep refused source integrity before dependency or compile work. Restore verification sources from committed git blobs and record checkout/committed/expected hashes before strict equality checks.
- No expected hash normalization, integrity bypass, administrative execution or native acceptance claim.

## 2026-11-25 - Separate desktop dependency qualification by Instinct

- Add isolated Windows3.11 exact-hash dependency import and recovered PowerShell syntax gates. No administrative source is invoked.
- Compile the recovered source-staging Inno recipe only, never run/upload its output. This is not the missing standalone installer or operational rollback.
- No service, certificate, firewall, database, parser policy or production desktop changes. Windows results remain pending until the exact run is read.

## Unpublished item1 renderer build-only validation
- Add isolated native renderer compatibility candidate source and a supported MSVC x64 compile/link workflow.
- Verify exact source and official NuGet SDK hashes. Do not download a WebView runtime or execute built binaries.
- Build results are compiler evidence only, not renderer initialization, lifecycle confinement, no-egress or operational installer acceptance.

## Unpublished item1 suspended policy diagnostic proposal
- Add a separate manual-only disposable Windows control experiment. Ordinary AppContainer and requested LPAC remain suspended throughout.
- Compare documented token SID/capabilities/job controls and effective in-memory AccessCheck outcomes against positive, negative and differential descriptors.
- Retain exact committed-source and compiler hashes. No parser execution, file/network containment acceptance, product gate change or operational install.

## 2026-11-24 - Exact-blob provenance diagnostics by Instinct

Instinct added before/after checkout byte/hash/config evidence and raw committed-blob restoration before unchanged strict SHA256 checks. Native source and never-resume token controls are unchanged. No source executes on mismatch.

## 2026-11-24 - Suspended token-query controls by Instinct

Instinct added separate documented-token positive controls and class46 sizing diagnostics. Diagnostic-only: the child never resumes even when queries succeed, and a nonzero diagnostic outcome is expected. No guard bypass, policy relaxation or application integration.

## 2026-11-24 - Minimal AppContainer profile environment candidate by Instinct

Instinct added only LOCALAPPDATA beside SYSTEMROOT in the explicit synthetic child environment, following actual CreateProcessW error203 and source-backed evidence. No ambient environment inheritance, capabilities or ACL relaxation. Native rerun required to confirm this hypothesis.

## 2026-11-24 - Native probe diagnostic precision by Instinct

Instinct added failing-API stage/error diagnostics and explicit synthetic profile/directory cleanup evidence. No containment policy or application changes. The first native probe refused; this diagnostic run does not assume the cause or security acceptance.

## 2026-11-24 - Synthetic native Windows LPAC probe by Instinct

Instinct added an isolated fixed-input native AppContainer/creation-time Job Object probe and disposable runner harness. This is test infrastructure only, no application integration, operational activation or hotel installation. Cross-compilation is not native acceptance; actual runtime result must be read from the exact hosted run.

# سجل التطوير — Changelog

## 2026-11-24 - Isolated Windows verification LF checkout repair by Instinct

Instinct pinned LF checkout only for the two hash-reviewed files inside verification/windows_parser_rev9. This prevents Git line-ending conversion from changing their checkout bytes; the strict original SHA-256 checks, candidate source, tests and application parser guard are unchanged. A fresh autocrlf-enabled index checkout reproduced both exact reviewed hashes. Native enforcement remains unverified until the hosted candidate run completes; this is not application integration or hotel acceptance.

## 2026-11-24 - Reviewed application preparation and disabled monthly review by Instinct

Instinct implemented exact manual opening and policy source preparation; department workbook export/return/fingerprint source comparison; source-bound attendance review; the chosen dedicated monthly page; immutable assertion-only reconciliation receipts; HR/finance read-only day handoff; and the approved two-stage disabled global-close preview. Related account, local-AI approval, Settings, theme and localization changes are included with regression tests.

This is a development/preparation batch, not an operational release. Reconciliation assertions do not prove verification or establish spendable balances. Attendance/register/transition/close acceptance harnesses remain disabled by default and require explicit test/synthetic environment plus narrowly named test databases. Global-close reason/confirmation/execution remain disabled, with no actual close POST endpoint. No production leave posting, new payroll formula, device install, certificate, network configuration, offline transport or Windows isolation candidate is enabled here. Existing Windows import preparation remains fail-closed pending native acceptance.

Verification of this isolated application tree: 1643 tests passed with 25 explicitly manual tests skipped across compatible fresh PostgreSQL 0063 databases; the dedicated committed monthly HTTP acceptance then passed separately, including Arabic/English/Chinese, roles, unchanged business effects and disabled close preview. A prior Chinese weekly-rest override regression was found and fixed by preserving the existing canonical label. CI workflow, desktop/runtime candidates, native Windows, offline reference models and historical status notes are excluded. No hosted CI success is claimed.

## 2026-11-24 - Isolated calculation and evidence foundation by Instinct

Instinct added independently callable day-only leave calculations, explicit carry-window validation, full-calendar-month annual-release preview, exact employee-identity matching and same-day overtime-rate preview, with regression tests. These modules do not add routes, select real employee facts, post balances, close a month, change payroll, issue certificates or install software. Verified against the unchanged branch base on freshly migrated PostgreSQL: 852 tests passed, including 80 new foundation tests. The rest of the local development candidate is not included in this batch. Native Windows and operational workflow acceptance remain separate.

## نوفمبر 2026 — إصلاح ذرّية الاستعادة وقفل الحسابات الراجعة من الأرشيف (فرع ui-overhaul)

استجابةً لنتائج المراجعة الأمنية المستقلة، أصلحت **Instinct** ثغرة حرجة في استرجاع النسخ الاحتياطية وأتمّت قفل الحسابات الراجعة من الأرشيف المعتمد من المالك، من دون أي تكلفة أو خدمة خارجية:

- **سد فشل الاستعادة غير الذرّي**: عند استرجاع نسخة لا تحتوي حسابًا أُنشئ بعدها (أو حساب التهيئة على تثبيت جديد)، كان النظام يحاول إعادة إنشائه بصف ناقص فيسقط بعد استبدال قاعدة البيانات فعلًا — فتختفي بيانات الدخول الحالية وتعود كلمات مرور الأرشيف ورموزه القديمة نشطة من دون أي تراجع. الآن كل ما بعد استبدال المخطط (ترحيل بيانات الدخول الحالية، قفل حسابات الأرشيف، بوابات الكارثة، سجل المراجعة) يعمل داخل نفس نافذة التراجع: أي فشل في أي خطوة يعيد قاعدة البيانات كاملة إلى نسخة ما قبل الاسترجاع — الاستعادة كل أو لا شيء. مُثبت على PostgreSQL 16.2 فعلي عبر المسار البرمجي وعبر HTTP الحقيقي، وبحاقن أعطال يثبت رجوع الحالة السابقة بحذافيرها عند فشل مُفتعل.
- **إعادة إنشاء الحسابات الناقصة بأمان**: الحساب الموجود في لقطة ما قبل الاسترجاع والغائب عن الأرشيف يُعاد إنشاؤه مكتمل الحقول قبل أي كتابة، وتحتفظ كلمة مروره الحالية ورموز استعادته بصلاحيتها مع ربطها بمعرّف الصف الجديد.
- **تفعيل الحساب الراجع من الأرشيف مقترن بإعادة تعيين كلمة مروره (باعتماد المالك)**: عمود جديد pending_credential_reset يميّز هذه الحسابات؛ التفعيل المجرد مرفوض برسالة عربية توضح السبب، والتفعيل يتم فقط عبر مسار إعادة التعيين المدقق الحالي (إثبات هوية المدير، كلمة مرور مؤقتة تُعرض مرة واحدة، إسقاط الجلسات) الذي يفعّل الحساب ويمحو كلمة مرور الأرشيف القديمة في نفس المعاملة ويسجل «account_reenabled_with_reset». التعطيل والتفعيل وإعادة التعيين العادية لباقي الحسابات لم تتغير.
- ترحيل قاعدة بيانات (0040). كل اختبارات النظام (678، منها 4 اختبارات جديدة) ناجحة على بيئة التشغيل المعتمدة Python 3.11 مع PostgreSQL 16، وعلى Python 3.10.

## نوفمبر 2026 — بوابة كلمة مرور النسخ الاحتياطية على الاستعادة بعد الاسترجاع، وحزمة الواجهة الأربعية (فرع ui-overhaul)

ضمن الحزمة المعتمدة من مالك النظام (22 نوفمبر 2026)، وبعد المراجعة الأمنية المستقلة، أتمّت **Instinct** ما يلي من دون أي تكلفة أو خدمة خارجية:

- **سد ثغرة الاستعادة بعد استرجاع كارثي**: عند استرجاع نسخة على تثبيت جديد، كان رمز الاستعادة المعاد من الأرشيف يعيد تعيين كلمة مرور المدير رغم بوابة كلمة مرور النسخ الاحتياطية على الدخول. الآن صفحة الاستعادة نفسها تطلب كلمة مرور النسخ الاحتياطية (غير المتصلة) طالما بوابة ما بعد الاسترجاع مسلَّحة، مع نفس عدّاد الإيقاف المستقل، وتصفح البوابة الناجحة تُسجَّل في سجل المراجعة بصيغة «التحقق من كلمة مرور النسخ الاحتياطية» — لا ادعاء إثبات هوية شخص. الاستعادة العادية (من دون استرجاع كارثي) لا تتغير إطلاقًا.
- **بطاقات الموظفين**: كل بطاقة تعرض أربع بطاقات ملخصة (رصيد الإجازات، حضور الشهر الحالي المعتمد، آخر صافي راتب، سنوات الخدمة) وزرين مباشرين (سجل الحضور، قسيمة الراتب). صافي الراتب وقسيمته يظهران فقط لمدير النظام والمالية؛ مساعد المدير لا يرى أي بند مالي.
- **قائمة الموبايل**: زر همبرغر يفتح القائمة الجانبية كدرج منزلق فوق المحتوى مع خلفية معتمة تغلق باللمس، والقائمة تغلق تلقائيًا عند اختيار صفحة، وتُخفى عند الطباعة.
- **لوحة تحكم تفاعلية**: بطاقات المؤشرات كلها قابلة للنقر بكامل مساحتها، ورسمان مبسطان لآخر ستة أشهر (إجمالي صافي الرواتب المعتمدة، وأيام الحضور المعتمدة) بالقيم الدقيقة فوق كل عمود، والشهر بلا بيانات يظهر بقيمة صفر بلا عمود — لا ارتفاع وهمي.
- **التقرير الشهري الجاهز**: قسم جديد في صفحة التقارير بأحد عشر خيارًا (ملخص وتفاصيل الرواتب، ملخص وتفاصيل الحضور، السلف، الجزاءات والمكافآت، الإجازات، رسما الستة أشهر، مقارنة بالشهر السابق، تجميع حسب القسم) مع اختيار الشهر يدويًا وتصدير PDF واحد يجمع المختار. صلاحيات الأدوار مطبقة من الخادم: مساعد المدير يحصل على الحضور والإجازات فقط بلا أي محتوى مالي أو هوية، والتقرير قراءة فقط ولا يُرسَل تلقائيًا أبدًا. التقرير المخصص الحالي لم يتغير.
- كل النصوص الجديدة مترجمة للإنجليزية والصينية، وكل اختبارات النظام (665، منها 16 اختبارًا جديدًا للبوابة والتقرير الشهري) ناجحة على بيئة التشغيل المعتمدة Python 3.11 مع PostgreSQL 16.

## نوفمبر 2026 — جلسات مسجلة في النظام، وتعادل توقيت الاستعادة، وإيقاف تخمين كلمة مرور المدير (فرع ui-overhaul)

ضمن الحزمة المعتمدة من مالك النظام (22 نوفمبر 2026)، واستجابةً لنتائج المراجعة الأمنية المستقلة، طبّقت **Instinct** تحصينات لدخول الإدارة من دون أي تكلفة أو خدمة خارجية:

- **جلسات مسجلة داخل النظام**: كل دخول ناجح ينشئ سجل جلسة في قاعدة البيانات، وأي حذف لهذا السجل (خروج، إنهاء من مدير النظام، تعطيل حساب، إعادة تعيين كلمة مرور، استعادة ناجحة) يُسقط الجلسة فورًا ولو كان ملف الارتباط نفسه ما زال سليم التوقيع. صفحة «حسابات الدخول» تعرض الجلسات النشطة مع زر إنهاء لأي جلسة، ونوع الجهاز والعنوان يظهران كمعلومات إرشادية لا كهوية مؤكدة.
- **تعادل توقيت الاستعادة**: صفحة الاستعادة صارت تدفع نفس تكلفة التحقق بالضبط سواء كان اسم المستخدم موجودًا أم لا (قياس مباشر على الخادم التجريبي: وسيط 69ms للمستخدم غير الموجود مقابل 70ms للرمز الخاطئ لمستخدم موجود)، مع فهرس بحث HMAC بمفتاح محفوظ في قاعدة البيانات يصمد أمام تغيير مفتاح الجلسات، والرموز القديمة المخزنة قبل الترحيل تظل تعمل.
- **عدّاد إيقاف ذري للاستعادة**: قراءة/تعديل/كتابة عدّاد الإيقاف صارت عملية واحدة مقفلة الصف، وسجل المراجعة يدوّن حادثة الإيقاف مرة واحدة عند بدئه فقط. قياس مباشر: 20 محاولة متزامنة سُجلت كلها (19 مُنعت بعد بدء الإيقاف) وسطر مراجعة واحد فقط، بدل فقدان محاولات وتكرار 15 سطرًا.
- **إيقاف تخمين إثبات الهوية**: العمليات الحساسة التي تطلب كلمة مرور مدير النظام (إعدادات تيليجرام، إعادة التعيين، إنشاء رموز الاستعادة) صار لها عدّاد مستقل: 5 كلمات خاطئة توقف العملية 30 دقيقة — حتى الكلمة الصحيحة تُرفض أثناء الإيقاف — والعدّاد منفصل تمامًا عن إيقاف الدخول وإيقاف الاستعادة.
- **حدّ الاسترجاع الآمن**: بعد أي استرجاع ناجح لنسخة احتياطية يُسقط النظام كل الجلسات فورًا (حالة الجلسات وقت الاسترجاع لا يُوثق بها)، ويُلزم كل الحسابات بتغيير كلمات المرور عند أول دخول، ويحصر مدير النظام في صفحة الحسابات حتى يولّد رموز استعادة جديدة — لأن الاسترجاع قد يعيد رموزًا كانت قد استُهلكت أو أُبطلت.
- ترحيلا قاعدة بيانات (0038 للجلسات، 0039 لفهرس الاستعادة). كل النصوص الجديدة مترجمة للإنجليزية والصينية، وكل اختبارات النظام (645) ناجحة على بيئة التشغيل المعتمدة Python 3.11.

## نوفمبر 2026 — حماية إعدادات تنبيهات تيليجرام بكلمة مرور المدير (فرع ui-overhaul)

باعتماد مالك النظام (22 نوفمبر 2026)، شدّدت **Instinct** حماية إعدادات تنبيهات تيليجرام: حفظ الإعدادات وإنشاء رابط الربط وتأكيده وإرسال الرسالة التجريبية صارت كلها تطلب كلمة مرور مدير النظام الحالية قبل التنفيذ، فلا تكفي الجلسة المفتوحة وحدها لتغيير وجهة التنبيهات الأمنية — وهي نفس قاعدة إثبات الهوية المطبقة على إعادة تعيين كلمات المرور وإنشاء رموز الاستعادة. كل النصوص الجديدة مترجمة للإنجليزية والصينية، وكل اختبارات النظام (631) ناجحة.

## نوفمبر 2026 — رموز استعادة لكلمة مرور مدير النظام، كل رمز يعمل مرة واحدة (فرع ui-overhaul)

باعتماد مالك النظام (22 نوفمبر 2026)، أضافت **Instinct** طريقة استعادة آمنة لدخول مدير النظام عند نسيان كلمة المرور، من دون أي تكلفة أو خدمة خارجية:

- من صفحة «حسابات الدخول» ينشئ مدير النظام 10 رموز استعادة بعد إثبات هويته بكلمة مروره الحالية. تظهر الرموز مرة واحدة فقط على صفحة لا يخزنها المتصفح، ويحفظها المالك في المكان الذي يختاره خارج جهاز الفندق؛ النظام لا يحفظ منها سوى بصمات مشفرة ولا يمكن إعادة عرضها أبدًا.
- من صفحة تسجيل الدخول، رابط «نسيت كلمة المرور؟» يفتح صفحة استعادة تطلب اسم المستخدم ورمز استعادة وكلمة مرور جديدة. الرمز الصحيح يعمل مرة واحدة ثم يُبطل نفسه فورًا، وإنشاء رموز جديدة يُبطل كل الرموز السابقة.
- رسالة الخطأ واحدة سواء كان اسم المستخدم أو الرمز غير صحيح، فلا يعرف المتخمّن أيّهما أصاب. وللاستعادة عدّاد إيقاف مستقل (5 محاولات ثم إيقاف 30 دقيقة) لا يتأثر بإيقاف الدخول المعتاد ولا يؤثر فيه، فلا يستطيع أحد حرمان المالك من الاستعادة بقفل صفحة الدخول.
- الاستعادة الناجحة تقفل كل الجلسات القديمة فورًا، وتُسجل في سجل المراجعة باسم الحساب ووقتها من دون نص الرمز، وكذلك إنشاء الرموز وحوادث الإيقاف المؤقت.
- ترحيل قاعدة بيانات (0037) يضيف جدول الرموز. كل النصوص الجديدة مترجمة للإنجليزية والصينية، وكل اختبارات النظام (626) ناجحة.

## نوفمبر 2026 — اطلاع المالية على الإجازات والأرصدة للقراءة فقط (فرع ui-overhaul)

بقرار مالك النظام (22 نوفمبر 2026)، وسّعت **Instinct** صلاحية مدير المالية ليشاهد صفحة الإجازات وأرصدة الموظفين وتقارير الإجازات — للقراءة فقط: لا يستطيع تسجيل إجازة ولا حركة رصيد ولا إضافة نوع ولا اعتماد أو إلغاء أي سجل، والمنع مطبّق من داخل النظام لا من الشاشة فقط. تظل باقي الحدود كما هي: التصدير الشامل غير متاح للمالية، ومساعد المدير لا يصل لأي راتب أو رقم قومي أو صورة.

## نوفمبر 2026 — إعادة تعيين كلمة مرور أي حساب من الداخل بأمان (فرع ui-overhaul)

بطلب مالك النظام، أضافت **Instinct** إدارة كلمات المرور الكاملة من داخل النظام:

- من صفحة «حسابات الدخول» يستطيع مدير النظام إعادة تعيين كلمة مرور أي حساب على حدة، مع تسجيل سبب الإجباري. يولّد النظام كلمة مرور أولية قوية تظهر مرة واحدة فقط على الشاشة ولا تُحفظ مقروءة أبدًا ولا تمر في الروابط أو السجلات، ويسلّمها المدير لصاحب الحساب.
- كل الجلسات القديمة للحساب تُقفل فورًا لحظة إعادة التعيين، والعملية تُسجل في سجل المراجعة باسم المنفذ وسببها ووقتها دون كلمة المرور نفسها.
- من لحظة دخوله بالكلمة الأولية، لا يستطيع صاحب الحساب فتح أي صفحة غير «تغيير كلمة المرور» حتى يضع كلمة خاصة به، فيستأنف عمله الطبيعي — هكذا تبقى الكلمة الأولية مؤقتة فعلًا.
- تبقى طريقة كل حساب في تغيير كلمته بنفسه من صفحة «تغيير كلمة المرور» كما هي، والكلمة القديمة لا تظهر لأحد بما فيها مدير النظام.
- ترحيل قاعدة بيانات (0036) يضيف علامة «يجب تغيير كلمة المرور». كل النصوص الجديدة مترجمة للإنجليزية والصينية، وكل اختبارات النظام (619) ناجحة.


## نوفمبر 2026 — حسابات دخول شخصية بصلاحيات: مدير النظام والمالية ومساعد المدير (فرع ui-overhaul)

بموافقة مالك النظام، طوّرت **Instinct** نظام الدخول من حساب واحد إلى حسابات شخصية مسماة بصلاحيات واضحة، مع بقاء دخول الحساب الحالي كما هو دون تغيير:

- **مدير النظام** (حساب مالك النظام الحالي): كل شيء كما كان، وهو وحده من ينشئ الحسابات ويعطلها ويدير النسخ الاحتياطي وسجل المراجعة ومساعد الذكاء الاصطناعي وبيانات الموظفين.
- **مدير المالية**: كل الرواتب والسلف والجزاءات والمكافآت وتصحيح تسجيل الدفعات، مع دليل الموظفين والحضور للقراءة فقط — لا يستطيع تعديل حضور ولا بيانات موظفين، ولا تظهر له الإجازات ولا إعدادات النظام ولا المساعد.
- **مساعد المدير**: الحضور والاستيراد والمطابقة والإجازات والأرصدة وجدول الأمن، وتقارير الحضور فقط — لا يظهر له أي راتب أو سلفة أو جزاء لا في الصفحات ولا في القوائم ولا في التقارير، وأي محاولة وصول لصفحة رواتب تُرفض برسالة واضحة.
- صفحة «حسابات الدخول» الجديدة في الإعدادات: إنشاء حساب باسم صاحبه وصلاحيته وكلمة مرور أولية يسلمها له فيغيرها بنفسه من صفحة «تغيير كلمة المرور»، وتعطيل حساب يغلق جلساته فورًا. الحسابات لا تُحذف أبدًا حفاظًا على سجل المراجعة، ولا يمكن تعطيل الحساب الحالي ولا آخر مدير نظام نشط.
- كل إنشاء أو تعطيل أو إعادة تفعيل يتسجل في سجل المراجعة باسم منفذه وسببه ووقته، وكل تعديل في النظام يظل منسوبًا لصاحب الحساب الذي نفذه.
- بعد المراجعة المستقلة ومراجعة حوني للتعديلات: أُغلق ظهور الإجازات في تقارير المالية والتصدير الشامل (تقارير المالية اقتصرت وقتها على الرواتب والحضور والسلف والجزاءات — ثم أعاد قرار المالك بتاريخ 22 نوفمبر 2026 إتاحة الإجازات والأرصدة للمالية للقراءة فقط)، ومُنع حقل إثبات الهوية (الرقم القومي/الباسبور) وصور الموظفين عن مساعد المدير، وأصبحت أحداث إنشاء وتعطيل الحسابات تظهر بتسميات عربية واضحة في سجل المراجعة، وصيغة صفحة كلمة المرور محايدة لكل حساب شخصي.
- ترحيل قاعدة بيانات (0035) يضيف عمودي الصلاحية والاسم ويستبدل قيود الحساب الواحد بقيد الصلاحيات المعتمدة، مع الحفاظ على الترحيل والتراجع المتكررين. أضيفت أيضًا تسميات عربية/إنجليزية/صينية لحدثي تصحيح الدفعة ومراجعة تعارض الغياب في سجل المراجعة. كل النصوص الجديدة مترجمة للإنجليزية والصينية، وكل اختبارات النظام (616) ناجحة.


## نوفمبر 2026 — تصحيح تسجيل دفعة رواتب بشكل موثّق (فرع ui-overhaul)

بموافقة مالك النظام، أضافت **Instinct** إمكانية تصحيح تسجيل دفعة مسجلة بالخطأ في مسير رواتب مغلق، كقيد دفتري موثّق فقط دون أي حركة أموال فعلية:

- من صف الدفعات داخل بند الموظف في المسير المغلق، يختار مسؤول النظام الدفعة الغلط ويضغط «تصحيح تسجيل دفعة»، فيكتب المبلغ الصحيح وسبب التصحيح، ويرى قبل التأكيد معاينة مباشرة للنتيجة (إجمالي المدفوع والمتبقي من صافي المرتب بعد التصحيح).
- عند التأكيد تتم العملية بشكل ذرّي واحد: الدفعة القديمة تُعلَّم «تم تصحيحها» وتبقى ظاهرة في السجل، وتُنشأ دفعة جديدة بالمبلغ الصحيح مرتبطة بها وبسبب التصحيح، ويُسجَّل الحدث في سجل المراجعة. لا تُعدَّل أي دفعة قديمة ولا تُحذف، وإن فشلت العملية لا يُحفظ شيء ناقص.
- التصحيح للمبلغ فقط (التاريخ والطريقة والمرجع تُنسخ من الدفعة الأصلية)، ولا يمكن تصحيح دفعة مصحَّحة سابقًا، ولا قبول نفس المبلغ، ولا مبلغ يتجاوز صافي المستحق — نفس حمايات منع تجاوز الصافي القائمة تُطبَّق على الإجمالي بعد التصحيح.
- إجماليات المدفوع/المتبقي في كل النظام تستثني الدفعات المصحَّحة تلقائيًا، فتبقى الأرصدة وربط السلف والجزاءات وسجل المراجعة متماسكة.
- ترحيل قاعدة بيانات (0034) يضيف حقول الربط والسبب لجدول الدفعات. كل النصوص الجديدة مترجمة للإنجليزية والصينية، وكل اختبارات النظام (604) ناجحة.


## نوفمبر 2026 — تسهيل صفحة مسير الرواتب: صفوف مختصرة وبحث عن الموظف (فرع ui-overhaul)

بموافقة مالك النظام، طوّرت **Instinct** عرض صفحة مسير الرواتب دون أي تغيير في الحسابات أو إجراءات الصرف:

- صف كل موظف أصبح سطرًا مختصرًا، ونموذج تعديل بنده يُفتح بزر «تعديل» عند الحاجة فقط بدل عرض كل النماذج مفتوحة دائمًا — الصفحة أقصر بكثير مع مئات الموظفين. البند الذي عليه تعارض غياب/إجازة لم تتم مراجعته يبقى مفتوحًا تلقائيًا حتى لا يختفي زر تأكيد المراجعة.
- بحث فوري بالاسم أو الكود أعلى الجدول يُظهر الموظف المطلوب مباشرة بدل التمرير الطويل، ومسح البحث يعيد كل الصفوف. الإجماليات أعلى الصفحة تظل لكل المسير ولا تتأثر بالبحث.
- الأزرار والنصوص الجديدة مترجمة للإنجليزية والصينية، وكل اختبارات النظام (597) ناجحة.

## نوفمبر 2026 — مراجعة الرواتب: تنبيه الموظف الناقص والحفاظ على اعتماد الإضافي وملخص الإجماليات (فرع ui-overhaul)

بموافقة مالك النظام، طوّرت **Instinct** ثلاث تحسينات لمراجعة الرواتب دون أي تغيير في قواعد الحساب أو المرتبات:

- تنبيه الموظف الناقص: إذا وُجد موظف له فترة خدمة نشطة في شهر المسير ولا يوجد له بند في المسير (مثل موظف سُجّل بعد تجهيز المسودة)، يظهر تنبيه واضح بكوده واسمه في صفحة المسير ليراجعه HR قبل الاعتماد — تنبيه فقط دون إضافة تلقائية، فقرار الإدراج للموارد البشرية.
- الحفاظ على اعتماد الإضافي: حفظ بند الموظف لم يعد يلغي اعتماد ساعات الإضافي إلا إذا تغيّرت الساعات فعلًا؛ سابقًا كان أي حفظ يلغي الاعتماد حتى بدون تغيير. ويبقى الإلغاء كما هو عند تصفير الساعات.
- ملخص إجماليات المسير: أعلى تفاصيل الرواتب يظهر الآن عدد الموظفين وإجمالي المستحقات والخصومات والصافي والمدفوع والمتبقي، لتسهيل المراجعة قبل الاعتماد بدل الجمع اليدوي.
- كل النصوص الجديدة مترجمة للإنجليزية والصينية، وكل اختبارات النظام (596) ناجحة.

## نوفمبر 2026 — حمايتا الرواتب: تعارض الغياب مع الإجازة المدفوعة وتقادم لقطة الكشف (فرع ui-overhaul)

بموافقة مالك النظام، طوّرت **Instinct** حمايتين للرواتب دون أي تغيير في قيم المرتبات أو نسب الضريبة أو التأمين أو طريقة حساب الإضافي:

- تعارض الغياب مع الإجازة المدفوعة: أيام الغياب تُدخل كعدد للشهر بدون تواريخ، لذا عند وجود إجازة مدفوعة معتمدة في نفس الشهر مع خصم غياب مسجل يظهر تنبيه «احتمال تعارض يحتاج مراجعة» بتواريخ الإجازة، ويُمنع اعتماد المسير حتى يراجع HR البند ويؤكد المراجعة صراحة. تأكيد المراجعة مربوط ببصمة المدخلات التي رُاجعت: أي إجازة جديدة أو ملغاة أو تعديل في أيام الغياب بعد التأكيد يبطله ويعيد طلب المراجعة. لا يقلّل النظام أيام الغياب تلقائيًا إطلاقًا — القرار للمستخدم البشري وحده.
- تقادم لقطة الكشف: إذا تغير مرتب موظف أو ساعات عمله بعد تجهيز المسير (مقارنة بلقطة تاريخ السريان نفسها التي يستخدمها محرك الرواتب، أو ظهور تغيير بتاريخ سريان في منتصف الشهر)، يظهر تنبيه واضح بأكواد الموظفين المتأثرين أن الكشف مبني على اللقطة القديمة ويحتاج مراجعة — تنبيه فقط دون منع.
- ترحيل قاعدة بيانات (0033) يضيف علم المراجعة وبصمتها لبنود الرواتب؛ السجلات القديمة تُعتبر غير مراجَعة. كل النصوص مترجمة للإنجليزية والصينية.
- كل اختبارات النظام (592) ناجحة.

## نوفمبر 2026 — ترجمة تصنيفات الجزاءات والمكافآت وصفحات خطأ واضحة (فرع ui-overhaul)

بموافقة مالك النظام، طوّرت **Instinct** تشطيبين للواجهة:

- سجل الجزاءات والمكافآت كان يعرض التصنيف كمفتاح تقني إنجليزي (مثل salary_deduction) رغم أن له اسمًا عربيًا في نموذج الإدخال. الآن يعرض الاسم العربي («خصم من الراتب») ويُترجم تلقائيًا للإنجليزية والصينية مع باقي الصفحة، دون أي تغيير في البيانات المخزنة.
- صفحات الخطأ أصبحت مفهومة لغير المتخصصين: رابط غير موجود أو بيانات ناقصة من المتصفح تعرض صفحة عربية واضحة برمز الحالة وسبب مبسط وزر «العودة للرئيسية»، مترجمة للإنجليزية والصينية — بدل كود JSON خام. لم يتغير أي سلوك برمجي: نفس رموز الحالة (404/403/422)، وواجهات API تستلم نفس ردود JSON المنظمة والمترجمة كما كانت، وتحويل غير المسجّل لصفحة الدخول كما هو.
- سبب الخطأ الخاص بالتطبيق لم يعد يضيع: صفحات 403/404 تعرض السبب العربي الواضح الذي سجّله التطبيق (مثل «انتهت صلاحية معاينة الملف. ارفع الملف مرة أخرى.») مترجمًا، مع رسالة محايدة عامة عندما لا يوجد سبب معلن — دون كشف تفاصيل داخلية، ودون نصيحة «سجّل الدخول» لمستخدم مسجّل أصلًا.
- كل اختبارات النظام (581) ناجحة.

## نوفمبر 2026 — تفاصيل مصادر إجابات المساعد وملخص بداية اليوم (فرع ui-overhaul)

بموافقة مالك النظام، طوّرت **Instinct** ميزتين للمساعد:

- «ورّيني التفاصيل»: إجابة سؤال عدد المتأخرين تعرض الآن كل سجل دخل في العد — كود الموظف واسمه ودقائق التأخير ومصدر الاحتساب (تصحيح معتمد / بصمة / برنامج المواعيد، بنفس أولوية الرواتب) — حتى ٢٠ سجلًا مع إشارة للباقي. والسجلات التي لا يمكن الحكم على تأخيرها (بدون بصمة أو بدون موعد مجدول) تظهر صراحة كخارجة من العد بأسمائها وسبب النقص، بدل ما تتخطى بصمت. باللغات الثلاث.
- «ملخص بداية اليوم»: بطاقة الفحص في صفحة المساعد أصبحت «ملخص بداية اليوم — الفحص الذكي» واتسعت من ٤ إلى ٨ طوابير قراءة فقط: مسودات الجزاءات والمكافآت، شهور الحضور بانتظار الاعتماد، مشاكل الاستيراد بانتظار الحل، وسجلات الحضور التي تحمل ملاحظات مراجعة — بجانب الطوابير الأصلية، وكلها روابط لشاشاتها. لا استنتاج غياب من غياب السجل، ولا أي إرسال خارجي.
- كل اختبارات النظام (569) ناجحة.

## نوفمبر 2026 — تقسيم قوائم الإجازات والسلف والجزاءات لصفحات (فرع ui-overhaul)

بموافقة مالك النظام، طوّرت **Instinct** تقسيم السجلات الطويلة لصفحات لتسريع التصفح:

- سجل الإجازات وسجل طلبات السلف وسجل الجزاءات والمكافآت يُعرض كل منها 100 سجل في الصفحة مع ترقيم «عرض X / Y سجلًا — صفحة P / T» وروابط السابق/التالي، وترقيم خارج النطاق يعود تلقائيًا لآخر صفحة.
- الإجماليات لم تتغير: أرصدة الإجازات تُحسب من كامل دفتر الأرصدة، وملخص السلف لكل موظف يشمل كل الطلبات في كل الصفحات كما كان.
- ملخص السلف أصبح يجمع الأقساط المطبقة باستعلام واحد بدل استعلام لكل طلب، دون أي تغيير في النتائج.
- أداء قاعدة اختبار كبيرة (300 موظف، 24 شهرًا): صفحة الإجازات من نحو 105 إلى 39 جزءًا من الثانية، والسلف من 106 إلى 73، والجزاءات من 47 إلى 36، دون تباطؤ أي صفحة أخرى.
- الترقيم مترجم للإنجليزية والصينية.
- كل اختبارات النظام (565) ناجحة.

## نوفمبر 2026 — إيقاف الحذف التلقائي للنسخ الاحتياطية (فرع ui-overhaul)

بقرار مالك النظام، أزالت **Instinct** الحذف التلقائي للنسخ الاحتياطية بالكامل:

- لا تُحذف أي نسخة تلقائيًا مهما قدُمت، بما في ذلك اليومية والأسبوعية اللتان كانتا تُحذفان بعد 40 يومًا وسنة. حذف النسخ القديمة يتم يدويًا بمعرفة المالك من مجلد النسخ.
- أُزيلت دالة التنظيف التلقائي واستدعاؤها بعد كل نسخة ناجحة، مع تحديث صفحة النسخ الاحتياطي وترجماتها وملف تثبيت مهام الجدولة وأدلة التثبيت والقبول والاختبارات.
- إنشاء النسخ والتحقق منها والاستعادة لم يتغيروا.
- كل اختبارات النظام ناجحة.

## نوفمبر 2026 — التحقق الهيكلي من الرقم القومي (فرع ui-overhaul)

بموافقة مالك النظام، طوّرت **Instinct** فحصًا هيكليًا للرقم القومي المصري للموظفين المصريين:

- عند إدخال قيمة جديدة للرقم القومي (إضافة موظف، أو تغيير القيمة في تعديل، أو اعتماد طلب تغيير بيانات، وكذلك عبر مساعد AI) يُرفض أي رقم لا يطابق بنية الرقم القومي: 14 رقمًا، قرن ميلادي صحيح (2 أو 3)، تاريخ ميلاد حقيقي، وكود محافظة معروف. لا يشمل الفحص خانة التحقق الأخيرة لأن خوارزميتها غير موثّقة رسميًا.
- الحقل يبقى اختياريًا، والقيم القديمة المخزّنة لا تُعاد مراجعتها ولا تتأثر، والموظف الأجنبي معفى (يُطلب رقم الباسبور كالمعتاد).
- كل اختبارات النظام (429) ناجحة.

## نوفمبر 2026 — تطوير شامل للواجهات (فرع ui-overhaul)

طوّرت هذه المجموعة من التغييرات بواسطة **Instinct** بناءً على طلب مالك النظام ومراجعته للقطات التصميم:

- ثيم «ليلة الفندق» الذهبي على كل الصفحات (خلفية كريمية، أزرار ذهبية، قائمة جانبية كحلية) مع إبراز اللغة النشطة في مبدل اللغة.
- إضافة شعار الفندق داخل النظام: بادج أبيض بجانب الاسم في القائمة الجانبية، وفوق الاسم في صفحة الدخول.
- صفحة دخول بخلفية كحلية غامقة ولمعة ذهبية، عنوان «تسجيل الدخول»، وزرار «دخول».
- اسم الفندق أصبح M.Y. BUSINESS HOTEL بحروف كبيرة، مع إضافة الاسم الصيني 米亚酒店 تحته في القائمة الجانبية وصفحة الدخول.
- جملة «Developed by Abu Younes / Abu Dalida · 2026» (بالتناوب حسب الصفحة كما كانت) متوسطنة بشكل محسّن في كل الصفحات.
- تحويل فقرات التعليمات الطويلة إلى تلميحات قابلة للطي «تعليمات ⓘ» في 9 صفحات لتخفيف الزحمة.
- مصطلحات السلف أوضح: «سلفة شهرية (تُخصم من راتب الشهر)»، «المتبقي من السلفة الشهرية»، «المتاح للسلفة الشهرية»، «الحد الأقصى 25% من الأساسي».
- إثراء صفحة مساعد AI ببطاقات القدرات وأمثلة قابلة للنقر.
- تحديث الترجمات الإنجليزية والصينية ودليل الاستخدام USER_GUIDE.md بما يطابق الواجهة الجديدة.
- كل اختبارات النظام (351) ناجحة بعد التغييرات.

## نوفمبر 2026 — هوية الموظف (مصري/أجنبي)

- إضافة حقل «الجنسية» للموظف (مصري / أجنبي) وحقل «رقم الباسبور»: المصري يظهر له الرقم القومي، والأجنبي يُطلب رقم باسبوره إجباريًا، ورقم الموظف التلقائي مستقل في الحالتين. مع منع تكرار رقم الباسبور وترحيل قاعدة البيانات (0027) وترجمات إنجليزية وصينية. طوّرته **Instinct** بطلب المالك، وكل الاختبارات (352) ناجحة.

## نوفمبر 2026 — إعادة تصميم التقارير (فرع ui-overhaul)

طوّرت **Instinct** إعادة تصميم شاشة التقارير وشاشة نتيجة التقرير وفق التصميمين اللذين اعتمدهما مالك النظام:

- شاشة طلب تقرير موحّدة: اختيار نوع التقرير (رواتب، حضور، سلف وخصومات، إجازات، إجراءات الموظفين، تقرير شامل)، فترة جاهزة أو مخصّصة، ونطاق كل الموظفين أو قسم أو موظف بعينه، مع اختيار الحقول المضمّنة بالتحديد الفردي لكل حقل.
- حفظ إعدادات التقارير كقوالب جاهزة للاستخدام المتكرر (إنشاء/استدعاء/حذف) مع ترحيل قاعدة البيانات (0028).
- شاشة نتيجة التقرير: ملخص أعلى الصفحة، جدول مُجمَّع حسب الأقسام، وملخص جانبي للمقارنة مع الفترة السابقة. عند تفعيل «مقارنة عادلة» تُفصل مجموعات المستمرين والمنضمين والمغادرين ويُعرض إن كانت المقارنة لكل الموظفين أم للمشتركين فقط (الميزة اختيارية بطلب المالك). المقارنة مع الفترة السابقة تعتمد بيانات رواتب تلك الفترة لا الحالة الحالية للموظف.
- تفصيل مبالغ الرواتب لكل موظف (المكافآت، الخصومات، السلف، الغياب، الإضافي، صافي الراتب) داخل شاشة النتيجة وملحق في ملف PDF.
- تنبيهات بيانات: موظفون بلا راتب محسوب في الفترة وأيام حضور غير مراجعة، مع التمييز بين الغياب في البيانات والصفر.
- تصدير Excel بأوراق متعددة (التقرير، الملخص، المقارنة، تفصيل الحساب، التنبيهات، بيانات الاستخراج) باتجاه عربي، وPDF بعدد الصفحات «صفحة X من Y» ووقت الاستخراج ومساحات توقيع.
- ترجمات إنجليزية وصينية كاملة لكل نصوص التقارير الجديدة، وتحديث دليل الاستخدام.
- كل اختبارات النظام (366) ناجحة بعد التغييرات.

## نوفمبر 2026 — حماية الدخول وسجل المراجعة وقسيمة المرتب (فرع ui-overhaul)

طوّرت **Instinct** حزمة تحسينات أمنية وتشغيلية بطلب مالك النظام:

- حماية تسجيل الدخول: بعد محاولتين فاشلتين متتاليتين يُقفل الدخول مؤقتًا ساعتين مع رسالة توضح مدة الانتظار، ويُسجَّل القفل في سجل المراجعة، مع خطاف إشعارات (webhook) يعمل عند حدثَي القفل وكل دخول ناجح — الإرسال الفعلي للواتساب يتطلب تجهيز مزوّد خدمة وربطًا بالإنترنت.
- صفحة تغيير كلمة مرور المدير من مجموعة «النظام».
- سجل مراجعة للقراءة فقط: الإجراءات المهمة مرتبة من الأحدث، مع بحث وترشيح بنوع العنصر والتاريخ وترقيم صفحات، وأسماء الإجراءات والعناصر مترجمة.
- قسيمة مرتب PDF لكل موظف من صفحة مسير الرواتب: المستحقات والخصومات والصافي وحالة الصرف ومساحتا توقيع، باللغات الثلاث.
- تنبيهات لوحة التحكم: مجلد النسخ الاحتياطي غير مضبوط، لا نسخة ناجحة، قِدم آخر نسخة ناجحة (7 أيام أو أكثر)، فشل آخر نسخة، وموظفون نشطون بلا رقم بصمة.
- ترجمات إنجليزية وصينية كاملة لكل الشاشات والتنبيهات والقسيمة، وتحديث دليل الاستخدام.
- كل اختبارات النظام (396) ناجحة بعد التغييرات.

## نوفمبر 2026 — تنبيهات الدخول عبر تيليجرام (فرع ui-overhaul)

بعد موافقة المالك على استبدال نقل التنبيهات الخارجي من واتساب إلى تيليجرام (حل رسمي مجاني):

- تنبيه تيليجرام فوري عند كل دخول ناجح وعند إيقاف الدخول المؤقت لمدة ساعتين بعد محاولتين فاشلتين، عبر Bot API الرسمي المجاني؛ فشل الإرسال لا يعطّل تسجيل الدخول أبدًا.
- قسم «تنبيهات تيليجرام» في صفحة تغيير كلمة المرور: حفظ رمز البوت محليًا، ربط المحادثة الخاصة برابط أحادي الاستخدام صالح 15 دقيقة (رمز عشوائي قوي يعود من تيليجرام عبر زر Start، ولا يُقبل غير محادثة خاصة واحدة تحمل الرمز نفسه — لا مجموعات ولا «أحدث محادثة»)، رسالة تجريبية، اختيار لغة التنبيهات (عربي/إنجليزي/صيني)، وتفعيل/إيقاف. تغيير رمز البوت يُبطل الربط القديم تلقائيًا.
- نصوص التنبيهات والواجهة ثلاثية اللغة، والاختبارات (411) ناجحة، والواجهة تحققت بصريًا باللغات الثلاث.
- الإعداد يتطلب إنشاء البوت من @BotFather وضغط Start مرة واحدة (البوت لا يبدأ المحادثة)، وجهاز الفندق يحتاج إنترنت للإرسال.

## نوفمبر 2026 — تشفير النسخ الاحتياطية بكلمة سر (فرع ui-overhaul)

طوّرت **Instinct** تشفير النسخ الاحتياطية بكلمة سر يختارها المالك، بعد اختياره لهذه الطريقة مع علمه بأن نسيانها يجعل النسخ المشفّرة غير قابلة للفتح:

- تُشفَّر النسخ الجديدة بمفتاح عشوائي AES-256-GCM على دفعات، ويُغلَّف المفتاح بمفتاح مشتق من كلمة السر (scrypt)، فيستمر النسخ المجدول تلقائيًا دون إدخال كلمة السر، بينما تُطلب كلمة السر عند الاستعادة.
- صفحة النسخ الاحتياطي: قسم لتعيين/تغيير كلمة سر التشفير مع تحذير فقدانها، وحقل كلمة السر في نموذج الاستعادة للنسخ المشفّرة.
- ملف مفتاح الاسترجاع (لا يحتوي المفتاح الصريح) يُحفظ بجوار النسخ لفتحها بكلمة السر بعد تثبيت جديد وفقدان قاعدة البيانات.
- الاحتفاظ التلقائي والتراجع بعد فشل الاستعادة يدعمان النسخ المشفّرة، والتحقق من النسخة يتطلب كلمة السر.
- إصلاح خطأ كان سيمنع تسجيل الاستعادة عندما يتجاوز مسار النسخة 80 حرفًا في سجل المراجعة.
- ترجمات إنجليزية وصينية كاملة، وتحديث دليل الاستخدام، وكل الاختبارات (403) ناجحة، مع تجربة فعلية كاملة لإنشاء نسخة مشفّرة واستعادتها بكلمة السر على PostgreSQL حقيقي.

تشديدات بعد المراجعة الفنية:

- إضافة اعتماد `cryptography` الصريح إلى متطلبات التثبيت؛ تثبيت نظيف من الصفر يجمع الاختبارات ويشغّلها كاملة بلا أخطاء.
- التشفير يفشل مغلقًا: أي تلف في سجل التشفير المخزّن يوقف النسخ والاستعادة برسالة واضحة بدل إنتاج نسخة غير مشفّرة بصمت، ويُحمَّل مفتاح البيانات قبل بدء أي عمل.
- مسار استرجاع موثّق للفقدان الكامل: الأمر `python -m app.restore_cli --archive ...` يستعيد نسخة مشفّرة على تثبيت جديد بقاعدة فارغة عبر كلمة السر وملف المفتاح بجوار النسخ، بنفس التحقق والتراجع التلقائي، مع تأكيد كتابي قبل الاستبدال.
- توثيق تحذير تغيير كلمة السر: النسخ القديمة المحفوظة من ملف المفتاح تبقى تفتح النسخ بكلمة السر القديمة ويجب حذفها، وإضافة فحوص قبول لمهام النسخ المجدولة وتجربة الاستعادة على تثبيت جديد.
- أمر الاسترجاع `app.restore_cli` ثلاثي اللغة (عربي افتراضيًا مع `--lang en` أو `--lang zh` أو MYHOTEL_LANG) ورسائل أخطائه مترجمة بما فيها كلمة السر الخاطئة وتلف سجل التشفير، وتوثيق أن استعادة نسخة أقدم من آخر تغيير لكلمة السر تُرجع كلمة السر الأقدم فعّالة مع الخطوات الآمنة لإعادة التدوير فورًا.


## نوفمبر 2026 — المقترحات الستة المعتمدة (فرع ui-overhaul)

- قائمة الموظفين: بحث نصي (الاسم/الكود/الرقم القومي/الهاتف)، فلاتر القسم والفرع والحالة، ترقيم صفحات مع بقاء البحث والفلاتر ثابتة، وترقيم مستقل لطلبات تصحيح البيانات مع بقاء كل الطلبات قابلة للوصول، وتقييد تحميل سجل التغييرات بموظفي الصفحة المعروضة فقط.
- صور الموظفين: تصحيح اتجاه صور كاميرا الموبايل تلقائيًا عند الرفع (EXIF) فلا تظهر مائلة أو مقلوبة.
- التوقيتات: كل الطوابع الزمنية تُخزَّن الآن كقيم UTC واعية المنطقة الزمنية، وحدود تواريخ التقارير وسجل المراجعة ومهلة الإجازة المخططة تُفسَّر صراحةً بتوقيت القاهرة (شتاءً UTC+2 وصيفًا UTC+3) فلا تتأثر بإعداد المنطقة الزمنية لجلسة قاعدة البيانات. لم تُعدَّل أي سجلات قديمة.
- قائمة اختبار القبول: بنود جديدة للقفل بعد محاولتين وصفحة كلمة المرور وسجل المراجعة وبحث الموظفين وترقيم الطلبات وصور EXIF وقسيمة المرتب وتنبيهات لوحة التحكم وفحص المنطقة الزمنية التشخيصي.
- كل اختبارات النظام (426) ناجحة بعد التغييرات.

##2026-11-24 HR reconciliation approval only
- Developed by Instinct: exact immutable HR approval/correction and audit, current-source review, reason/confirmation and role/session/restore gates. No posting, balance release or financial activation.

## Instinct, ordinary Windows compatibility check, 2026-11-25

Added a synthetic BIFF8/XLSX parser compatibility-only workflow. It uses a disposable Windows2022 runner and exact temporary parser dependencies, checks source hashes and duplicate/source preservation, and removes its temporary runtime. It does not change the production Windows refusal gate or establish LPAC/network isolation acceptance.

## Instinct, integrated Windows parser candidate preparation, 2026-11-25

Added a separate synthetic real-parser LPAC qualification candidate with bounded stdin/stdout, owned Job lifetime, canonical runtime holds and pinned source/runtime acquisition. Official Python3.14.10 replaces the old3.11.9 disposable baseline for this candidate. This does not enable the production Windows parser, change network policy or claim final security acceptance.

Instinct: preserve bounded trusted-native refusal diagnostics for candidate qualification; worker stderr remains discarded, security and limits unchanged.

Instinct: restore original explicit LOCALAPPDATA+SYSTEMROOT environment in real-parser candidate after measured CreateProcess error203; no capabilities or security limits changed.


## Instinct: bounded startup operation measurements, 25 November 2026

The separate Windows parser candidate now measures actual RX opens and unnamed SEC_IMAGE section creation for fifteen fixed runtime/system images on a dedicated thread impersonating the verified child token. No views are mapped or executed. Thread token identity, revert, join and handle cleanup are checked. This does not trace the child loader, clear dependencies for execution, or identify the cause of its previous C0000022 refusal. No capabilities, ACLs, environment, Job limits or production parser behavior change.

## Instinct: scoped debugger-observed startup, 25 November 2026

Separate parser candidate only: attach debugger to the actual suspended child, recheck token/Job, bounded event loop, fixed-label/status-only output. Temporary image-name-specific loader flag is restored with readback; non-DWORD prior value refuses unchanged. Native script parse and strict compile precede registry effects. This alters timing/exception flow, so results are diagnostic only, never normal execution acceptance. No raw debug text, memory dumps, relaunch, capabilities, ACL or Job changes. Empty debug output does not localize a cause.

## Instinct: debug-at-creation diagnostic baseline, 25 November 2026

The attach-based attempt refused at the resume gate with actual prior count unrecorded, not a new C0000022 finding. A separate diagnostic baseline now adds DEBUG_ONLY_THIS_PROCESS at creation alongside CREATE_SUSPENDED, holds the first creation event before user code, verifies identity/token/Job, records and requires exactly one prior suspension before continuing. No count normalization. Held file ownership is consumed before close; cleanup kills before releasing any failed gate and never detaches an unconfirmed live child. Effective inherited mitigation parity remains unverified. No production parser enablement or workload budget change.

## Instinct: corrected debug-created event sequence, 25 November 2026

The preceding distinct debug-created candidate timed out waiting for its first creation event before Resume, not a child parser failure. Move the single recorded exact-1 Resume after original suspended identity/token/Job checks and before waiting for the first creation event. The event is documented before user-mode execution; its exact identity/token/Job checks still precede Continue. No repeated resumes, zero-count acceptance, workload budget change, normal-execution acceptance or production enablement. If this supported diagnostic protocol refuses again, consolidate the tooling blocker rather than serial unqualified variants.


## Instinct: original Item2 overtime pay-basis correction,25 November2026

Production payroll overtime now uses the saved basic salary plus the selected month's actual performance bonus, divided by30 and the saved explicit rate divisor. Other bonus types remain excluded. Changing overtime hours or the performance award invalidates prior overtime approval and clears its money until explicit reapproval; saving equal values or changing an unrelated bonus preserves approval. Lateness and ordinary absence calculations are unchanged. This does not implement daily overtime awards, same-day attendance review, year close, cash settlements or the new leave-ledger production handoff. It does not mark Item2 complete.

Grounded in owner's23November19:18:47/19:31:57 pay-basis instructions, not a proposed peer permission matrix. Existing paid-item and approved/closed-run edit guards are preserved. Verification includes a fresh fully migrated synthetic PostgreSQL cluster for basis-change/invalidation/reapproval and paid/closed refusal, plus payroll routes, guards, simulations and AI preview regression. Existing route tests still use their own SQLite fixtures; they are not relabeled PostgreSQL acceptance.


## Instinct: scoped report-preset save/delete correction, 25 November 2026

Applies the owner-approved Item4 report-preset correction from Mido's proposal and independent review. Saving an existing name checks the stored report's existing role scope while holding the row lock. A competing create uses a savepoint, then re-reads and checks the winning row. Deletion locks and checks the current stored scope too. Shared in-scope presets remain shared; no ownership or role policy is changed.

Qualified on Python3.11.18 against a disposable migrated PostgreSQL database with real FastAPI login, sessions, CSRF and concurrent requests, plus existing report/role tests. The opt-in PostgreSQL qualification refuses non-loopback databases or a database not named synth. This narrow correction does not complete Item4 and includes no Item2 daily-overtime schema or UI changes.


## Instinct: source/status documentation correction,25November2026

Added one current source/status index and marked older operational checkpoint records as historical. Corrected the README's obsolete single-account and HR-only overtime claims. Recorded the distinct integrated LPAC and committed ordinary-AppContainer measurement artifacts, the measurement's preflight failure, unfinished Item2 qualification and the unresolved historical archive recovery. No application, migration, experiment or deployment change is included in this documentation-only correction.

## 2026-11-25 UID foundation
- Immutable canonical per-table sync_uid on four base entities, migration0067 from0065; integer IDs and business history unchanged.
- Real migration/default/immutability/failure-rollback/downgrade and populated4entity dump/restore plus behavioral guard proof. Targeted417pass6skip, not whole-suite/device/network acceptance.
- Required pre-upgrade verified backup/tested restore and DDL maintenance window documented; populated downgrade refuses, restore backup for rollback. Held0066 not adopted.

## 2026-11-25 Local AI refusal display and pinned loopback transport
- Preserve safe actionable refusals in AR/EN/ZH through finite authored/domain catalogs and bounded parameters; unknown internal text is generic, localized marker alone not trusted.
- Control local-model protocol/body failures; pin verified loopback numeric destinations per status/POST while preserving strict HTTPS original-host verification and proxy/redirect refusal.
- Actual authenticated migrated-PG review/approve/CSRF/role/replay tests plus temporary-TLS/rebinding/IPv6/cleanup cases. Composed526pass4SQLite-onlyskip, not actual-model/native/hotel/global-egress acceptance.


## Instinct,2026-11-25,monthly date preflight1706

- Verified: validate exact selected monthly calendar arithmetic before database/render/save and return the existing localized invalid-month reason instead of implementation year errors. No arbitrary year cutoff, custom-report or role change.
- 180 focused tests passed, zero skipped, two warnings; 44 new cases including actual HTTP translated refusals and boundary-neighbor PDFs/save ranges. Original probes already returned400, not a reproduced500. Independent source review accepted; reviewer did not rerun tests. See docs/MONTHLY_DATE_BOUNDS_1706.md.

Final shared-tree qualification: 180 passed, zero skipped, two warnings, 32.42 seconds; 44 new boundary tests including nine preserved modifier-only rejection cases. Independent acceptance was static source review, not test execution. No visual/layout acceptance claim.


## Instinct,2026-11-25,authgate1709andCI1707

Fix actual middleware/auth shared-lock queue cycle by fail-closed try-lock503/Retry-After5, preserving existing gate/exemptions/auth/epoch. Repair Arabic count-vs-name selector regressions and UID dump/restore test client-tool portability, no skips.222focusedsharedpass0skip29warnings60.58s; independent source review, no reviewer execution. NewWindows immediate-process failure remains unexplained/unfixed. Journal1704notadopted. See docs/AUTH_GATE_AND_CI_1709.md.

Busy/retry reason is neutral and localized, not an assertion that restore is definitely active; no polling expansion.

Final supported Python3.11.18 shared verification after neutral AR/EN/ZH message:222passed0skipped29warnings60.58seconds. Static source acceptance received; no independent test rerun.

## 2026-11-25, Instinct: explicit three-balance manual opening application

- Add the owner-selected inline review/application on the existing page with separate reason/confirmation, exact immutable ledger/audit receipt and safe retry. Source confirmation is not ledger application.
- Add strict0068 manual baseline identity, canonical W/H tracking and read-only receipt verification. Preserve historical register facts, existing posted/closed evidence guards, permissions and admission. No monthly accrual/cash/year-close activation.
- Complete default inventory in13 disjoint runs:2558pass47existing-skips. Separate enabled synthetic concurrency case passes after test-only alignment to intentional1709 busy503, not a product gate change. ActualHTTPPG/CSRF/locales/races and inspected UI evidence have bounded scope. See MANUAL_OPENING_APPLICATION_1708.md.

## 2026-11-25, Instinct: match hosted PostgreSQL client tools to service

- Select and verify major16 dump/restore tools for the Linux postgres:16 service instead of relying on runner PATH. Preserve complete migration/suite and fail-closed restore checks.
- Record the exact hosted3fdd UID restore failure and local real roundtrip evidence. Not hosted-green or Windows acceptance. Product PATH-first backup compatibility remains a separate lead. See HOSTED_PG_CLIENT_1744.md.

## 2026-11-25, Instinct: usable local-model settings and bounded polite command routing

- Honor install.env/process model and local URL settings with documented alias/precedence, UTF8BOM handling and fixed reader warnings; keep default unchanged and loopback/pinned transport intact. Remove unmeasured model-suitability claims, not a production model approval.
- Route bounded everyday AR/EN/ZH write phrases to the existing explicit-review gateway, preserving read/explanation cases and unchanged execution/consent gates. Add actual HTTP proposal-to-review/approval proof, synthetic model only.
- Add current monthly-role and realPG nonfinite amount characterization tests without product policy or finance changes.598passed4existingSQLitevariantskips in focused qualification; see AI_CONFIG_ROUTING_1747.md.


## Instinct 1751: hosted Ubuntu runner pin

563329e hosted Linux log proved Ubuntu26.04 could not locate postgresql-client-16 before migrations/tests. Pin ubuntu-24.04, whose official inventory and Noble package source carry PG16. Keep strict absolute/effective client validation, unchanged PG16 service/full suite/Windows. Details and source URLs: docs/HOSTED_PG_CLIENT_1751.md. Hosted success remains unverified until next run.


## Instinct1756: reviewed return registration

Normal POSIX PostgreSQL HR source-review->pendingattendance->P+A/W/H/S/U factual register path, separate immutable0069receipt and verified exact retry, no leave approval/debit/accrual/payroll/month-close. Existing synthetic harness and restore gates unchanged. Windows isolated parser still unavailable and refuses without mutation.25targetedpass0skip onPython3.11.18/PG16.2; independent focused static review accepted after corrections, actual AR390/EN/ZH pixels inspected. Full boundary, source locks, replay and original owner authority: docs/REVIEWED_RETURN_REGISTER_1756.md. This completes a supported register prerequisite, not monthly accrual or Windows/device acceptance.


## Instinct1759: preserve application warnings through in-process migration

fileConfig now keeps existing application loggers enabled; original warning tests unchanged. Real migrated-PG regression fails old behavior and passes fixed behavior. Two existing source checks explicitly readUTF8. Isolated44pass13warnings, independent focused source review accepted. Actual852Linux firstshard3AIwarningfailures identified, no full hosted green or Windows parser claim. Details:docs/MIGRATION_LOGGING_1759.md.
