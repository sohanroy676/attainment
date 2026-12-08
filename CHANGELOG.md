# Changelog

## v1.1.1 (unreleased)
- Fix (manual test): a lecturer's "Submit" task opened a page they were refused. The approval page now opens for anyone who holds rights over at least one section of the course, shows only their sections, offers only the buttons they may press, and hides review, approval and signature. The demo gets a second lecturer (`a.lecturer2`, same password) for section B, because with nobody to submit section B a demo result could never be reviewed. `seed_demo_course` adds that user to an already-seeded demo too. A test now walks the demo from marks to a signed result using only the demo users.
- Fix (manual test): the course page had no way to reach the batch results. It now lists the batches the course counts towards, with links to the batch result, the batch comparison and the batch approval page (shown only to people with `reports.view` over the programme).
- Fix (manual test): the "← Home" crumb on 14 pages now says "← Back" and returns to the page the person came from (same-site referrer only; the page itself, the sign-in page and other sites fall back to Home). When the previous page is Home it still says "← Home".
- Fix (manual test): `scripts/ops/restore_test.sh` failed with "no such service: ops" because it used only the development compose file. It now defaults to both compose files.
- Fix (manual test): two-factor set-up. The page shows a QR code (made on the server with `segno`) and the key in blocks of four; pressing the set-up button again or refreshing no longer swaps the key (a separate "Make a new key" button does); a wrong code explains when the phone's clock is minutes off, and the server's UTC time is shown.
- Fix (manual test): a proposed pass-mark override is now a task ("Decide the proposed pass marks of ...") in My tasks for IQAC and the HoD, linking to the paper page; it disappears when decided or when the result is approved.
- Fix (manual test): the golden-data builders (`scripts/build_ds_a.py`, `build_ds_b.py`) read workbooks whose chart XML openpyxl refuses (the mentor's batch file) through `scripts/workbook_loader.py`, which reads a temporary copy without charts. Run on the mentor's two workbooks, all golden and acceptance tests pass (R1 2.18 not attained, R2 2.32 attained, batch roll-up).
The test report is `docs/test-reports/v1.1.1.md`.
Usability round 2. A plain sentence at the top of course and section results ("Course attainment 2.92 against a target of 2.2: attained", plus the weakest course outcome) and a collapsible "How to read these tables"; a "Getting started" box on the home page; a skip link, a focusable main area and announced messages for keyboard and screen-reader users. Checked by hand at phone width (375 px): home, marks start, marks grid, help and account pages have no sideways page scroll.

- Friendly 403, 404, failed-form and server-error pages (a way home, no internal detail). The marks start page shows "N of M students complete" per assessment, and the marks grid says which roll numbers still have empty boxes (`marks.completeness`; a number, 0, AB or - counts as filled, only an empty box is missing).

- Audit viewer filters (action, record type, person id, from and to dates; a bad value is named, not ignored silently) and a CSV download of the filtered list (no before/after details, formula-looking cells defused, department-scoped for a HoD, rate-limited, and itself written to the audit log as `audit.exported`).

- Copy last year's question papers (`assessments.copyable_papers`, `copy_chosen_papers`, page `/papers/copy/<offering>/`, link on the course page): a coordinator starts a new offering from the papers of an earlier offering of the same course (questions, maxima, CO tags, choice rules; pass-mark overrides are not copied). All or nothing, one paper per assessment, other colleges' and other courses' papers refused.
- A course over the years (`results.course_trend`, page `/results/trend/<course>/`, link on the course page): the course and each CO value for every term the course was taught to a programme, signed result first. Shows only terms the viewer may see.
- Failed sign-ins of a known user name are audited as `auth.login_failed` (user, time, address; never the password). Unknown names write nothing.
- Two-factor reset by a college administrator (`twofactor.admin_reset`, page `/accounts/people/`, menu entry "People"): clears another person's two-factor sign-in with a reason, audited as `auth.2fa_reset`; you cannot reset your own, and other colleges' users are refused.
- Progress overview (`workflow.overview`, page `/workflow/progress/`, menu entry "Progress"): one row per course and programme the person may see, with whether a result exists and its stage (not started, reviewed, approved, signed, reopened), and a count per stage.

## v1.1.0 (unreleased)
- Dry run of a method (`engine/diff.py`, `results.preview_method`, page `/results/method-preview/<version>/`): run a method version on a course's real marks beside the one in force and list every value that would change, with status changes marked. Nothing is stored. Needs `method.edit` and `reports.view` over the course.

- Method wizard (`methodology.wizard_settings`, `apply_wizard`, page `/methods/version/<id>/wizard/`): plain fields for level limits, pass marks, tool weights, final weights and rounding on a draft. Values are range-checked, then the full method check runs before saving. Needs `method.edit`; published versions have no wizard.

- Two-factor sign-in, optional per person (`apps/accounts/totp.py`, `twofactor.py`, pages `/accounts/two-factor/` and `/accounts/security/`): authenticator-app codes (RFC 6238, no new package; the RFC vectors are tests), a used code cannot be reused, eight single-use recovery codes, five wrong codes lock the code step for 15 minutes, turning off needs password and code. Secret and recovery hashes are kept out of the audit log; enable, failure, recovery use and disable are audited. New columns on the user table (migration 0003). Not yet: making it compulsory for some roles, an administrator reset button.

- Nightly audit-chain check: `verify_audit --record --email`, the `scripts/ops/nightly_audit.sh` job, a stored result per college (`audit.ChainCheck`, append-only, with row-level security; migration 0002), a status banner on the audit page (passed, broken, stale, never run) and an email alert to `AUDIT_ALERT_EMAILS` for a broken chain. The ops container now gets the email settings.

- Email reminders (`workflow.reminders`, `send_reminders --all|--college`, `scripts/ops/daily_reminders.sh`): one digest a day to each person with tasks waiting, no marks or student data, opt-out on the account page (the former security page is now "My account"), `SITE_URL` for the link. New user columns `email_reminders`, `reminded_on` (accounts migration 0004). Removes the "email reminders" line from the known limits.

- Course-level old-workbook comparison (`results.CourseHistoric`, `compare_course_with_imported`, `imports.historic_course`, pages `/results/<offering>/compare/` and `/imports/historic-course/<offering>/`): CO direct, CO final and course values typed in an old workbook are shown beside the calculated ones, marked where they differ at the method's display precision. IQAC uploads (`batch.prepare`), anyone who may view the course reads. New tenant table with row-level security (results migration 0006). Closes the open item "course-level comparison (A6 and M3 at course level)".

## v1.0.2 (unreleased)
Usability round after the first outside review. A role-aware menu on every page; a home page with plain-language actions, the person's courses and a count of tasks waiting; a marks start page (`/marks/`); a help page (`/accounts/help/`); back-links and a one-sentence intro on result, approval, report, paper and audit pages; a new stylesheet; messages shown once from the base template; a link to the downloadable sheet on the marks upload page; the demo-navigation fixes (set-up links, scoped paper page). Added `scripts/ops/upgrade_check.sh`, an update-and-rollback rehearsal that needs no Docker. Gate exceptions as before: golden tests skip, manual-test results are not itemised.

## v1.0.1 (2026-11-18)
v1.0.0 plus the items carried over from earlier versions: batch prepare/approve/sign tasks in the inbox; the HoD reads the audit events of their own department; result pages mark overridden pass marks and show a target proposal (display only); observations and plans can be edited (audited before and after); pasting a block from Excel into the marks grid (small script, browser tests); CI installs the browser for the end-to-end tests; the three GitHub Actions bumps from Dependabot. Same release-gate exceptions as v1.0.0: no manual tests by anyone but the author, golden tests skip (DS-A and DS-B absent), update-rollback cycle untested.

## Earlier versions (tagged v0.2.0 to v1.0.0 at the owner's instruction with the same exceptions)

### v1.0.0 - the prototype (built, not yet released)
- Acceptance suite: one named test for each of the 20 scenarios (`tests/acceptance`). Demo data: `seed_demo_course` adds a synthetic Deep Learning like course with marks to both demo colleges (roll schemes 1.. per section and 1-130 across the batch). Demo script, open-items list, test report.
- Not a release: the release gate (golden data from the real workbooks, manual tests, CI on a pushed branch, mentor notes) is owed.

### v0.11.0 - hardening, privacy and operations (built, not yet released)
- Security: decompression-bomb guard on every Excel upload; per-user rate limits on PDF rendering, uploads and the full export; `verify_audit` command (every college, non-zero exit on a broken chain); `create_college` command; dependency audit in CI; `docs/security-review.md`.
- Isolation sweep: every record endpoint found in the URL configuration is requested with GET and POST as six users of another college.
- Privacy (`apps/privacy`): retention list, notice, then anonymising of name and identifiers after the notice period (marks stay; stored upload files purged; audit chain stays valid); per-student data export (audited); `anonymise_roster` for fixtures and demo data; `RetentionNotice` table with RLS.
- Operations: encrypted backup and restore scripts, scheduled restore test, `update.sh` with rollback, `docker-compose.prod.yml` (no published database port, read-only app, log rotation, public or internal HTTPS, `ops` profile with the superuser login).
- Performance: the marks grid loaded rows, cells and roll numbers per student (2.4 s for 130 x 30); now bulk-loaded. Performance tests for the grid and the result pages.
- Accessibility: a script scans the key pages; fixed unlabelled mark cells and reason boxes and report pages without a main area.
- Fix: an error inside `college_context` was hidden by a second error while restoring the college.
- Documents: admin guide, user guide, known limits, privacy notice template, test report with what was not run.
- Not done: demo deployment, full update-cycle test (A9), 10-college volume test, manual tests M1 to M6.

### v0.10.0 - reports and exports (built, not yet released)
- PDF reports (WeasyPrint) from HTML templates with a footer and a provisional watermark: CO sheet per assessment, theory and lab analysis, CO-PO/PSO table, Action Taken Report, batch report with a three-batch chart, explanation appendix. Excel for the main tables, NBA course list, full college export (Excel and JSON). Per-college template override.

### v0.9.0 - department, batch and quality loop (built, not yet released)
- Batch roll-up from signed course runs per programme batch (PO and PSO direct, indirect, total, status, core and non-core counts), recording the course runs used and the ones left out; indirect values and targets per outcome; a switch to include unsigned courses (marked, provisional).
- Batch sign-off: prepared (IQAC), approved (HoD), signed (principal); the signed batch run is frozen by the database; reopening needs a reason and starts a new cycle.
- Earlier batches: PO values from an old workbook (CSV or Excel, checked whole, file kept), three-batch comparison, and a side-by-side check of computed against old values at the method's shown precision (`engine/compare.py`).
- Gap view: COs under the course target, the weakest question parts (pooled over sections), POs and PSOs under their batch target (`engine/gaps.py`).
- Quality loop: observations (drafted from the gap view), action plans that carry to the course's later offerings, actions taken with dates and proof files (PDF, PNG, JPEG, 5 MB each, checked by their bytes, per-college cap).
- Speed: a batch of 100 courses by 15 outcomes rolls up and renders in under 3 s. Isolation sweep over every new page.
- Not built: target-revision proposal, Action Taken Report (v0.10.0), course-level comparison with old workbooks, batch tasks in the inbox, editing of observations and plans.

### v0.8.0 - workflow and governance (built and verified locally)
- Fix: a department-scoped HoD can now approve a pass-mark override for their own offerings (the check was college-wide only).
- Section marks: draft, submitted, accepted or returned (reason). Course result: reviewed, approved, signed, reopened (reason, new cycle). Table-driven state machine.
- Approval locks marks (service check plus database trigger); signing seals the run (frozen by triggers, content hash); reopen unlocks and stores a new run; "differs from signed" banner.
- Overrides refused after approval. Signature records (name, role, time, hash). Support grant (time-limited, not yet enforced). Task inbox and audit viewer.

### v0.7.0 - results and explanations (first end-to-end slice)
- Input snapshot builder from roster, marks, papers, outcomes, targets, indirect values and the method in force; calculation runs per offering and programme (latest replaces latest; snapshots kept); stored result values; checklist of what is missing; provisional versus complete.
- Course, section and programme-separated result pages, Explain panel on every number (parts, pass counts, denominators, attempt rates, small-group flags, method and engine version, input hash), indirect value entry labelled "entered, not measured", Excel export.
- Automatic recalculation after commit when marks, mapping, target, method, indirect values, approved overrides or enrolments change (one run per offering per transaction).
- Hand-computed two-section example reproduced end to end. Real R1 and R2 on screen still wait for the DS-A fixture.

### v0.6.0 - marks entry and import
- Mark rows and cells with all states (value including 0, blank, absent, withheld, exempted, not applicable, not attempted), attempts, optimistic locking by row version, append-only change history (database-enforced), reason required after submission, per-section permissions (lecturer own section, exam branch SEE only, auditor read-only).
- Server-rendered marks grid, pre-filled Excel sheet per section, marks import with preview and all-or-nothing commit (file kept), SEE script mapping and SEE import by script number with best-N warnings, file safety (uncached formulas, entity attacks, size, type).
- Engine adapter turns stored marks into engine input. Not yet: the Jspreadsheet grid with paste and its browser test (A11), and the DS-A import counts (A10).

### v0.5.0 - outcomes, question papers and methods
- Programme outcomes, versioned course definitions and COs, CO-PO grid (blank, 0, 1, 2, 3; all-or-nothing save naming bad cells), targets per offering and per outcome and batch; grid screen; CO and map import from CSV or Excel.
- Question papers (questions, parts, CO tags, choice groups with best N and best K parts), plain-word validation, pass-mark overrides that need a reason and IQAC approval before the engine sees them, copy to a new offering, paper page.
- Methods and versions (draft, active, retired) stored as the engine's JSON; the database refuses to change or delete a published version; assignment with inheritance and locks; Vasavi theory and lab templates; validated editor screens.

### v0.4.0 - academic structure and roster
- University, department, programme, batch, year, term, courses with several codes, course groups, offerings, sections, faculty assignment; setup through Django admin, audited.
- Students with scoped identifiers and history, batch and section memberships, enrolments; withdrawn and not-enrolled kept apart.
- Roster import (CSV and Excel, cached values only) with preview, reconciliation, row-numbered errors and all-or-nothing confirm.
- Role checks now understand containment: a department head covers the department's sections.

### v0.3.0 - engine: full pipeline and batch
- Section roll-up (pct, level, attainment stages; mean or weighted by students), CO to PO/PSO mapping, batch roll-up with count status, target revision rules and near-target warning, precision per level (truncate, round, none), marks-weighted and student-level CO aggregation, `run` for offerings and `batch` commands.
- R1 and R2 PO/PSO values and the R3 PO9 rule reproduced without private data.

### v0.2.0 - engine for one course
- Pure Decimal engine: Pydantic method schema, steps, trace, input and output hashes, `python -m engine run`. Golden R1/R2 tests wait for the DS-A fixture.

## v0.1.0 - 2026-11-13
Foundation and tenancy.

- Django skeleton, `/healthz`, Docker Compose (PostgreSQL 16, migration job, app, Caddy).
- Separate owner and non-owner app database roles; row-level security forced on every tenant table, fail-closed, set per request transaction.
- Accounts: login, logout, password reset, 10+ character Argon2 passwords, lockout, 30 minute idle sessions, CSP, HSTS and cookie flags.
- Scoped roles and a single permission service.
- Append-only, hash-chained audit log.
- `seed_demo` command, CI with PostgreSQL service and image build, MIT licence, README quickstart.

Known gaps: no platform-admin user; failed logins not audited; scope containment waits for v0.4.0. Manual tests M1 to M5 not yet independently run (see `docs/test-reports/v0.1.0.md`).
