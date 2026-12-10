# Three-device sync: design and test plan (draft, nothing built yet)

Status: design note, 27 Nov 2026. It describes what will be built and how it will be proven. It is not a claim that sync exists. Today only identity primitives exist (`sync_uid` on four tables, a read-only snapshot, per-role column visibility). No transport, conflict handling or applier is in the product. The append-only change log table and its module exist since migration 0084 (section 8), unused by any screen.

Sources: Mo's decisions of 23 to 27 Nov (the desktop-app decision record; his 27 Nov 04:47 to 04:49 answers behind rules 4, 7, 8, 9 and 10; and his 27 Nov 17:29 instruction that sync is tested by us in a sandbox and on GitHub, not postponed for lack of hotel PCs). Where this note and the project decisions notebook differ, the notebook and Mo's own messages win and this note changes.

## 1. Roles and shape

- One main device (the HR manager's PC). It owns the truth. Two other devices (the assistant manager, the finance manager) work offline and sync when they can reach the main device on the hotel network.
- The main device does not have to stay on. Other devices never talk to each other, only to the main device.
- Each device has its own local database. Sync moves changes, never whole databases.

## 2. Rules from Mo (each is a test below)

1. Different records changed on different devices merge silently.
2. Different fields of the same employee changed on two devices (for example name on one, salary on the other) both apply automatically.
3. The same field of the same record changed on two devices is a conflict. Both versions are shown with who changed it and when. The other device's change waits for the main administrator to accept or reject. Everything else keeps syncing meanwhile. For finance salary changes that overlap a newer main change, the administrator sees both values with dates and chooses to confirm both or accept one.
4. Delete on one device and edit on another goes to the conflict list. Nothing is deleted silently.
5. Data a role may not see never reaches that role's device (the per-role column lists in `app/sync_visibility.py`). An edit from a device to a field its role cannot see is rejected and the administrator is alerted.
6. All or nothing: if a sync is interrupted (network, power cut, any error) the whole sync is cancelled and redone from the start. No half-applied sync is ever left behind.
7. Duplicate employee code created offline: the main device gives the next sequential code. The offline device receives the new code and its local row is corrected.
8. A new employee created on an assistant device stays pending as incomplete, with an alert to the administrator, until the administrator completes it.
9. Instinct restored from an older backup: sync is refused until the administrator decides. Devices that are ahead of the restored main must not silently overwrite it or be overwritten.
10. The main device shows when it received each change.

## 3. Mechanism (proposed, to be confirmed in review)

- Identity: `sync_uid` already exists on departments, employees, leave types and leave records. Other tables join the sync only after their own contract and migration.
- Change log on every device: an append-only table of changes (entity, uid, field, old value, new value, device id, local time, a per-device counter, a hash chain for tamper evidence). Written in the same transaction as the business change.
- Per-device state on the main device: the last counter received from each device, so a retry never applies a change twice.
- Session: a device opens a sync session with the main device over HTTP on the hotel network (localhost-only binding stays the default; LAN binding is an explicit, administrator-enabled setting, with TLS or a pinned-key check to be decided before it is turned on). The device authenticates with its own device credential and its account role. The main device checks the role before sending or accepting anything.
- Apply on the main device: one database transaction per session. Validate every change (role may write this field, uid exists, value passes the same checks as the screens). Auto-merge when the rules above say so. Otherwise write the change to a conflict table and leave the business row unchanged. If anything raises, roll the whole session back and report a failed sync (rule 6).
- Return path: the main device sends, in one response, the changes the device is allowed to see since its last counter, plus any code corrections (rule 7). The device applies them in one transaction and then confirms; the main device records the confirmation.
- Restore guard: a restore epoch number stored with the database and sent in every session. A device whose epoch is newer than the main's, or whose last counter is ahead of the main's record for it, is refused with an explicit message (rule 9).

## 4. What a screen change needs

The conflict list, the incomplete-employee alert and the restore-refusal notice are new screens or banners. Mockups go to Sanad first, in Arabic first with English and Chinese text, before any template is written.

## 5. Proving it without hotel PCs

Test harness: start one main instance and two device instances as separate processes, each with its own PostgreSQL database and port, on one machine, talking over localhost. The same scenario runs on a Linux runner and on a Windows runner.

Scenarios (each has an expected final state and a data-loss check that compares row counts and a content hash across all three databases after sync):

- two-way edits on different records; different fields of one record; same field (conflict, then accept; then reject);
- delete versus edit; edit versus edit with the delete accepted;
- offline: stop a device process, change data on the main and the device, restart, reconnect, converge;
- interrupted sync at each step (kill the device process before send, during receive, before confirm; kill the main during apply): after retry the state equals a clean run, and no partial rows exist;
- duplicate employee code from two offline devices;
- role visibility: the finance device never receives assistant-only data and the assistant device never receives salary; a forged edit of a hidden field is rejected and alerts;
- restore the main from an older backup, then try to sync: refused;
- replay: sending the same session twice changes nothing;
- randomized runs: a seeded generator produces hundreds of operation sequences across the three instances with random disconnects, and checks the invariants (no lost accepted change, no silent overwrite, all databases equal after a final clean sync). The seed is printed so a failure can be repeated.

What CI can prove: the logic, the transaction behavior, process crashes, retries, role filtering and restore refusal, on Linux and on Windows processes and paths.

What needs the real hotel PCs: real network behavior (Wi-Fi, router and Windows Firewall prompts, sleeping laptops, address changes), clock differences between machines, antivirus interference, real disks, and real users. That stays the last step, outside every progress figure.

## 6. Build order (each item is a separate reviewed change)

1. This note, reviewed. 2. Change log and per-device counters on every device. 3. Instinct-side session apply with the merge rules and the conflict table, tested alone. 4. HTTP session and device credentials. 5. Device-side pull and apply. 6. Screens (after mockups). 7. The multi-instance CI harness with the scenarios above, growing alongside items 3 to 5, not after them.

## 7. Questions for Mo (answered 2026-11-27 18:57)

Mo answered "نعم" (yes) to both proposals below on WhatsApp at 2026-11-27 18:57:17 (wamid.HBgMMjAxNTAwMDY5Mzc1FQIAEhggQTVDNTJGQjI1RTAzNzU3NkM2NURBRTQ5RkIwMUMyNkUA), as a reply to the two questions the coordinator asked him; the one-word reply is read as yes to both. These are now the design.

- Decided: device credentials use a one-time pairing code shown on the main device and typed on the new device.
- Decided: LAN access. The app is bound to this PC only today. Sync needs the main device to accept connections from the two other PCs on the hotel network. LAN access is off by default, turned on by the administrator in settings, and only for the sync address.

## 8. Sync core, part 1a: what exists now (change log only)

Added: migration 0084 `sync_change_log`, `app/sync_change_log.py`, `tests/test_sync_change_log.py`. Nothing writes to the log yet (no screen or service calls it) and nothing reads it except tests, so no behavior of the product changes. This is not sync. It is the record sync will be built on.

- One row is one field change: device id, a per-device counter starting at 1, entity, uid, field, old and new value as snapshot_codec text, a canonical UTC time, the previous row's hash and its own hash. Markers `create` and `delete` use field `*`.
- Canonical time (from the harness finding 4): `YYYY-MM-DDTHH:MM:SS.ffffffZ`, UTC, fixed width. A naive time is refused.
- The database keeps the table append-only: no delete, no truncate, no edit. The one allowed update is the main device giving `main_seq` to a row once (NULL to a number).
- Parent references are logged as `<x>_uid` with the parent's uid, never an integer id. `branch_id` is refused until branches have a uid (open item below).
- The export carries the new value only. `old_value` stays in the log for the audit trail and is never exported, so a value a role may not see cannot leak through the old side of a change. `app/sync_device_export.py` then filters rows by role. Its `validate()` answers "may this role read this field", not "may it edit it"; edit rights per role are a separate rule nobody has set, so the applier must not use `validate()` for writes.
- The leave reason, cancellation reason and actor names are readable by all three roles in the current column lists (they are not assistant-only).

Proposals for the next parts (technical items 1 to 3 need no business answer; nobody has approved them yet):
1. Reference rows created by migrations (for example the leave type "annual") get a different random uid in every install. The sync uid of such a row will be derived from a fixed namespace and its natural key, so all installs agree. This needs a migration step and comes with part 1b.
2. `branch_name` is derived on the main device when exported. A device keeps it in a read-only, sync-managed cache keyed by branch uid. Branch renames are sent as new `branch_name` values.
3. The first full-state sync starts the device at the main's current `main_seq`, never at 0.

Mo's 27 Nov 21:22 voice note (wamid.HBgMMjAxNTAwMDY5Mzc1FQIAEhggQTUxQkY5NjREREIzNDUxQUJERTBGMTM5NDM3NDUyODAA), as the coordinator relayed and I checked in the channel: the main device enters the initial data, then it spreads to the other devices; each device sees only what it is allowed to see; he leaves the distribution to us. It is not a literal yes to "employees, departments and leave only on the other PCs", so the first-sync scope below is a proposal that follows from that note.

Proposed first sync scope (not decided by Mo in these words): employees, departments, leave types and leave records go to the other devices, each role filtered; payroll runs, advances and attendance reports stay on the main device.

Built in part 1b-i (`app/sync_apply.py`, pure, not wired): the decision step for one session, as described in its module docstring. It takes an explicit edit policy and has no default, because edit rights per role are an open item below.

Open items (not decided, not built):
- Edit rights per role: which role may change which field. Nobody has decided this. `validate()` is read visibility only and must not be used for writes.
- Rule 6 after Mo's voice note of 27 Nov 22:27 (wamid.HBgMMjAxNTAwMDY5Mzc1FQIAEhggQTU3MUNBNTQ5MTY2MTFDQTYzQkMyOUZCNEIyMUNCREYA). In meaning, not as a literal A or B choice: the sync data is not thrown away and re-entered from scratch. It goes back to the administrator who entered it, with a warning that the action he did is wrong and he must remove it so the sync can continue. The whole sync stays stopped (nothing half-applied) until then.
  Technical proposals for the edge cases, not decided by Mo: (a) the stopped session is kept as "returned" with the name of the offending change; (b) it is kept until the administrator removes the change, and the main device shows it as a pending warning; (c) if that administrator cannot be reached, the main administrator may remove the offending change or discard the session; (d) a returned session is never applied in part; (e) a returned session older than a set number of days (proposal: 30) is shown as expired and needs a decision.
- Base version per change: two edits of one field in a row from the same device must not look like a conflict. The log has the old value and the counter; the apply part must compare the old value with the main's current value.
- Wall-clock time can drift between machines. The log keeps both the counter and the time; order decisions use the counter and `main_seq`, the time is shown to people only.
- Branches have no uid, so branch_id changes cannot be logged yet.
- Delete and create markers are logged; `sync_device_export` drops field `*` today, so deletes do not reach devices until part 1b handles markers.
- Pairing code lifetime: proposal 10 minutes, single use. To ask Mo with the other sync points.
- Offline edits that were made before a restore of the main, and edits to a not-yet-completed employee, need a rule in part 1b.

## 9. Technical proposals in part 1b-ii (not decided by Mo, not wired)

- Seeded uids (`app/sync_uid_seed.py`): only reference rows made by migrations (leave types, key = code) get a uid derived from a fixed namespace and the natural key. Departments (user-entered, so two installs could collide silently) and branches (no uid yet) have derivation helpers marked as proposals; they are refused unless the caller passes `proposal=True`. Applying any seeded uid to existing rows needs a migration that does not exist yet.
- A delete of a record that is already deleted (on main, or earlier in the same session) is a no-op listed in `SessionPlan.already_deleted`, not a conflict. Technical proposal; no business rule behind it.
- Rows in a session are sorted by counter before checking; an identical repeat is kept once, the same counter with other content is an integrity failure.
- Refusal and the chain: a refused session's rows never enter main's change log, so they must not anchor the device's next chain. The device discards a refused row (Mo's Q2: refused device edits are discarded) and builds its next session on the last row main accepted; a chain built on a refused row is refused again (`session_not_acceptable`).
- `app/sync_apply_ops.py` fixes the shape of the ops list and of the returned-session record, and `is_expired` takes the number of days as a required argument; the 30-day figure above stays a proposal.
- The next part (the executor) must record consumed conflict and already-deleted rows in the main's change log, so the device's counter chain continues without a gap.

