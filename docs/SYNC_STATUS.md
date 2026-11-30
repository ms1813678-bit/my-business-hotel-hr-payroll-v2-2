# Sync status (item 6, ز): what works, what does not, what waits for Mo

Read next to docs/SYNC_DESIGN.md. Written against base 89058d5 plus the device-lane patches. Nothing here was run on the hotel laptop or on three real PCs. "Tested" means automated tests on synthetic data, plus the sandbox smoke described at the end.

## Switches
- `SYNC_ENABLED=false` (default): no sync route is registered and the journal hook is not installed. The program behaves as before.
- `SYNC_DEVICE_ROLE=main|secondary`, `SYNC_DEVICE_ID`: a main must use the id `main`; a secondary must not (config check).
- The device commands run only on an enabled secondary: `python -m app.sync_device_cli pair | push | pull | sync | status`. The state file is `SYNC_DEVICE_STATE` (default `./sync_device_state.json`).

## Built and tested (no screen unless noted)
- Main: change-log journal hook, pairing issue and redeem and revoke, device credential, pull, push, executor with the rules, conflict table, incomplete-employee service, restore guard, `/sync/status` admin page.
- Re-pairing a revoked device needs the administrator: the new device prints an 8-digit fingerprint, the admin compares it on `/sync/pairing/pending` (page built from the mockup Mo approved) and presses approve or reject. The fingerprint also binds the credential the device made.
- Device: pair (first pairing code only, re-pairing with approval and `pair --finish`), push, pull applied in one local transaction per page, state file with 0600 mode, `status`. After a push that needs a person, `status` shows `last_push_kind` and `last_push_reason`.
- Ids that sync (Q3: national_id and fingerprint_id to all roles) and the main-only fields (Q4: position, department, daily hours) are enforced by main.

## Not built
- Device handling after a restore: `rebaseline` is built (docs/SYNC_DESIGN.md, "Rebaseline after a restore"). Not built: rolling the device's own data back after discarded edits (needs a copy of main's backup, new device id). Main-side record of refused pushes is a separate patch and its list screen needs a mockup.
- Screens that still need Mo's mockup: conflict list, incomplete-employee alert and completion, returned-session clear, refused-push list, restore-refusal notice, received_at display, a sync-now button.
- LAN access setting and transport security (pinned-key TLS). Until then the device talks plain http, so use it on a trusted network with fake data only.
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
