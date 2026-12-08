# Docs change list, 30 November 2026 (batch 15, docs v2)

Base: `ci-next-counter 38e89f9` (ui-overhaul `4ad643e` is an ancestor; the stack runs through `2b2af2f`).
Scope: documentation and comments only. Nothing was deleted: stale lines are marked `SUPERSEDED` / `مُستبدل` in place, and every change is listed here.

## 1. Files changed

| File | Change | Why |
|---|---|---|
| `USER_GUIDE.md` L112 | Appended the 2026 tier-schedule caveat to the trial-balance note | The note said 2027 is the only start year while §13 item 11 allows a 2026 tier-schedule start. Owner 30 Nov 00:08:51 "2026 كمان" and 00:29:13 (2026 trial with real data, 2027 the real start) |
| `USER_GUIDE.md` §10 L200 | Backup alert threshold 7 days -> 3 days, plus the red banner and the Telegram message | `app/main.py:879`, `app/backup_alert.py` (STALE_DAYS = 3, message once per 20 hours), owner 29 Nov 20:25 "3" |
| `USER_GUIDE.md` §10b L205 | Added the backup alert to the Telegram alert list | `app/telegram_alerts.py:50` ("backup_stale") |
| `USER_GUIDE.md` §13 item 4 | Added the owner's year-end cash rule and marked it not built | Owner 30 Nov 01:01:09 "2" and 01:03:26 "توصيتك": half of what was earned, not half of the full entitlement. Code still pays half of the full entitlement (`app/leave_annual_settlement.py:55`) |
| `USER_GUIDE.md` §15 items 4-7 | Added the sync decisions: automatic sync every 30 minutes 08:00-18:00 with a "sync now" button, LAN access encrypted and off by default, the rejected-changes screen after a restore, the dead secondary device rule | Owner 01:16:15, 01:19:08, 01:20:42, 01:22:10-01:23:36. Not built at this base |
| `USER_GUIDE.md` §16 item 4 | Blank form is one page; the two decided fields are recorded as not added yet | Owner 01:33:46 "1", 01:33:54 "وتكون ورقه واحده", 01:30:40 "موافق ضيفهم"; the no-link rule is the owner 00:15:39 "لا الاستماره دي بتخرج بس ومش مربوطه باي حاجه" |
| `USER_GUIDE.md` §4 | Renumbered items 11-14 to 8-11 | The list jumped from 7 to 11 with no items 8-10; no text removed |
| `CHANGELOG.md` | New top entry: batch 15 | Records 29-30 Nov: built / decided-not-built / open, with each owner message time and the code boundary. Reviewer 6 fix: the 01:27:19 "1" is quoted without an interpretation and the no-link rule cites the verified 00:15:39 message |
| `CHANGELOG.md` batch 14 tier line | Appended a `SUPERSEDED` marker | That line says tier changes apply from 2027 only; owner 00:08:51 changed it to 2026 as well |
| `docs/CENTRAL_EXECUTION_LEDGER_AR.md` item 11 | Marked the "0%, not started" line `مُستبدل`, added a 30 Nov status bullet | Job application screens and blank-form print are built and stacked (2b2af2f); link to an employee record is cancelled by owner 00:15 |
| `docs/CENTRAL_EXECUTION_LEDGER_AR.md` item 4b | Marked the "25% basis is an open decision" line `مُستبدل` | Owner settled basic-only on 29 Nov 12:39:02 and the cap exception on 12:42-12:58 |
| `docs/CENTRAL_EXECUTION_LEDGER_AR.md` item 5j | Marked the "not verified" status `مُستبدل` | Login alerts are built and raised; the backup alert was added in 195ff85 |
| `docs/CENTRAL_EXECUTION_LEDGER_AR.md` item 8b | Marked the "awaiting test" status `مُستبدل`, added an AI phase 1 bullet | Owner started AI phase 1 at 01:13:30; it is in review, no code in the tree |
| `docs/CENTRAL_EXECUTION_LEDGER_AR.md` new item 5h | Added the backup-alert item the code already cites | `app/backup_alert.py:1` calls itself "ledger 5h" and no such item existed |
| `docs/CENTRAL_EXECUTION_LEDGER_AR.md` new item 6h | Added the sync group B decisions (B1-B5 plus the 30-minute schedule) and the security principle | Owner 01:16:15 to 01:23:36; not built |
| `docs/CENTRAL_EXECUTION_LEDGER_AR.md` item 2kh | Added the insurance-counter row | Owner 00:43:22, 00:45:45, 01:24:49; built at 38e89f9 (0097), HR entry screen not built |
| `docs/PROJECT_DECISIONS_NOTEBOOK_AR.md` D7 | Marked the "overtime basis not decided" line `مُستبدل` | Owner decided basic-only 29 Nov 09:06:51 and the code follows it |
| `docs/PROJECT_DECISIONS_NOTEBOOK_AR.md` year-guard entry | Appended a 30 Nov cross-reference | 2026 stays the trial year, but tier schedules now start in 2026 too; the code guard still refuses closing a 2026 source year |
| `docs/PROJECT_DECISIONS_NOTEBOOK_AR.md` end of file | New entry: decisions of 29-30 Nov with owner times, and the writer defaults listed separately | Mo asked for the new decisions to be documented; only channel-verified items are called owner decisions |
| `docs/DOCS_CHANGE_LIST_2026_11_30.md` | New file (this list) | Mo asked for a list of every change |

## 2. Marked, not deleted

Every marker sits on the stale line itself and names the date and the source (owner message time or commit). The lines marked in this patch: CHANGELOG batch 14 tier line, ledger item 11, 4b, 5j, 8b, notebook D7, notebook year-guard entry.

## 3. Refresh of the built / not-built labels

[SUPERSEDED 30 Nov 2026: pushed to ui-overhaul at dc74f41 under re-committed hashes, see CHANGELOG batch 15; not accepted] Now built, independently CLEAR, stacked in CI, not pushed to ui-overhaul: day-exact tiers v3 (d3c81e7, 10 service years independent), insurance counter 0097 (38e89f9), blank form (2b2af2f).

Still not built: year-end cash = half of what was earned (patch A in progress), sync B2-B5 screens and TLS (B4 build starting), AI phase 1 (in review), the two extra blank-form fields (in progress).

## 4. Not checked by me

- No test run, no screen opened in a browser, no Windows check.
- Owner quotes are the WhatsApp messages recorded in the channel, with Cairo times; not re-verified against a second source.
- The build labels follow Sanad's 1:38 message and the code I could see at this base; a later commit could move them again.

## 5. Follow-up at dc74f41 (labels and receipt mapping)

- CHANGELOG batch 15: three stale labels marked SUPERSEDED in place, nothing deleted: B4 TLS (built at dc74f41), the job-application fields
  position_applied and start_date (built at 394e9f6), and the work-start receipt Word download (built at 7521a7a; the owner's words are "8. ابني", an item in his own free-standing numbered list; that it means the receipt, and ledger item 9أ, are the writer's inference and numbering; commits 014a583
  and 7521a7a mislabel it 10/8ج and 8ج).
- USER_GUIDE section 15 item 5: "not built yet" marked superseded for TLS. Items 4 and 6 stay not built. Section 16 item 4 already described the two fields.
- Built and pushed to ui-overhaul (checked by ancestry against origin/ui-overhaul at dc74f41: dc74f41, 7521a7a, 394e9f6, 014a583 are all ancestors), not accepted. "Review CLEAR" appears only in commit text and was not verified by this writer.
- No percentage changes. Tests not run by this writer. Window-probe verdict: unrecovered evidence gap, not a failure.