## 10. Technical proposals in `app/sync_rules.py` (pure, not wired, not decided by Mo)

- Restore guard (rule 9): the device sends the last counter it believes main holds (its last synced counter, not its latest local one, which pending rows push ahead legitimately). Refused when the device epoch is newer than main's, when the device's last counter is ahead of main's record, or when the device epoch is older than main's (its pre-restore edits wait for an administrator decision; that last refusal is a proposal for the open item above).
- Administrator decision on a conflict: accept turns a same-field conflict into the device's set and a delete-against-edit into the delete; reject changes nothing. Accepting an edit or create on a deleted record is refused until a rule for undelete exists. "Confirm both" for finance salary is not built.
- Duplicate employee code (rule 7): codes compare by number. A free code is kept and, if its number is above the counter, the counter advances to it; a taken one becomes the next number after the highest of the counter and all codes in use. The function returns the counter value the caller must reach, in the same transaction.
- Executor note: an accepted same-field conflict carries the device's old value while main holds another; the executor applies it as decided and does not flag it as a new conflict.

## Stage 2 writer defaults (change-log hook)

These are writer defaults, set so work can continue. They are not Mo's decisions and change if he says otherwise.

- Setting: `SYNC_ENABLED` (stage 1, default false) and `SYNC_DEVICE_ID` (default `main`). When off, `app/sync_journal_hook.py` registers nothing, so no code runs on save.
- Item 8, edit rights: the hook adds no rights check. It sits behind the screens and journals what they saved, so a role can change only what its screen allows.
- Item 9a: the main administrator may discard a returned session. Not implemented in the hook.
- Item 9b: a returned session is kept 30 days. Not implemented in the hook.
- Item 10: branch changes are made on main only. `branch_id` is never journaled (branches have no uid).
- Journal failure while enabled blocks the save, so the log never has a silent gap.
- Limit: bulk Core `update()`/`delete()` and raw SQL bypass the hook. None is used today on the four synced tables.
- Limit: separate-process scripts (backup and restore, importers) that edit these tables through the ORM do not run this hook, so their edits are not journaled.
- Device id: `SYNC_DEVICE_ID` is 1 to 64 letters, digits, dot, dash or underscore. With sync on, the main device must use `main` and a secondary device must not.

