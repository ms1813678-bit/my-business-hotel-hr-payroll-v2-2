# Clearance dues (item 9, backend steps 1 to 3, pure code)

Code: `app/clearance_dues.py` (leave line), `app/clearance_net_dues.py` (salary line, net, debt).
Tests: `tests/test_clearance_dues_line.py`, `tests/test_clearance_net_dues.py`. No database, no screens, no migration, nothing posted.

## Owner decisions (relayed by the main agent from WhatsApp, 29 Nov)
- 12:32:44: salary for worked days = monthly pay / actual days in the month x days worked.
- 12:35:02: the unrecovered advance is deducted in full. If it exceeds the dues the remainder is a debt, the net stays negative, and the clearance stays open until the employee pays it.
- 12:39:02: ONLY basic salary enters all dues calculations and all deductions. Bonuses of any type are outside them (this supersedes the 12:32:44 note about approved bonuses).
- 12:41:42: the system computes the amount received and HR reviews it (`system_computed_hr_review`).
- 12:41:54: the advance cap is 25% of basic only (`advance_cap_basis`), no performance bonus.
- Earlier: six months or more, the days decided at settlement are added to the dues and no balance is touched. Before six months (hire day and last day both counted) the entitlement is cancelled and annual leave already taken is deducted.

## Leave line (`clearance_leave_line`)
- Source: the latest termination-decision audit payload. The form never takes its own leave days.
- Six months or more: decided days x basic / 30 is added. Before six months: taken days x basic / 30 is deducted (negative).
- Unknown or incomplete, or a row saved before the basic-only decision (old valuation text or no `information_valuation`): status `incomplete`, no amount, never zero, message says to save the decision again.
- Guards: `entitlement_cancelled` must equal `under_six_months`; decided days must be zero before six months; unknown valuation text, or a partial payroll basis, raises.
- Freshness: the caller recomputes the evidence digest; a missing or different digest is never fresh.

## Net dues (`net_dues`)
- salary due (basic only / actual days of month x days worked, rounded half-up once) + signed leave line - full advance balance. Not floored: negative = amount the employee owes (`debt_owed_by_employee`), `settlement_open` is true while a debt remains. An unknown advance balance makes the net incomplete.
- `debt_remaining(debt, payments)`: partial payments allowed, overpayment and non-positive payments refused.

## Writer defaults (not owner decisions)
Round half-up once per line; partial debt payments allowed; the system administrator marks payments.

## Design note: open settlement (not built; needs numbered mockups for the owner first)
- State is derived: open = a consumption row with debt > 0 and payments below it. No column, no migration.
- Payments: one append-only audit row each (`clearance_debt_payment`, one-time operation id, amount, actor, required reason, link to the consumption row).
- Screens: red "settlement open, remaining X" banner on the clearance preview, and a list of open settlements.
- The form is not shown as closed or final while open. No payroll or ledger effect.

## Where a bonus is still used (not dues)
Overtime rate and leave cash-out are basic only now (owner: 9:06:51 AM "1" for overtime, 12:43:29 AM "1" for leave cash), so a bonus is no longer in any rate or amount.
The performance bonus is still shown or paid in these places, as its own earnings line or display only: payroll items and payslip (gross earnings), the overtime day review screen, the pay-basis preview, reports, the payroll run screen and the decision screen's displayed payroll basis row (display only, not used in the amounts).

## The salary line carries the month's absence and lateness (Mo, 4 Dec 2026, option 1)
The salary line must equal what the employee is actually paid. It is the pay for the days worked less the month's absence and lateness deductions, with no second copy of the arithmetic:
- A payroll item exists for the last month: the item's own base salary less its own absence and lateness lines (a line HR cancelled reads zero, a lateness figure HR typed stays as typed). The item's net is not taken whole, because it also holds bonuses, the advance and other lines; bonuses stay outside dues (owner decision 29 Nov) and the advance is deducted separately.
- No item yet: `payroll_workflow.employee_month_deductions`, which calls the same functions `create_payroll_run` calls.
- Deductions larger than the pay: incomplete, reason `deductions_exceed_salary`. Payroll carries that excess to a next month a leaver does not have, so no amount is guessed.
Pinned by `tests/test_clearance_matches_payroll.py`: salary line equals the payroll net on both paths, and net dues equal salary line plus leave cash.
