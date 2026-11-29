# HR form screens (items 9ب clearance, 9أ work-start receipt; Mo's list 8ب and 8ج)

Routes (system_admin only, real CSRF on every POST): `GET /forms`, `GET /forms/clearance`, `GET /forms/receipt`,
`POST /forms/clearance/print`, `POST /forms/clearance/docx`, `POST /forms/receipt/print`,
`GET /employees/{employee_id}/work-start-receipt.docx` (8ج; in `app/main.py`, fills the receipt Word template from the
employee record: name, position, national ID, hire date as the start date, today (Cairo) as the issue date; writes an
audit row `work_start_receipt_downloaded`; refuses with 400 when the employee has no national ID; a button sits in the
employee card's quick actions for system_admin only, shown disabled when no national ID is recorded).
Code: `app/forms_routes.py`, `app/forms_print.py`, `app/forms_texts.py`; templates `forms_*.html`. Tests: `tests/test_forms_screens.py`,
`tests/test_employee_work_start_receipt.py` (8ج download).

- Stateless: HR types the values; nothing is stored, no audit row, no payroll, leave or advance value is read or changed.
  The clearance dues backend (`clearance_dues.py`, `clearance_net_dues.py`) is not wired in: amounts are typed.
- Screens follow the UI language (Arabic primary, English, Chinese). The print page always has the Arabic sheet first (front)
  and the Chinese sheet second (back), one A4 page each (`@page`, page break). Sheets carry `data-no-translate`.
- Clearance wording is the text of `app/templates/forms/clearance.docx`, extracted by script into `forms_texts.py`.
  The Word download still uses that template.
- Input rules: values up to 120 characters, no line breaks or control characters, dates `YYYY-MM-DD`, amounts positive with at most
  two decimals (empty advance = 0), national ID 5 to 20 letters or digits.

## Provisional (writer's text, not from the owner's sample, needs Mo or a Chinese reader to confirm)
- Chinese reason labels (辞职, 合同期满, 解除劳动关系, 其他) and Chinese signature-line labels on the clearance back sheet.
- The whole work-start receipt text (Arabic and Chinese). The screen says so.
- The work-start receipt Word template (`app/templates/forms/work_start_receipt.docx`) is a LABELLED DEFAULT: Arabic front, Chinese back, the transparent logo on each sheet, and the same provisional wording as the print page (generated from `receipt_sheets` by `scripts/build_work_start_receipt_template.py`, so the two cannot drift). It is not the owner's sample. Check it with `python -m scripts.verify_work_start_receipt` (needs LibreOffice).

## Not built
- 9ت salary-statement form (مفردات المرتب): the sample has not arrived, no fields known.
- Saving a printed form. (8ج built the employee-record Word download route and button; the stateless print screen still types values by hand.)
