# User guide

For lecturers, coordinators, heads of department, IQAC staff, the exam branch and the principal. It follows the order of the work: enter marks, submit them, look at the result, get it approved and signed, print the report.

You only ever type **marks** (and, for IQAC, the indirect value and targets). Levels, counts, percentages and attainment are worked out for you, and every one of them can be explained.

## 1. Signing in
- Open the college's address and sign in with the username and password the administrator gave you. Passwords need at least 10 characters. Five wrong tries lock the username for 15 minutes.
- After 30 minutes without activity you are signed out; whatever you saved is kept.
- The first page lists your roles. **My tasks** shows what is waiting for you, with a link to each item.

## 2. Entering marks (lecturer, coordinator)
You enter marks for the sections you teach. Marks are kept **per question part** (1a, 1b, ...), not per question.

Each box means something different:
| You type | Meaning |
|---|---|
| a number, including `0` | the student answered; the mark is that number |
| `AB` | absent |
| `-` | not attempted |
| `WH`, `EX`, `NA` | withheld, exempted, not applicable |
| nothing | nothing entered yet (blank is **not** the same as 0) |

A mark above the part's maximum is refused. Two ways to enter:
1. **On the page.** Open the assessment for your section; type into the boxes and press **Save**. If someone else changed a box after you opened the page you are told, and nothing is overwritten silently.
2. **From Excel.** *Download the sheet* (roll numbers and the question columns are already in place), fill it in, and *Upload a filled sheet*. You see a preview first. If **any** row has a problem the whole file is refused, so a half-imported sheet never happens. Save the file in Excel before uploading; a formula that was never calculated is rejected with its cell named.

For the semester exam the exam branch enters marks by script number and maps scripts to students.

Every change is kept (who, when, old and new value). After you submit, changing a mark needs a reason.

## 3. Submitting
When a section's marks are complete, **submit** the assessment. The coordinator **accepts** it or **returns** it with a reason. Accepted marks cannot be edited. Wait for the coordinator before expecting a final result: until every section is accepted, the result is marked **Provisional**.

## 4. Reading the result
Open the course result from **My tasks** (or the link your coordinator sends).
- **Provisional** (with a red notice and a list of what is missing) means something is still missing: marks not entered, a target not set, an indirect value not entered, a paper not set up. Fix the item and the result recalculates by itself.
- Each number is a link: **Explain** shows the question parts, pass counts, the denominator used, the method and engine version and the input fingerprint behind it.
- A `*` beside a percentage means the shown figure sits on a level boundary that the exact figure does not reach (the unrounded value is on the Explain page).
- **Indirect** values are *entered, not measured*, until surveys arrive in a later version.
- **Gaps** lists the COs under target and the weakest question parts, to start an observation.

## 5. Pass marks that differ from 60%
By default a part is passed at 60% of its maximum. If a paper really needs a different pass mark for a part, a person with the paper-editing right (the coordinator) proposes an override **with a reason**, and IQAC or the head of department approves it. Overrides can only be made before the result is approved. Every override is listed on the printed report.

## 6. Approving and signing
Coordinator → **review**; head of department → **approve** (this locks the marks); principal → **sign** (this freezes the result: nobody can alter it afterwards). To change a signed result, someone with the right *reopens* it with a reason; that starts a new cycle and the earlier signed result stays on record. For a batch (all courses of a programme and batch), IQAC prepares, the HoD approves and the principal signs in the same way.

## 7. Reports
From a course result choose **Reports**: CO sheet per assessment, course analysis (theory or lab), CO-PO table, Action Taken Report, and an explanation appendix. Each can be viewed on screen, downloaded as PDF, and the main tables as Excel. The batch report (with the three-batch chart) is under the batch result. Every page carries a footer with the college, programme, batch, course, method version, engine version, run id, status, time and a fingerprint; an unfinished result is watermarked **PROVISIONAL**. IQAC and admin can also download the NBA course list.

## 8. Observations and the action plan
On the quality page write what you saw in the results (the gaps page offers a draft) and what will be done next time. Plans carry forward: next year you record **what was done**, with the date and proof (PDF, PNG or JPEG, up to 5 MB each). They appear in the Action Taken Report.

