# Multi-instance sync harness

One main process and two device processes (roles: assistant, finance), each with
its own PostgreSQL cluster (pgserver, or external PG). Test data only.

    python -m tests.sync_harness.run [--scenario NAME ...] [--json-out F] [--keep --work-dir D]

20 scenarios cover docs/SYNC_DESIGN.md section 5: two-way edits, same-field
conflict accept/reject, delete vs edit, offline reconnect, interrupted sync at
each step (process killed via fault hook), duplicate code, hidden-field and role
visibility, restore refusal, replay, clock skew, atomic main rollback, and a
seeded random run checking no lost change and equal databases.

Engines: `--engine reference` runs the reference engine in this folder (a test
double of the design interface). `--engine product` runs the product-core
engine: the real `app/sync_*` modules (change log, apply/plan, executor, rules,
decision layer, export filter) with harness glue in the gaps the design note
leaves to later stages; `product_engine.py` and `product_device.py` docstrings
spell out exactly which parts are real and which are glue. Product sync state
lives in the real `sync_*` tables; the `harness_sync_*` tables become the
observation surface the scenarios read. `--engine auto` uses app.sync_session
when it exists, otherwise the reference engine; `--engine app` fails loudly.
Passing against the double proves the harness, not the product; passing against
`product` exercises the product code paths that exist today. CI runs both
engines and uploads both reports.

Two limits of the product engine to keep in mind when reading a green run:

* The edit policy is GLUE, not decided policy. `may_edit` lets a role edit what
  it may read, so finance edits (including salary) are applied. The real 4b
  policy is finance read-only with salary edits refused; until D6 is decided,
  green here means the core merge logic works, NOT that the 4b edit policy is
  enforced.
* The harness drives the sync engine through the harness contract, not through
  the HTTP routes of stages 3, 4a and 4b; those routes are out of scope here.