## Stage 3 writer defaults (pairing endpoints and device credential)

Writer defaults, not Mo decisions. JSON only, no screen. Routes exist only when `SYNC_ENABLED=true`.

**OPEN TRANSPORT DECISION (TLS): the device token is a bearer token sent over plain HTTP and it never expires. Anyone on the network who sees one request can act as that device until an administrator revokes it. Test on localhost only. Decide TLS before any real LAN use.**

- Migration 0088 adds `credential_hash` and `credential_issued_at` to `sync_device_states`.
- `POST /sync/pairing/issue` (administrator, CSRF): shows a one-time code for a slot and a role. Lifetime 10 minutes, 5 wrong tries lock the code.
- `POST /sync/pairing/redeem` (new device): slot, device id and code give a random token, shown once. Only its sha256 is stored. Every failure returns the same 403.
- `GET /sync/device/ping` (device token): proves the credential. No data. Stage 4 routes will use the same check.
- `POST /sync/devices/{id}/revoke` (administrator, CSRF): sets the device revoked and clears its credential.
- No token expiry: revoking is the kill switch. A device paired before 0088 has no credential and is refused until paired again (see Re-pairing below).
- Every wrong, used, locked, expired, malformed or missing-slot redeem runs the same scrypt cost and returns the same 403, a malformed body included.
- Issue, a successful redeem and the first revoke each write one audit row (no code, no token). Revoking twice is allowed and keeps the first `revoked_by` and `revoked_at`.
- The id `main` is reserved for the main device's own journal and cannot be paired.
- Known limit: anyone who can reach the port can lock a slot's code with wrong guesses. The administrator then issues a new code. No per-address throttle yet.

## Stage 4a writer defaults (pull endpoint)

Writer defaults, not Mo decisions. JSON only, no screen. Main device only, and only with `SYNC_ENABLED=true`; the pairing routes (stage 3) follow the same rule from this stage on.

- `GET /sync/pull?since=N&limit=L` (device token): the accepted change-log rows after `N`, new values only, filtered to what the device's role may read. Batch 500 by default, 1000 at most.
- The main device's own journal rows (stage 2 hook) are numbered with a `main_seq` at the first pull after they were written.
- A device does not receive rows it sent itself.
- `last_main_seq` is the last row of the batch before filtering, so a role that may see none of a batch still moves forward. `has_more` says to call again.
- A `since` ahead of the main log is refused (409): the device is ahead of this main, for example after a restore from an older backup. Nothing is sent.
- Restore epoch (v2): the pull takes `device_epoch`, the epoch the device last saw. The pairing answer and every pull answer carry `main_epoch`. A different epoch gets 409 `epoch_mismatch`, so after a restore every older device is refused until an administrator decides what happens to it (rule 9, still open). Writer default.
- Numbering (v2): the numbering lock is taken before the unnumbered rows are read, so two first pulls at once cannot collide. A test with two real sessions covers it.
- `last_main_seq_acked` (v2, was `last_main_seq_sent`, same database column): the highest `main_seq` the device has asked for as `since`, which means it applied everything up to it. It is an acknowledgement, not what was sent.
- **National id and fingerprint number sync to ALL devices (Q3, Mo, 29 Nov 2026).** Until v2 they were kept out only by a "_id" suffix rule, then named in `sync_uid.NOT_SYNCED` as a writer default. Mo decided they sync to every role, the assistant included: journaled, sent on pull, accepted on push. His choice went against the written recommendation to keep them main-only. References travel only as `<x>_uid`, and only for real reference columns.
- Limits: create and delete markers and the derived branch name are not sent yet. The push (device to main) side is stage 4b.