## 8f. What is still missing on a marks sheet
The **Marks** page shows, for each assessment, how many students are complete. Open the sheet and the note at the top lists the roll numbers that still have empty boxes. A box counts as filled when it holds a number (0 too), AB or -; only an empty box is missing. Fill them in or mark them AB or - before you submit.

## 8g. Searching and downloading the audit log
On the **Audit log** page you can filter by what was done (the action starts with), the kind of record, a person id, and a date range, then press **Filter**. **Download this list as a spreadsheet** gives the same filtered list as a CSV file (it does not include the before and after details). A HoD sees and downloads only their department's events. Every download is itself recorded in the log.

## 8h. Starting a new year from last year's papers (course coordinator)
On the course's result page press **Copy question papers from an earlier year**. Tick the papers you want (one per assessment) and press **Copy**. The questions, maximum marks, outcome tags and choice rules come across; pass-mark overrides do not, because they need a fresh approval. If anything is wrong nothing is copied.

## 8i. A course over the years
On a course's result page press **This course over the years**. A table lists the course value and every CO for each term the course was taught to that programme, oldest first. A signed result is used where there is one; the status row says whether each column is signed, calculated or provisional. You see only the terms you are allowed to see.

## 8j. Progress overview (HoD, IQAC, auditor)
Open **Progress** in the menu. One row per course shows whether a result exists (none, provisional, calculated) and its stage (not started, reviewed, approved, signed, reopened), with a count per stage on top. Click a course to open it. You see only the courses your role covers.

## 8a. Trying a method before you use it (IQAC)
Before you activate a new method version, open it under **Methods** and press **Preview on a course**. Choose a course and press Preview. The page runs the new rules on that course's real marks beside the method in use today and lists every value that would change: levels, CO values, the course value and the PO values. Rows marked "status change" would change what a person is told, for example attained becoming not attained. Nothing is saved and no result changes. If the new version cannot be run on that course, the page says why.

## 8b. Changing a method with the wizard (IQAC)
Open a **draft** version under **Methods** and press **Change the main settings in plain fields**. You can set where each level starts, the pass mark of each tool, the weight of each tool and of direct against indirect, and the rounding. Press **Save draft**. A value that is not a number, is out of range, or makes the weights not add up to 1 is refused with a message naming the field, and nothing is saved. Published versions have no wizard: copy one to a new draft first. Preview the draft on a course (section 8a) before you activate it.

## 8c. Two-factor sign-in (everyone, optional)
Click your user name at the top right to open **Sign-in security**. Press **Set up two-factor sign-in**, add Attainment to an authenticator app on your phone with the setup key shown, and type the 6-digit code the app shows. Save the eight recovery codes: they are shown once and each works one time if you lose your phone. From then on, after your password you are asked for a code. Five wrong codes block the code step for 15 minutes. To turn it off you need your password and a code. If you are locked out and have no recovery code, there is no reset button yet: ask the person who runs the server to clear it (a known limit).

## 8d. Reminder emails
If your college has set up email and your address is saved, you get at most one short email a day listing what is waiting for you. It holds no marks or student details. To stop it, click your user name at the top right and untick the reminder box under **Reminders**.

## 8e. Comparing a course with its old workbook (IQAC)
On a course's result page press **Compare with the old workbook**. IQAC can upload a .csv or .xlsx file whose first row is `Outcome`, then `Direct` and/or `Final`, with one row per CO (CO1, CO2 ...) and a row `Course` with the course value in the Final column. The page then lists each value calculated here beside the old one, marks the rows that differ at the precision the method shows, and shows the difference. The file is checked completely before anything is saved and is kept as the source; a new upload replaces the same columns. The old values are never used in any calculation.

## 9. What you cannot do (by design)
- See another college's data, or another section's marks if you only teach yours.
- Type a calculated number (level, count, percentage).
- Edit approved or signed marks without a reopening and a reason.

If something looks wrong, use **Explain** first; then tell your coordinator or IQAC with the run id from the page footer.
