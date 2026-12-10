# Browser validation — 2026-12-10

Tested the publishing copy on an isolated localhost server (8878) using a temporary SQLite database and three fictional students. No production student data or payments were changed.

- AI year 3, GPA 2.50: login/profile; readable name in light mode; registration blocked before payment; cancel payment; recreate and confirm payment by button; six required courses plus explicitly chosen AIE31; confirm seven courses/18 credits; reload and read saved timetable.
- Correct withdrawal from cloud computing to Operations Research with `لا قصدي بحوث العمليات`; confirm withdrawal (six courses/16 credits); restore by button (seven/18).
- Thursday-free schedule preview and confirmation.
- Log out and into a separate SEC student: no previous account conversations; compound payment/registration; two separate confirmations; seven courses/17 credits including local university skills.
- SEC year 3, GPA 1.80: five eligible courses/12 credits, respecting the 15-credit ceiling and prerequisites.
- Independent finance office refuses registration; affairs office displays the current student profile.
- No browser console errors observed. Dark reply cards inspected visually.

Found and fixed a welcome-screen note that hardcoded seven courses. It now displays the server-issued student course and credit limits.

## Admin browser check

The first read-only admin dashboard was tested in the same isolated setup: rejected password, successful login, overview totals, student ID search, seven-course timetable and receipt, NUNI301 search, an empty year filter, and logout followed by reload. No JavaScript console errors were observed. Admin password tests use temporary credentials; no shared or default admin password is installed.


## 2026-12-10 — Admin editing

Isolated temporary database, synthetic student 910001; no live records modified.
Browser: authenticated admin, edited name and GPA 2.5→1.8, reviewed before/after,
confirmed save and observed 5-course/15-credit limits. Edited NUNI301 hours 2→3;
Back returned to the form, a self-prerequisite was rejected, corrected preview saved.
Reopened form showed 3 hours; changing to 4 then cancelling retained 3.
Inspected rendered RTL form; browser console errors: none.