## Stage 4b writer defaults (push endpoint)

Writer defaults, not Mo decisions. JSON only, no screen. Main device only, `SYNC_ENABLED=true` only.

- `POST /sync/push` (device token): one request is one session, applied in one transaction or not at all. Up to 1000 rows. All pushes are serialised by one database lock.
- Answers: 200 applied (with the number of conflicts); 200 returned (the device may not make a change in the session: nothing applied, a names-only warning is kept for the administrator, later pushes from that device are blocked until it is cleared); 409 refused or blocked (revoked device, restore guard, protocol version, a returned session pending); 422 the session is not acceptable as sent (broken chain, change not supported yet, invalid value). No answer ever contains a field value.
- Edit policy (item 8 writer default, "same rights as the screens"): the system administrator device may change every synced field except salary; the assistant manager device may create and edit leave records only; the finance device writes the same synced fields as the administrator device (parity, Mo 3 Dec 2026 22:58:13, relayed by Sanad: whoever can open a screen can save on it, and the editor, preview and confirm screens all sit on require_staff_write with the save reaching leave_write_guard), plus its salary notice; salary, the insurance fields and position/department/daily hours stay main-device-only for every role. Q5a (Mo, 30 Nov 2026): the assistant device also sees and edits phone and address of an existing employee, next to name, nationality, national id and fingerprint number. Salary, passport, birth date, position, department, daily hours, hire date and status stay out for the assistant. Finance salary edits: see the Q5 section when built.
- Insurance years (writer default, changed 30 Nov 2026, not an owner decision): a push of `prior_insurance_years`, `insurance_years_entered_on` or `birth_date` is refused for every device role, system_admin included (`insurance_fields_main_only`, whole session refused, nothing applied). They are typed only on the main laptop at `/leave/insurance-years` and kept as an append-only history (`employee_insurance_entries`, main-only, never synced). Pulls to a device still carry the three columns as before, and the main's own write of them is not a push. The commit guard applies only to an employee that has an HR entry, so a secondary device that holds only a baseline copy keeps accepting normal mirror pulls (a baseline alone is a copy, and the workbook source reads the mirror for that employee exactly as before). Residual (real, not closed in this patch): on the main laptop, a direct-SQL write to the employees mirror of an employee that has no HR entry yet is not guarded. The first HR entry then takes its lazy baseline from that mirror and bakes the written values in as the opening copy. Posted receipts that were built from the earlier values then no longer match the source and fail closed: the earning is blocked loudly (a mismatch error), it is never silently recomputed. A startup verifier that compares the mirror with the history is not part of this patch.
- Not yet (refused by name, nothing applied): delete markers; employee create (stage 4c: next sequential code from main, pending record, alert to the administrator, following Mo's decisions Q1 and Q5); salary (needs effective date and reason in the log); any leave status other than `draft`.
- A device can only write a leave record that is still `draft` on main. A confirmed or cancelled leave cannot be reached, so ledger and payroll are untouched by this stage.
- A new record arrives as a create marker plus one row per field; it is inserted when every required column is known. A session that leaves one incomplete is refused whole.
- Rows applied from a device are not journaled again by the stage 2 hook. The device rows are imported into the main log with their own counters and numbered, so other devices receive them on their next pull.
- Restore epoch (writer default, option A of the restore-epoch note without changing `restore_guard`): the epoch number is the part of the restore epoch before the dash. A device on a different number is refused by the guard; the same number with a different text is refused as `epoch_mismatch`. What happens to a refused device's pre-restore edits is still Mo's rule.
- The device sends the last counter it believes main holds. A device claiming more than main holds is refused.
- Validation (v3, writer default): after a session is applied and before it is committed, main checks every record it touched with the screens' rules: department and leave type text not empty and already trimmed; employee name and position not empty and trimmed, status one of active/archived/incomplete, nationality egyptian or foreign (foreign needs a passport number), daily hours above 0 and up to 24, salary not negative, probation end not before its start, hire date between 1950 and 2100, department active; leave draft: charged days above 0 and not more than the calendar days, calendar days equal to the dates, reason not empty, employee active, leave type active, no overlap with another non-cancelled leave of the same employee. A failure refuses the whole session (422, a name, nothing applied). Duplicate department names and codes are stopped by the database (409).
- Authorship (v3): main writes `created_by` (as `sync:<device id>`) and `created_at` of a leave record itself. If the device sent other values, main numbers its own change rows for those fields after the device's rows, so every device (the sender included) ends with main's values. A later `created_by` row on an existing leave is not applied and shows as a conflict. `confirmed_*`, `cancelled_*` and `cancellation_reason` are refused from every device (422 `leave_authorship_not_allowed`). The employee `status` cannot be set from a device (422 `employee_status_not_editable_from_device`): archiving needs the screen, which closes the service period.
- History (v3): an employee field changed from a device writes the same `employee_changes` row as the screen (effective date = the day main applied it, reason names the device; writer default) plus an `employee_updated` audit row. A leave draft created from a device writes the `leave_record_created` audit row (actor `sync:<device id>`).
- Size (v3): a request over 5 MB is refused with 413 before it is parsed (declared length, and the bytes as they arrive).
- Resend flow after a returned session (what exists today, v3): the answer is 200 `returned` with a reason and a session digest; nothing is applied and a names-only record is kept. Every later push from that device gets 409 `returned_pending`. **No way to clear or discard a returned session exists yet (no function, no screen), so a returned device stays blocked until one is built.** Proposal for that step: the administrator clears the record (status `cleared` or `discarded`, who and when stamped, as the table already allows), the device removes the offending change from its own journal (a new chain from its last accepted counter) and sends again. Open for Mo: who may clear, and whether a device keeps its pre-return edits.
- Decided (Q4, Mo, 29 Nov 2026): position, department and daily-hours employee edits are blocked on devices like salary; they stay main-device-only. Hire date and probation dates keep screen rights on an administrator device; salary stays refused.
- Limits: the "main changed this record since your last pull" check (`main_touched`) only matters for deletes, which are refused for now, so it is built and not yet exercised. Conflicts are recorded for the administrator; the screen to decide them does not exist yet. A returned session raises no alert yet (no alert channel).

## Stage 4c: employee create from an assistant device (writer default, migration 0089)

Source of the rules: Mo's decisions Q1 and Q5 as relayed by the parent agent (27 Nov); the originals are now verified: Mo answered all six questions on 27 Nov between 4:47 and 4:49 AM, each reply linked to its question. The choices below marked "writer default" are not Mo's.

- Only an assistant device may create an employee. Admin and finance devices still get `employee_create_not_supported_yet`.
- Fields the assistant sends: code, full_name, department_uid, nationality, hire_date, status. Status may only be `incomplete`, only on its own new record. Other value: 422 `employee_status_not_editable_from_device`. Any other field is hidden (`returned`), and salary stays refused.
- Required: code, full_name, department_uid, hire_date, else `incomplete_record`.
- Code (writer default): must be MY-NNNN, else `employee_code_invalid`. More than 1000 ahead of the counter (CODE_JUMP_LIMIT): `employee_code_too_far_ahead`. A taken code gets the next number from main. A non-canonical code (MY-00007) is written as MY-0007. Either case is answered with a main-origin correction row numbered after the device rows. The counter moves past the kept code.
- Placeholders until completion: position "-", salary 0, daily_hours 8, status `incomplete`. A finance device receives these placeholders, not real values. No service period exists yet.
- An alert row is written in `sync_incomplete_employees`, and an audit row `employee_created_from_device`.
- An assistant may edit an existing employee only in full_name, nationality, national_id, fingerprint_id, phone and address (Q5a, 30 Nov 2026). Any other field: 422 `employee_edit_not_allowed`. It may keep editing the record it created in the same session. A new employee from an assistant device may also carry those fields.
- Dashboard "former employees" counts exclude `incomplete` (small change outside sync, tested).
- Completion: `app/sync_incomplete.py::complete_incomplete_employee` (position, salary > 0, hours 1..24, administrator name) sets status active, closes the alert, creates the service period (start = hire_date, as the employee screen does), and writes an audit row. `open_incomplete_count` and `open_incomplete_employees` list what is waiting.
- Not built: no route, screen or banner. A mockup to Mo comes first. Until then nobody can complete an employee except through that function.
- The employee edit screen never sets status, and rehire needs an archived employee, so nothing turns incomplete into active by hand.
- Visibility (v3, writer default): an incomplete employee is left out of the attendance alias list, attendance import issue pages, the leave, staff action and request pickers and summaries, the reports page filter list, and the assistant (name and code lookup, employee counts). It stays visible in the employee list (status filter) so the administrator can find it. Payroll: `create_payroll_run` selects EmployeeServicePeriod rows and an incomplete employee has none until completion, so payroll cannot include it. Other code that lists every employee (for example attendance_workflow and leave previews) was not changed; those also work from service periods and were not individually proven.
- Source of rules 7 and 8: this note records them as Mo's answers of 27 Nov; the originals were not seen when 4c was written; they are now verified in Mo's own messages (27 Nov, 4:47 to 4:49 AM, replies linked to the questions). The notebook and Mo's own messages win.

## Stage 4d: a device refused after a restore loses its queued edits (Q2, decided 29 Nov 2026, 12:28:20 AM)

Mo's decision (29 Nov 2026, 12:28:20 AM, Q2): when the restore guard refuses a device (rule 9),
the edits it carried are discarded. Nothing applies automatically. The administrator sees a list
of what the device had and can re-enter it by hand if wanted.

Not built: today a refused session is only answered 409 and nothing is recorded or shown to the
administrator.

Design (writer default until reviewed):

- At refusal time the route writes a names-only record: device id, refusal reason, and per row the
  entity, uid, field, counter and local time. NEVER a value, old or new (the E5 names-only rule).
- The refusal happens in two places and the record must cover both: `epoch_mismatch` in
  sync_push_routes (same epoch number, different text) and the device-ahead refusal in
  apply_session via restore_guard (the device is ahead of the restored main).
- The record does NOT reuse SyncReturnedSession as first sketched; that table's contract fights
  it. Its status check allows only returned/cleared/discarded, session_digest is UNIQUE (a device
  retrying the same refused session would collide on the second try), row_count must be >= 1, and
  a 'returned' row makes the executor answer every later push of that device with
  returned_pending - a refused device would be blocked forever, exactly what the administrator's
  rule 9 decision is meant to lift. The refused record therefore gets its own tables and its own
  status that never blocks pushes; align with the kernels agent's design, which adds two new
  tables via migration 0090 (one row per refused session, one per carried change row).
- warning_json being names-only covers RETURNED warnings; it says nothing about a refused record,
  so the names-only rule for the refused record is stated directly in the first bullet, not
  inherited from that table.
- A refused session that parses but carries zero rows is still recorded: device id and reason with
  no per-row entries. The administrator sees that the device was refused, not only what it carried.
- The device is told the session was refused (today's 409 answer); re-entry happens on main or on
  the device as new edits, never by replaying the refused session.

## Design choice: unique collisions on push become conflicts, follow-ups are consumed (reviewer 2, 29 Nov 2026, relayed via main - NOT a Mo decision)

- A device value that collides with a UNIQUE field of ANOTHER record (national_id, fingerprint_id, code) no longer rolls the session back. Each op writes inside a SAVEPOINT; a collision (SQLSTATE 23505 only) becomes a recorded `unique_collision` conflict, imported unstamped like a moved row, and the rest of the session applies. Any other database error still refuses the whole session.
- Forgiving variant for creates: when a create's insert becomes a `unique_collision` conflict, LATER rows for the same new record in the same session are consumed as `unique_collision` conflicts too (the record does not exist for this session), so the chain continues. The operator re-enters the record as a NEW row (new uid) in a later session. Reviewer 2 weighed the strict variant (refuse the follow-ups) as a re-send wedge and chose this one.
- When the colliding op is a create's INSERT, the record's EARLIER rows of the same session (create marker and the sets accumulated into the pending record) are consumed unstamped as `unique_collision` conflicts too: they wrote nothing, and a stamped set-row for a record main never inserted would stop another device's pull page (reviewer 2 on delta v2).

## Re-pairing a device (writer default, not an owner decision except where marked)

- The administrator picks the role again when issuing the code (Mo, Q1, as relayed).
- Only a revoked device can be re-paired. The old credential is dead first. The device keeps its id, its counter and its pull
  position: main still holds its change-log rows 1..N, so resetting the counter would make the device unable to push.
- Rule (a): re-pairing is for the same hardware and the same database. New hardware pairs under a NEW device id and the old id is
  revoked. A replacement PC with an empty log that reuses the old id is refused for good (it would restart at counter 1). Whether
  a same-id replacement is ever needed is a question for Mo (Q5, open).
- Keeping the pull position can hide a conflict only if a replacement edits before its first pull. A device cannot edit a row it
  does not hold, so this has no effect in practice.
- Who revoked and when is kept only in the AuditLog row of the revoke; the device row clears revoked_by and revoked_at.

### Approval of a re-pairing (Mo Q18, Q19, as relayed; the mechanics are writer defaults)

- First pairing is unchanged: code only, no button. Only a re-pairing of a revoked device needs the administrator to press approve.
- The device sends a hash of its own token with the code. On a correct code main parks a pending request (inside the slot's
  `record_json`, no migration) and answers 202 with no token. Nothing about the device changes while it waits.
- Fingerprint: 8 digits shown as XXXX XXXX, SHA-256 of `sync-pairing-fp` + slot + device id + normalised code + the hash of the token the new device made (reviewer 1: a code holder cannot show the admin the same digits with another credential), read as an unsigned
  big-endian number mod 10^8. The new device prints it (`pair`, exit code 3, state in `<state file>.pending`) and the main admin
  page `/sync/pairing/pending` shows it. The administrator compares them and presses approve or reject (admin session and CSRF).
  Plain concatenation is as specified and is ambiguous in theory; the slot and device id formats make a collision impractical.
- Approve activates the device with the role the administrator chose at issue and keeps `last_counter_received` and
  `last_main_seq_acked`. Reject burns the code (the generic 403 after) and activates nothing. No action: the request dies at the
  normal 10 minute expiry. A wrong code is unchanged (5 failures lock) and does not wipe a parked request. A new code replaces one.
- The device polls with `pair --finish` (POST `/sync/pairing/status`, its own token): 202 waiting, 200 approved, one generic 403
  for everything else (rejected, expired, unknown). On approval the device keeps its own counters.
- Audit rows: `sync_device_repair_requested` (device), `sync_device_repair_approved` and `sync_device_repair_rejected` (the
  administrator), `sync_device_repaired` (device, "old>new" role). Arabic labels first, EN and ZH in app/i18n.py.

## Rebaseline after a restore (writer default, not a Mo decision)
Command: `python -m app.sync_device_cli rebaseline`. Instinct route: `POST /sync/rebaseline` (device token, JSON only, SYNC_ENABLED).

1. How the device learns the epoch, counter and prev_hash. Instinct answers `{protocol_version, main_epoch, known_counter, tail_hash}`:
   main's restore epoch text, the highest counter main holds for THIS device, and the row hash of main's row at that counter (null
   when 0). Names and numbers only. One audit row (`sync_device_rebaseline_asked`). The 409 refusals carry no epoch, so this call is
   the only discovery path. prev_hash is not sent: the device already holds its own rows, and `tail_hash` proves both logs agree.
2. When a device may continue. The device log is append-only (migration 0084 triggers) and main needs contiguous counters with a
   matching prev_hash. So the device continues only if it holds nothing main lacks: local top counter == known and the local row hash
   at `known` == `tail_hash` (or known == 0 and no local rows). Then it sets main_epoch and last_synced_counter to main's values,
   last_main_seq to 0 (a pull replay is idempotent), clears the last push note, and deletes nothing.
3. Otherwise `needs_new_identity`, no change at all. Reasons: `main_holds_more_than_device`, `history_differs`,
   `device_has_edits_main_lacks`. For the last, up to 200 rows are listed by entity, uid, field and counter, never values, so the
   administrator can re-enter them by hand (writer default: discarded, re-entered by hand). `discarded_count` is exact.
4. Not restored (same epoch and our counter not ahead of main's): `not_needed`, no change.
5. Old log rows on main are kept (append-only). Instinct drops nothing. The old device id should be revoked.
6. What can remain after adopt. The device log holds only the device's OWN rows: rows pulled from main are applied with the journal
   hook suppressed and are never in it, so the comparison is exact for own rows and says nothing about pulled data. After adopt the
   device may still hold pulled values that main lost in the restore (main rows from after the backup). They are not removed.
   Pull restarts at 0, and applies main's rows set-only and idempotently, so values main still has are corrected and values main
   lost stay as stale local data until the device is provisioned again from a backup copy. Not detected, not built.
7. Recovery for a device that cannot continue: a NEW device id (rule a). The admin issues a new code and the device starts from a
   copy of main's backup. NOT BUILT: rolling the device's own data back. Its screens may still show the discarded edits until
   it is provisioned again.

### Wedge scenarios (tests in tests/test_sync_device_rebaseline.py)
- Re-pair alone does NOT undo a wrong state: re-pair keeps counters and epoch on purpose.
- Wrong or stale epoch, counter ahead of main, counter behind main: `rebaseline` fixes all three (main's numbers are authoritative;
  it can lower the counter only to what main holds). Running it twice gives the same state.
- Pending rows main lacks: the device cannot be unwedged under its id. New device id, tested end to end on the same main.
- A lying or broken main answer (bad shape, bad hash, wrong version, 401, network): refused, state unchanged.

## Group B decisions (owner answers, relayed by the lead on 30 Nov 2026; sources are the lead's relays, not this file)
- B1, replacing a device: a device whose changes never synced is treated as lost. The assistant re-enters them by hand on the new
  device (new device id, rule a). The old device is refused permanently and never reactivated.
- B2, sync trigger: a "sync now" button PLUS an automatic sync every 30 minutes from 08:00 to 18:00 Cairo time, only while main is
  reachable. Outside those hours the button is the only trigger. Not built yet: the button screen (mockup 1) and the timer.
  Writer defaults to settle when it is built, not owner decisions: the hours are Africa/Cairo local time on the secondary device; a
  timer run uses exactly the same `sync` command as the button (push, then pull only if the push applied); a failed or unreachable
  run changes nothing and waits for the next slot; a run never overlaps another (one at a time).
- B3, refused-device list (mockup 2, approved as drawn): admin-only screen showing the device name and, per discarded edit, its record
  and field only. No old or new values are shown. Status "not entered" with a "entered by hand" button, and a button to pair a new
  device in its place. Built in step 3 except the pairing button (see "Step 3" below); the record table is migration 0098. The rebaseline answer
  (`discarded` list) already carries the same names-only fields.
- B4, LAN access and transport security (mockup 3). The owner's answer was "I want high security" (not a numbered choice); it is
  mapped here to option 1, TLS with a pinned key and a fingerprint typed once at pairing, which was the recommended option. The LAN
  switch stays OFF until the admin turns it on, and only the sync routes are reachable from the network. Source: the lead's relay.
  Built in the B4 patch (see "B4 transport security: what exists" below). Writer defaults, not owner decisions: a self-signed
  certificate made on main at first start; the device refuses any server whose key does not match the stored fingerprint, with no
  fallback to plain HTTP; a changed key needs a new pairing.
- B5, Windows firewall (mockup 4): option A first, the Windows prompt once, private network only. The written `netsh` command is kept as
  the fallback if the prompt does not appear. This step is on the hotel laptop, so it comes last and needs the owner's OK at that time.
  Source: lead's relay. Not built, not run.

## B4 transport security: what exists (writer defaults unless marked)
- LAN host (v2): loopback, RFC 1918 (10/8, 172.16/12, 192.168/16) or IPv6 unique-local (fc00::/7) only. Link-local (169.254.x.x, fe80::),
  public, multicast and unspecified addresses are refused at start (review condition).
- Private key (v2): the default key directory `sync_tls/`, any `*.pem` and `*.key` are in .gitignore, with a test. The key file is mode 0600
  on POSIX only. On Windows the key keeps the folder's permissions: restrict the `sync_tls` folder to the one Windows account that runs the
  program. This goes in the hotel-laptop install steps (on site, last, needs Mo's OK).
- Devices paired over plain http before this patch must be paired again with the key fingerprint (the state file keeps no pin). Until then
  the device client refuses a non-local http address.
- Second listener, separate process: `python -m app.sync_lan_server serve` (and `fingerprint`). The program keeps listening on
  127.0.0.1 only. Needs SYNC_ENABLED=true on the main device, SYNC_LAN_ENABLED=true, SYNC_LAN_HOST (a literal private IP: not 0.0.0.0, not
  a public address, not a name), SYNC_LAN_PORT (1024 to 65535, default 8443, not the program's port) and SYNC_TLS_DIR. Off by default.
  Settings validation refuses a bad combination at startup.
- Gate (app/sync_lan_gate.py): this listener answers only the six device routes (exact method and path). Anything else is a 404
  JSON answer that never reaches the app. A test pins this list to the device client's calls and to the route-guard test.
- TLS: always, never plain HTTP on this listener. One EC P-256 self-signed certificate, valid 10 years, made once; the key file is
  mode 0600 on POSIX. One file missing is an error, never a silent new key. Floor TLS 1.2.
- Pin: SHA-256 of the whole certificate. `fingerprint` prints it as the first 128 bits in 8 groups of 4 (the mockup showed a shorter
  one; the mockup needs that update). The device accepts 128 or 256 bits, separators ignored, typed once with `pair --key-fingerprint`.
  The state file keeps it. The device checks it right after the handshake and BEFORE any request byte, token included, is sent. A
  mismatch changes nothing, reads as "main not reachable" and prints one fixed line on stderr.
- No plain fallback: the real device transport builds an https connection only with a pin, and plain http only to this computer
  (localhost, 127.x, ::1). No redirects are followed. Re-pairing the same https address keeps the pin; a new address needs it typed.
- Not built: no admin screen for the LAN switch (mockup 3 not approved as a screen; it is an .env setting plus the two commands),
  not started from the launcher, no Windows service, no firewall step (B5, hotel laptop, last). Not decided: rotating the key
  (today: delete both files and pair every device again), certificate expiry after 10 years, token expiry.
- What this closes from the threat list: item 2 (spoofed main) and the plain-HTTP gap in items 1 and 3, for a device that pinned the key.
  Not closed: token expiry, signed pulled rows (they rely on TLS), and a stolen device that holds both token and pin.

## Step 2: sync-now button and automatic sync (B2, mockup B-m1b; source: lead's relay of Mo's B2 answer)
Page `/sync/now` on a secondary device only (enabled sync, role secondary; the routes do not exist on the main device). `POST /sync/now`
needs the session and the CSRF token. Roles: system admin and assistant manager; finance is refused (writer default: the existing
`require_attendance_write` bundle is reused for its role set, so the pinned dependencies file and the role matrix stay as they are).
The page shows only: last successful sync, count of unsent changes, whether main answered last time, the automatic-sync rule, the next
automatic time, and the sync-now button. A red message shows when main could not be reached. No value of any change is shown.
One function does the work for the command line, the button and the timer (`sync_device_cli.sync_cycle`): push, then pull only if the push applied.
Automatic sync (writer defaults, Mo not asked): slots at :00 and :30 from 08:00 to 18:00 inclusive on the Cairo clock, every day of the
week, started from the app lifespan on a secondary device. The timer looks at the clock every minute and runs a slot once (a marker of the
last slot attempted, whatever the outcome); a slot missed while the computer slept still runs once if it is under 30 minutes old, never a burst
of old ones, nothing after hours; a start inside a slot does not run it; 'only while main is reachable' means the run is attempted and an unreachable
main changes nothing until the next slot (no separate probe); runs never overlap (one lock, a press during a run answers busy); the
last-result record is in memory, so after a restart the page says no sync has run yet; every press writes one audit row (name of the
account, no values). The sync-only LAN listener does not list these routes. Not covered: two processes (command line and app) syncing at the
same moment; the state file is written by whichever finishes last.

## Step 3: refused-push record and the refused-device list (B3 as relayed by the lead)
Record: migration 0098 adds `sync_refused_pushes` (one header per refusal: device, role, time, reason, both epochs, row count, status open or
reviewed) and `sync_refused_push_rows` (counter, entity, record uid, field name, operation). No value column exists. A push refused after a
restore (epoch older, newer, mismatched, or counter ahead) writes one record in its own transaction after the refusal is decided; a fault
while writing never changes the answer; a retry of the same push adds nothing (unique device, reason, device epoch, highest counter).
Screen: `GET /sync/refused` on the main device only, system admin only, names only; `POST /sync/refused/{id}/reviewed` (session + CSRF)
marks one refusal as entered by hand and writes one audit row. Writer defaults: the record column shows the kind of record and, for an
employee, department or leave type, its CURRENT name from main's own table by uid (the mockup shows an employee name); nothing the
device sent is shown; at most 200 lines per refusal, the rest counted; the mockup's per-line tag follows the one button. NOT built: the
'pair a new device in its place' button, because no screen issues a pairing code yet (the issue step is a JSON route). It needs its own
mockup. The migration number is the writer's to re-chain at assembly.


## Salary edits and notices (Q5, Mo, 30 Nov 2026, option 1; migration 0103)
- The HR manager (main screens) and the finance manager (main screens or a finance device) may edit a salary. It applies at once with an effective date and a reason, same history (`employee_changes`) and audit (`audit_logs`) as the existing edit screen. There is no approval step.
- The OTHER manager gets a notice: table `salary_change_notices` (employee, old and new salary, effective date, reason, actor role, actor label, status, time, plus read marks). The page `/salary-notices` lists them, with a red counter in the menu for the notices the other role made and this role has not read. The assistant never sees any of it (403 on the page, no rows in its pull).
- Sync: the notice is a synced entity (`salary_change_notices`), readable by the admin and finance device roles only. A finance device sends its edit as ONE new notice record (employee, new salary, effective date, reason; status pending). A bare `basic_salary` set from any device is still refused. Instinct validates with the screen's rules (`app/salary_notices.salary_change_problem`: reason, amount with two decimals, date not in the future, not before hire, not in a closed payroll month, employee complete, a real change), then applies the salary, history and audit rows, and stamps old salary, actor role, the device name and status `applied`. The device's own values for those are replaced and main answers with its own change rows, so the device gets the new salary and the completed notice at its next pull. A refusal names the rule (`salary_notice_*`) and applies nothing.
- A finance device does not change its local salary when the form is saved; the notice shows "waiting for sync" until main answers.
- Read marks (`hr_seen_*`, `finance_seen_*`) are local to each database and never sync. A finance device user's read mark does not reach main (writer default).
- Offline finance edit: the notice reaches the HR manager only at the device's next sync (Mo, 30 Nov 2026: fine).
- Nobody edits a notice after it exists (refused `salary_notice_not_editable`). Only a finance device may create one; admin and assistant devices cannot.

## Changing the permission definition (9 Dec 2026)

What a role may receive is defined in two places: `app/sync_visibility.visible_columns` (the columns) and
`app/sync_device_export.marker_entities` (the entities whose create/delete markers travel). Changing either changes
what every device should hold, and a device that pulled under the old definition has already skipped the rows that were
filtered out then - nothing brings them back on its own.

So the two sides compare `scope_version(role)` (a hash over both definitions) on every pull answer. A device that sees
a different value records the change, keeps syncing, and shows the manager a banner with the refresh button until a
full refresh has run. The banner never blocks syncing: a device on the hotel's own network that nobody refreshed is
better off one column short than standing still.

Rule for anyone changing either definition: the change ships with a test that covers the banner - the device records
the change once, the pull still applies, and the sync screen shows the sentence (`tests/test_sync_delete_travels.py`
and `tests/test_sync_status_sentences_not_codes.py` show the shape). A change without that test is incomplete, the same
way a new screen sentence without its English and Chinese entries is.
