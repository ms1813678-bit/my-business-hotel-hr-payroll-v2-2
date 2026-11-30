# Item 9: power-cut and outage test plan, and gaps for the final product review

Status: plan only. Nothing in section 2 has been run on a Windows runner. Section 1 is covered today by
`tests/test_item9_connection_loss_atomicity_pg.py` (Linux, PostgreSQL 16). Synthetic data only; no hotel laptop.

## 1. What a power cut can and cannot do (what to prove)
1. A write that was not committed is gone and leaves nothing half-done (advance payment, payroll close).
2. A committed write is still there after an abrupt server stop (durability).
3. After the restart the app starts, the same action can be repeated once, and nothing is counted twice.
4. A backup that was running when the power went is not trusted as a good backup.
5. The files the app writes outside the database (uploads, exports) are not left half-written under the final name.

## 2. Runner plan (GitHub `windows-2022`, PostgreSQL 16 installed by the job, PowerShell 7)
Each step fails the job on a wrong result. Use a throwaway data directory under `$env:RUNNER_TEMP`, a local port, and a
dummy session secret. The immediate stop below is the closest a runner gets to a power cut (no clean shutdown, no
checkpoint); it does not test the disk cache or the laptop battery.

| # | Step | How | Pass condition |
|---|------|-----|----------------|
| W1 | Install and start the app stack | `scripts/windows/setup.ps1` then `start.ps1` on a temp data directory | `/health` answers |
| W2 | Create synthetic month with one approved advance | existing `scripts.initialize_database` plus the synthetic seed used by the PG tests | rows present |
| W3 | Open a write transaction, do not commit | `psql` session: mark the advance paid inside `BEGIN`, keep it open | row visible only to that session |
| W4 | Cut the power | `pg_ctl stop -m immediate -D <data>` (equivalent: `Stop-Process -Force` on `postgres.exe`) | server down, no clean-shutdown message |
| W5 | Restart and read | `pg_ctl start`, then query | advance still `approved`, no paid stamp, installments `scheduled` |
| W6 | Durability | before W4 commit a second synthetic row in another session | that row present after W5 |
| W7 | Repeat the action once | run the payment again through the app | one paid advance, one set of installments |
| W8 | Payroll close cut | run `approve`, start `close`, cut at the first write (hold the transaction with `pg_sleep` in a test hook or a locked row), restart | run still `approved`, no installment consumed; second `close` succeeds once |
| W9 | App killed (not the database) | `Stop-Process -Force` on the python process during an upload or export | no file under the final name that fails its own checksum; app restarts |
| W10 | Backup interrupted | start `scripts/backup` task, kill it midway | archive absent or rejected by `verify_backup_archive`; the next backup runs; nothing deleted |
| W11 | Windows startup after crash | reboot cannot be done on a runner: run `start.ps1` twice in a row after a force-kill | second start does not leave two servers or a stale lock |
| W12 | Scheduled-task catch-up | `windows-backup-tasks.yml` already proves `StartWhenAvailable` is true and battery rules are off | unchanged |

Suggested workflow file name: `windows-power-cut-probe.yml`, `workflow_dispatch` only, `permissions: contents: read`,
`timeout-minutes: 20`, no secrets. Not added to the patch, because it has never run and the repository already carries
many probe workflows; add it only when the integrator wants it.

What stays untestable without the hotel laptop: a real power loss with the disk write cache on, the UPS behaviour,
Windows fast-startup, and antivirus holding a file at the moment of the cut. Say so in the final review.

## 3. Gaps for the final independent product review
Found while writing the item 9 tests (a source check, not a decision):
1. **Leave rollover is gated.** January 2027 earning is refused until a reviewed 2026 year-transition checkpoint exists,
   and that checkpoint needs the 2026 annual settlement, carry allocation and zero decisions first. The new test pins
   the refusal. The full close-2026-then-earn-2027 path was not simulated; it is the biggest open rollover scenario.
2. **Salary change notices (0103) and tier recalculation batches (0105)** are covered by their own tests but not inside the
   Oct 2026 to Feb 2027 payroll chain. A notice edit in the middle of a chain, and a tier recalc accepted while a later
   month is already closed, are not simulated.
3. **Allowances (0102) are not in the chain.** The chain uses one employee with no allowances.
4. **Advance retroactive rule.** An advance requested in one month and paid after the 5th of the next, or after that
   month's run is approved, moves to the open month. Only same-month payment is in the chain.
5. **One employee only** in the chain. Two employees with different snapshots in the same run are covered only by the
   unit tests, not by a closed run.
6. **Head-pin tests:** the combined chain now pins the five existing migration tests to `0106_advance_policy`; CI still needs to confirm them.
7. **Windows and power-cut evidence** does not exist yet (section 2).
8. **Repository text claims owner approvals** in comments and docs (for example in `app/advance_workflow.py`). The
   tests treat those as leads, not authority. The review should list the rules whose only source is such a comment and
   ask Mo to confirm or drop each.
9. **PDF fixtures** depend on the renderer and fonts; run them only in the lockfile environment.
