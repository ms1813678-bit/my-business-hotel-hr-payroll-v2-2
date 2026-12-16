# Sync status (item 6, ز): what works, what does not, what waits for Mo

Read next to docs/SYNC_DESIGN.md. Written against base 89058d5 plus the device-lane patches. Nothing here was run on the hotel laptop or on three real PCs. "Tested" means automated tests on synthetic data, plus the sandbox smoke described at the end.

## Switches
- `SYNC_ENABLED=false` (default): no sync route is registered and the journal hook is not installed. The program behaves as before.
- `SYNC_DEVICE_ROLE=main|secondary`, `SYNC_DEVICE_ID`: a main must use the id `main`; a secondary must not (config check).
- The device commands run only on an enabled secondary: `python -m app.sync_device_cli pair | push | pull | sync | status`. The state file is `SYNC_DEVICE_STATE` (default `./sync_device_state.json`).

## Built and tested (no screen unless noted)
- Instinct: change-log journal hook, pairing issue and redeem and revoke, device credential, pull, push, executor with the rules, conflict table, incomplete-employee service, restore guard, `/sync/status` admin page.
- Re-pairing a revoked device needs the administrator: the new device prints an 8-digit fingerprint, the admin compares it on `/sync/pairing/pending` (page built from the mockup Mo approved) and presses approve or reject. The fingerprint also binds the credential the device made.
- Device: pair (first pairing code only, re-pairing with approval and `pair --finish`), push, pull applied in one local transaction per page, state file with 0600 mode, `status`. After a push that needs a person, `status` shows `last_push_kind` and `last_push_reason`.
- Ids that sync (Q3: national_id and fingerprint_id to all roles) and the main-only fields (Q4: position, department, daily hours) are enforced by main.

## Not built
- Device handling after a restore: `rebaseline` is built (docs/SYNC_DESIGN.md, "Rebaseline after a restore"). Not built: rolling the device's own data back after discarded edits (needs a copy of main's backup, new device id). Instinct-side record of refused pushes is a separate patch and its list screen needs a mockup. A row-level refusal
  now shows on the device itself (`/sync/now` names the rule that refused the last session, 16 Dec 2026); the
  refused-push list on main is still not built, and recording a row-level refusal there is a known item for the next
  release.
- Screens that still need Mo's mockup: conflict list, incomplete-employee alert and completion, returned-session clear, refused-push list, restore-refusal notice, received_at display, a sync-now button.
- LAN access setting and pinned-key TLS provisioning. The LAN listener itself serves the sync routes over TLS only (`python -m app.sync_lan_server`, `SYNC_TLS_DIR`), so a device never speaks plain http to it; what is missing is the setting screen and the pinned-key provisioning, so use it on a trusted network with fake data only.
- A timer. Sync is a command.
- The 3-device trial on real PCs (needs Mo on site; procedure drafted in three-device-trial-procedure.md, outside the repo).

## Known limits
- Creates now travel through pull (Mo, 30 Nov 2026, Q-A option 1). The device builds a record it lacks from the field rows main sends and inserts it once its required columns are present (employees: code, full name, department, hire date; columns the role may not read get placeholders: position "-", salary 0, hours 8). A record split over a page end is fetched again with the next page. A record that never gets its required columns refuses the page (`new_record_incomplete`); a page too small to hold one record refuses with `record_split_across_pages`. Deletes still do not travel.
- Pull pages commit independently; a later page failing keeps the earlier ones. A device should push before it pulls.
- After a returned push the device keeps its rejected edit and main blocks the next push (`returned_pending`) until the administrator clears the returned session on main. There is no screen for that yet.
- A same-id replacement of a device is refused for good (rule a: new hardware pairs under a new id). Whether a same-id replacement is ever needed is open (Q5).
- On Windows the privacy of the state file is the folder's ACL, not a mode bit.
- Two simultaneous approve and reject requests for one slot were not tested. The approval page was tested as HTML and translation purity, not in a browser.

## Open for Mo
1. Q5: same-id replacement of a device.
2. Transport security on the LAN (writer default: pinned key).
3. Sync trigger: button only, or also a timer (writer default: button first).
4. Which Windows firewall step is acceptable for the administrator.
5. Mockups listed under "Not built".

## Sandbox smoke (not in the repo)
Three processes (main on 8001, an admin device, a finance device) on one machine with three test databases passed 17 checks over real HTTP on an earlier base. The re-pairing, kill-during-pull, hidden-field and create-through-pull scenarios were not covered. Re-run it on this base before trusting any of it.

## Pairing a new device in place of a refused one (item 6 a, Mo 30 Nov 2026, Q6.1 option 2)
- Button "ربط جهاز جديد مكانه" on the refused-edits page (/sync/refused) and on the sync status page (/sync/status, which now lists the devices: name, role, state, last sync). The status page also has "+ ربط جهاز جديد" for a first device.
- GET/POST /sync/devices/replace/{device_id} and GET/POST /sync/devices/new: main device, system admin, CSRF. Confirm step (new name suggested, old role kept), then the one-time code (10 minutes, shown once, never stored in clear or audited). Replacing revokes the old device in the same step. A new name must be a name never used.
- Writer defaults: the new name is also the pairing slot; the code screen shows the LAN key fingerprint when this computer has a certificate.
- Not built: a "stop device" button (the revoke route stays JSON only).

## LAN switch (item 6 b, Mo 30 Nov 2026, Q6.2 option 2)
No screen. The LAN listener stays a setting of the main computer's configuration file (SYNC_LAN_ENABLED, SYNC_LAN_HOST, SYNC_LAN_PORT, SYNC_TLS_DIR) and a separate process (`python -m app.sync_lan_server serve`), changed from the main computer only, as today. No migration 0103.

## Assistant edit rights (Q5a, Mo 30 Nov 2026)
- The assistant device sees and edits name, nationality, national id, fingerprint number, phone and address of existing employees. Salary stays hidden from it in every case. Hire date and status are not editable from it.
- A device copy for the assistant must keep phone and address (only salary and the other hidden columns are blanked).

## Salary notices (Q5, option 1)
- Built: migration 0103 (`salary_change_notices`), synced entity, `/salary-notices` page and menu counter, finance salary form (main: applies at once; device: pending until main applies), the HR manager's employee edit screen writes the notice, 3-device trial scenario `s_salary_notice`.
- Not built: the HR manager has no separate device-side salary form (edits happen on main). No push of notices to the phone.
