# Three-source attendance: contracts (U0)

Decision: Mo, 4 Dec 2026 18:10 (see app/threeway_types.py header). Fingerprint is primary; shift schedule with leaves is second; department Excel is third.
Management has no schedule. Differences go to review with reason and difference; matches auto-approve; HR may pass a review item.

## Files every unit honours
- app/threeway_types.py: DayFacts, DayContext, Issue, Verdict, ISSUE_CODES. Change only through the integrator.
- app/threeway_plugins.py: add `router(templates)` and `TEXT` to your own module; the integrator adds the module name to PLUGIN_MODULES. Do not edit app/main.py or app/i18n.py.
- tests/helpers/month_fixture.py: the only way new tests build a month.

## Module names (one owner each)
U1 app/schedule_models.py (+ models.py table classes, migration 0122_schedule_weeks); U2 app/schedule_workbook.py; U3 app/schedule_return.py; U4 app/schedule_routes.py;
U5 app/threeway_adapter_schedule.py (security part); U3 provides the weekly part of the same adapter through a function the adapter calls;
U6 app/threeway_adapter_fingerprint.py; U7 app/threeway_adapter_department.py; U8 app/threeway_compare.py; U9 app/threeway_text.py;
U10 app/threeway_review_routes.py + app/threeway_review_store.py; U11 edits attendance_workflow/payroll_workflow gate; U12 removal; U13 app/request_form_routes.py;
U14 app/schedule_month_view.py; U19 migration 0123_drop_program_columns.

## Migration numbers
0122_schedule_weeks (U1, down_revision 0121_payroll_deduction_decisions); 0123_drop_program_columns (U19, down_revision 0122_schedule_weeks). No other unit adds a migration.

## Rules
- Weeks: Saturday to Friday (housekeeping, reception). Security: monthly, day 1 to month end. Schedule cells are keyed by DATE, so a week straddling two months needs no special case (U14, derived from the work-date rule).
- Overnight shifts keep the work date they start on. A fingerprint out punch on the 1st of the next month belongs to the previous month's night shift.
- Comparator tolerance uses the existing ShiftPattern match_before/after minutes. No new number.
- Wording: new AR/EN/ZH sentences are drafted in your own TEXT module and go to Mo for approval before merge. Reuse existing approved strings first.
- Departments and job titles stay English in every language. Each language page is pure.
- No-touch: main, verification/*, tests/*_independent.py, RUN_ONCE.txt, test_hr_manager_role_title.py and its allowlist, windows-stop-script-probe.yml; ui-overhaul is pushed only by the integrator. Test data only.
