# Attendance owner decisions, 29 November 2026

Recorded from the owner's (Mo's) own replies. Times are Cairo time.

## Duplicate names (9:13:53, answer "1")
Adopt the proposal: always use the fingerprint number or employee code. Punches that can be identified only by a duplicated
name stay unmatched with an HR notice and no longer reject the whole upload. A duplicate employee code or fingerprint number
stays rejected. Built in `app/attendance_aliases.py`; the punch-review screen shows one notice line when something is unmatched.
The punch-review parser never matches by name at all, so a shared name only stopped the upload before this change.

## Punch on a registered rest day, leave or holiday (9:16:54, answer "1")
Adopt the note, from registered data only. There is no fixed company rest day (Mo, 9:13:30: the rest day varies), so nothing
new is configured. The data used:
- a confirmed leave record of the employee, of any type including weekly rest (draft and cancelled records are ignored). This
  already existed before this decision: the day is marked `needs_review` with the leave record numbers and HR decides.
- an official holiday HR entered (`LeaveHoliday`): added in this change as a note only. The row, its status and the worked
  time are not changed.
If HR does not register a rest day as a leave record, no note appears for it. That is not an error.
