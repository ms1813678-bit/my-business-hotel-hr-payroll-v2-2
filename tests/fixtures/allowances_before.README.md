# Allowances pre-change fixture

`allowances_before.json` records six synthetic no-allowance payroll cases from
ui-overhaul `d6e868b`. It was regenerated on that revision and compared byte for
byte with the initial fixture. The three production modules under test
(payroll_workflow.py, report_builder.py and payslip.py) matched the initial local
baseline exactly. It is characterization evidence, not a business-rule source.

Environment: Python 3.11.18, PostgreSQL 16.2, ReportLab 4.5.1. Use the repository
lockfile, which pins ReportLab 4.5.1, rather than the broader pyproject range.
PDF hashes also depend on fonts and the PDF rendering dependencies. Invariant
mode removes timestamps and document IDs, not renderer/font differences.

## Regeneration

Do not regenerate on an unexplained failure. First compare the financial fields
and independent Decimal oracles, then inspect any renderer/font changes. For a
planned renderer update, generate on the unmodified payroll baseline with the
new rendering environment. Do not bless a payroll change by regenerating its
expected fixture. Review the resulting PDF layout separately before adopting
new PDF hashes.

With a local migrated test DATABASE_URL and dummy SESSION_SECRET configured,
run from the repository root in the selected environment:

```python
import json
from tests.test_allowances_no_rows_characterization import CASES, capture, FIXTURE

FIXTURE.write_text(
    json.dumps({case: capture(case) for case in CASES}, indent=2, sort_keys=True) + '\n',
    encoding='utf-8',
)
```

Then run:

```
python -m pytest -q tests/test_allowances_no_rows_characterization.py
```

Review the fixture diff. Any financial-field change is outside a renderer-only
refresh. Retain the independent Decimal checks and existing payroll tests.

## PDF byte comparison is environment-gated (30 Nov 2026)

On the GitHub Linux and Windows runners the payslip PDF hashes differ from this fixture while the money fields and the
production modules (checked against d6e868b) are unchanged. `test_no_allowances_matches_prechange_bytes` therefore compares
the money fields always, and the PDF hashes everywhere except GitHub Actions (`GITHUB_ACTIONS=true`), where they are
skipped unless `ALLOWANCES_FIXTURE_PDF_BYTES=1` is set. A payslip is still built in ar, en and zh in every run.

## Arabic payslip hash (2 Dec 2026)

The `ar` payslip hash of four cases changed once because the Arabic overtime label now reads "الوقت الإضافي"
(label wording only). Money fields and the `en` and `zh` hashes were checked equal before the `ar` hashes were
replaced.
