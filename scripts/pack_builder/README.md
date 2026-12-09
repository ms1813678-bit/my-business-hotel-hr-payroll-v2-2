# Forms and reports pack builder

Builds the synthetic demo database and renders one reviewable PDF of every printed
form and report the app produces, from a given commit. Nothing here touches real
people or real money: the employees, salaries, attendance and advances are invented
by `seed.py`, `seed2.py` and `extra.py`.

## Demo only

- Every record is synthetic. Do not point these scripts at a database that holds real data.
- The demo accounts (`pack-admin`, `pack-finance`) exist only in the throwaway local
  database these scripts create. Their password is read from `PACK_DEMO_PASSWORD`
  and is never stored in this repository.
- `PACK_SESSION_SECRET` must be at least 32 characters (the app refuses a shorter one).
  It only guards that local database, so any random string of that length will do.

## What it produces

`/tmp/out/pack.pdf` - one PDF, an index section and bookmarks, every document in
Arabic, English and Chinese UI order. The first cover page names the short SHA of the head checked out
in `/tmp/repo` and marks the pack as synthetic data, so a pack always says which head it came from. Around 129 documents and 280 pages with the
demo data below.

Documents: leave, late-arrival/early-leave, overtime and advance request forms (blank,
filled, from a draft record, on an installment plan), clearance (blank, filled, Word),
work-start receipt (print page, Word), job application, experience certificate, salary
certificate (blank, filled print, filled Word), payslip, employee card, payroll
register, monthly report with all eleven options, the six custom reports
(comprehensive, payroll, attendance, advances, leave, staff actions), the security
month and two weekly schedules.

## Demo data the scripts create

`seed.py`: two admins, four departments, six employees.
`seed2.py`: approved October 2026 attendance, a draft leave record, one approved
advance with a single deduction, the department files, then payroll run 1 (October
2026) closed with its register approved by a finance-role account.
`extra.py`: an advance of 1,000 over three installments (to exercise the printed
installment rounding) and a leaver whose service ends 04/12/2026 (for the clearance
prefill).

## Requirements

- Python 3.11 virtualenv at `/tmp/v311` with `requirements.lock`, plus
  `pgserver pymupdf pillow pytest`.
- PostgreSQL from `pgserver`, listening on 127.0.0.1:5433, database `hotel`.
- LibreOffice (`soffice`) and headless Chrome (`google-chrome`).

## Rebuild order

All paths assume the repo at `/tmp/repo` and the scratch directory `/tmp/out`.

1. Clone the repo and check out the head the pack is built from.
2. Create the virtualenv and install the requirements above.
3. Start PostgreSQL from `pgserver`, create the `hotel` database, run
   `alembic upgrade head` in the repo.
4. `. /path/to/env.sh` with `PACK_DEMO_PASSWORD` and `PACK_SESSION_SECRET` exported.
5. `python seed.py`, `python seed2.py`, `python extra.py`.
6. `python gen.py`, then `python gen2.py`. This writes `/tmp/out/files` and
   `/tmp/out/manifest.json` and takes about 90 seconds.
7. Convert the Word and Excel files to PDF for the merge:
   `soffice --headless --convert-to pdf *.xlsx *.docx` into `/tmp/out/lo`.
8. `python build.py`. This writes `/tmp/out/pack.pdf` and `/tmp/out/rows.json`.

## Two things that trip up a rebuild

- **`rows.json` page numbers are body-relative.** They start at 1 for the first
  document page. The pack puts the index section first, so add the number of index
  pages (three with this demo data) to get the absolute page in the PDF.
- `gen.py` writes 120 documents and `gen2.py` adds the six salary-certificate files;
  with `extra.py` the three installment forms make 129. If a step is skipped the
  manifest and the index will be short without failing loudly.
