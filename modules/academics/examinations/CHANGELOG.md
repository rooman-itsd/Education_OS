# Changelog — examinations

All notable changes to this module. Follows Keep a Changelog, semver per module.

## [Unreleased]
- The `examinations-controller` description (and the PRD's role table) said the role is a default of `org-admin`. It is not: a profile role holds a module role only through
  `module_roles` of its dashboard layout, and only the `examination-staff` layout lists it. The wording now says so (decision of 1 Dec 2026: no permission added, `org-admin.yaml`
  untouched, authorisation unchanged). Tests: `test_role_assignment.py` (org-admin holds no examinations key; examination-staff still holds every controller key).
- Results lifecycle (issue #325, directions L and M): migration `ex_0013` adds `moderation_completed_at` and `moderation_completed_by` to `examinations_exam_paper`
  (nullable, no row changed). `completeModeration` (`POST /papers/{id}/moderation/complete`, the assigned moderator) is required before `lockMarks`
  (409 `moderation_not_completed`); after it `moderateMarks` answers 409 `moderation_completed`; the results-pending report's `awaiting_lock` stage now has
  papers. Results carry `marks_obtained`, `maximum_marks`, `percentage`, `outcome` (`pass`, `fail`, or `absent` when no component was sat), `absent_components`,
  `revision` and `exam_cycle_name`; grading is unchanged (how an absent result is graded is an open policy question). See docs/reviewer-decisions.md section 24.
  Tests: `test_api_result_fields.py`, `test_api_marks.py`, `test_api_result_reports.py`, `test_migrations.py` (ex_0013).
- Exam sessions now carry what the contract declares and the Exam schedule widget needs (found by the examination-staff e2e journey): each session paper has
  `course_code` and `course_title` when the offering read model has them (omitted otherwise), and `candidate_count` is the number of distinct students who are
  candidates of the session's papers and not ineligible (it was always 0). Tests: `test_api_session_facts.py`; the four examination-staff data journeys in
  `tests/e2e/dashboards/examination-staff.spec.ts` (schedule, hall tickets issued, results pending, another organisation sees none of it) no longer `fixme`.
- Results approval through platform/workflow (issue #325, approved direction A): migration `ex_0012` adds `approval_set_id` and
  `approval_request_id` to `examinations_result` (no row changes). `submitResultsForApproval` (`POST /exam-cycles/{id}/results/submit-for-approval`,
  key `result:submit`) replaces `approveResultsDepartment` and `approveResults` (removed, with the keys `result:approve-department` and
  `result:approve-all`): it submits the computed results in one request through `eos_core.workflow.submit` (chain `examinations.results`,
  entity `examinations.result_set`) and marks them `pending_approval`. The module consumes `workflow.request.approved` (results become
  `approved`) and `.rejected` (back to `computed`). Without the chain the answer is 409 `approval_not_set_up` and publication stays blocked.
  `ResultStatus` gains `pending_approval`; `Result` gains `approval_request_id`. See docs/reviewer-decisions.md section 22.
  Tests: `test_api_results.py`, `test_api_contract.py`, `test_migrations.py` (ex_0012).
- Eligibility inputs (issue #325, direction J): migration `ex_0011` adds `examinations_person_status`, kept from
  `student-information.person.created` and `.person.status-changed`. Student status is mapped explicitly (`active` passes,
  `suspended` and `withdrawn` fail, anything else or nothing received is a manual review). A cycle with no minimum attendance is now
  *pending configuration* instead of "not required". `Candidate.pending_reasons` (additive) says why each input is pending. No
  attendance or dues source is wired, so no candidate becomes eligible automatically. See docs/reviewer-decisions.md section 21.
  Tests: `test_person_status.py`, `test_api_candidates.py`, `test_domain_eligibility.py`, `test_migrations.py` (ex_0011).

## [0.2.0]
- Per-person erasure and export (DPDP D8, D9, #148; ADR-0009): consumers for `identity.user.erased` and `student-information.person.erased`
  (`application/consumers.py`) call `personal_data.erase`, which anonymises the person's rows and deletes their `person_account` rows; the
  `eos.person_data` entry point (`personal_data.PERSON_DATA`) gives platform/tenancy the person's rows in every table. No migration.
  Marks, results, grades and hall-ticket facts are kept (university regulations). Tests: `test_person_erasure.py`.
- Student identity and the authentication contract (issue #325): migration `ex_0010` adds `examinations_person_account`, kept from
  `student-information.person.account-linked` (a new consumer); `/me/exam-schedule`, `/me/results` and `/me/hall-tickets` now find a student's rows
  by the person their account is linked to, with their own user id as the fallback while no link is known. All 53 operations declare `401`
  (`Unauthorized`, body `{"detail": ...}`) and a test calls each one without credentials. See docs/reviewer-decisions.md section 20.
  Tests: `test_person_account.py`, `test_api_contract.py`, `test_migrations.py` (ex_0010).
- Result reports and the Department Admin widget (issue #325, FR-16): `getResultsPendingReport` (`GET /reports/results-pending`, the data of the existing
  `results-pending` widget) and `getResultsSummaryReport` (`GET /reports/results-summary`) (`application/reports.py`), and the widget
  `examinations.results-summary` (`ResultsSummary.tsx`, key `report:read-department`; its journey in `department-admin.spec.ts` is no longer a `fixme`). A department head
  gets an empty report until the caller's department is known (Q13). `awaiting_lock` is not reported because moderation has no completion flag. Contract:
  `ResultsSummaryReport.exam_cycle_id` may be null. See docs/reviewer-decisions.md section 19. Tests: `test_api_result_reports.py`, `results-summary.test.tsx`.
- Hall tickets (issue #325, FR-8): migration `ex_0009` adds `examinations_hall_ticket`. `issueHallTickets`, `listHallTickets`, `withholdHallTicket`,
  `revokeHallTicket`, `listMyHallTickets` (`GET /me/hall-tickets`) and `getHallTicketReport` (`GET /reports/hall-tickets`, the data of the existing
  `hall-tickets-issued` widget) (`application/hall_tickets.py`); `GET /me/exam-schedule` now carries `hall_ticket_status`. One current ticket per student and
  cycle, a revoked one is final, repeats change nothing, withholding is a manual decision with a reason. Not built, and why: the ticket file
  (`platform/documents` has no client in `packages/sdk`, so `document_id` is null and `events.yaml` declares it optional on
  `hall-ticket.issued`), and withholding from dues (`GET /dues` exists; how a module calls another's API is undecided). See
  docs/reviewer-decisions.md section 18. Tests: `test_api_hall_tickets.py`, `test_migrations.py` (ex_0009).
- Results workflow (issue #325, decisions D4 and D5): migration `ex_0008` adds `examinations_result` (one row per version; nothing is
  deleted). `computeResults`, `approveResultsDepartment` (new, first stage), `approveResults` (now the second stage, key
  `result:approve-all`), `publishResults`, `listResults`, `listMyResults` (`GET /me/results`) and `reviseResult`
  (`application/results.py`, `domain/results.py`). `ResultStatus` gained `department_approved`. Computation needs the cycle in
  evaluation and papers all locked; the percentage, pass and band rules, the offerings that are skipped and why, and the retries
  that change nothing are listed in docs/reviewer-decisions.md section 17. `result:approve-department` and `result:read-department`
  alone grant nothing until the caller's department is known (Q13). Publication sends one `result.published` per student with a
  credit-weighted average and moves the cycle to `results_published`; a revision makes a new published version and sends
  `result.revised`. Tests: `test_domain_results.py`, `test_api_results.py`, `test_migrations.py` (ex_0008).
- Candidates and eligibility (issue #325, decisions D2 and D7): migration `ex_0007` adds `examinations_registration_ref`, kept by
  new consumers of enrolment-registration's `course-registration.confirmed` and `.withdrawn` (idempotent on the envelope id; a
  withdrawal is final, even when it arrives before the confirmation; a registration type other than regular, supplementary or
  backlog is refused). `determineEligibility` (`POST /exam-cycles/{id}/eligibility-runs`) creates or refreshes one candidate per
  registered student per paper, `listCandidates` (`GET /candidates`, organisation-wide key; `candidate:read-department` alone grants
  nothing until the caller's department is known, Q13) and `overrideCandidateEligibility` (`PATCH /candidates/{id}`, a reason is
  mandatory) complete the slice. Registration types: a regular registration makes candidates in cycles that are not supplementary;
  supplementary and backlog registrations make them in supplementary cycles only (`domain/eligibility.py`; Praveen's Q1 is open). The
  minimum attendance is the cycle's `min_attendance_percent`. Inputs with no source (student status, attendance, dues) leave the
  candidate `pending` with `pending_inputs` naming them, so eligibility today comes from a controller's override until the sources are
  connected. A run keeps overrides and candidates that have marks, publishes `candidate.eligibility-determined` only for students whose
  candidacy changed, and an unchanged run writes nothing. Tests: `test_consumers_registration.py`, `test_domain_eligibility.py`,
  `test_api_candidates.py`.
- `getMyExamSchedule` and the Student widget `examinations.upcoming-assessments` (issue #325): `GET /me/exam-schedule`
  (`application/my_schedule.py`, key `examinations:session:read-own`) lists the scheduled, not yet ended sessions of the
  papers the caller is a candidate for, by start time, from `date_from` (default today). Exam sessions only (PRD Q6). A
  student is their candidacies, matched on the caller's user id until a sign-in account can be mapped to a person
  (`student_id` is the `person_id`); nothing creates candidates yet, so every schedule is empty until the registration slice.
  `hall_ticket_status` is null (hall tickets are not built). The widget shows the date, hours, course, venue and eligibility
  with loading, empty ("No upcoming exams."), error, permission and "not available yet" states. The 16 dashboard journeys
  that listed the widget without texts now carry them. Backend tests in `test_api_my_exam_schedule.py`, 17 frontend tests.
- Evaluator and moderator separation (issue #325, decision D5): one person does not evaluate and moderate the same paper,
  in either order. `assignExamDuty` answers 409 `duty_separation` when the staff member already holds the other of the two
  duties on the paper (a cancelled duty no longer counts); `enterMarks`, `submitMarks` and `moderateMarks` answer the same
  409 to a person who holds the conflicting duty already, even with an organisation-wide key. Other papers, other people and
  invigilation are untouched. Tests in `test_api_duty_separation.py`; three duty tests that assigned both duties to one person
  now use two.
- Faculty see only their papers (issue #325, decision D6): new key `examinations:paper:read-assigned`, which
  `listExamPapers` and `getExamPaper` now require (the contract's `x-permission`). `examinations:paper:read` widens it to the
  organisation's papers. The faculty role holds only the assigned key, so a faculty member lists the papers they hold a duty
  for (evaluation or moderation of the paper, invigilation of a session it is written in) and is refused (403) any other;
  the controller, department head and viewer keep every paper. Both operations now declare a 403. Tests in
  `test_api_paper_scope.py`.
- `openMarksEntry` (issue #325, decision D3): `POST /papers/{exam_paper_id}/marks-entry` moves a `scheduled` paper to
  `marks_entry`, for a caller with `examinations:paper:manage` (the controller). Explicit: a finished session moves nothing
  by itself. It reuses `plan_status_change`, writes one `exam_paper.marks_entry_opened` audit entry, answers the paper as it
  is when it is already in `marks_entry` (a repeat audits nothing), 409 `invalid_status_transition` from any other status and
  409 `cycle_results_published` when the cycle has published its results. Contract operation and tests added
  (`test_api_marks_entry.py`). Until now the marks operations could only be reached on papers set in that status by hand.
- Marks operations (issue #325): `listMarks`, `enterMarks`, `submitMarks`, `moderateMarks` and `lockMarks` (`application/marks.py`, `domain/marks.py`), and migration `ex_0006` with `examinations_mark_entry` (PRD data model: `candidate_id` with a foreign key to `candidate`, `marks_obtained`, `absent`, `entered_by`, `entered_at`, `moderation_delta`, `moderation_reason`, `moderated_by`, `status`; `UNIQUE (candidate_id)`; `organisation_id` and the forced `tenant_isolation` policy as on every table). A paper's marks are those of its `eligible` candidates: entering needs the paper in `marks_entry`, submitting moves it to `moderation` once every eligible candidate has marks or an absence, moderating adjusts the original marks by a uniform or per-candidate delta with a reason (the originals are kept, the result stays within 0 and `max_marks`) and locking moves it to `locked`. A lost race for a candidate's first entry is a 409 `marks_conflict`, and entering, submitting, moderating and locking lock the paper row (`FOR UPDATE`) so a submit that races an entry waits for it. Scope: `marks:*-all` keys act on any paper, the `*-assigned` keys on papers the caller holds a live evaluation (enter, submit, read) or moderation (moderate, read) duty for; the `*-department` keys grant nothing alone (PRD Q13). Every state change is audited; the contract declares no marks event, so none is published. The API serves 33 of 51 operations. **Not built or not decided (docs/reviewer-decisions.md, section 15):** nothing creates candidates yet, so a paper has none; no operation moves a paper into `marks_entry`; the department head's own scope; handling of a candidate who stops being eligible after marks were entered.
- Candidate table (issue #325), schema only: migration `ex_0005` adds `examinations_candidate` (PRD 5.6) with its model. Columns follow the contract's `Candidate` schema and the PRD data model: `eligibility_reasons` (NOT NULL, no default), `eligibility_status` (no default), `overridden_by`, a nullable `override_reason` (500 characters, as the module's other reasons) and `determined_at`. `student_id` carries the canonical `person_id` (decided on issue #325) and is an external id; no foreign key leaves the module (foreign keys to `exam_cycle` and `exam_paper` only). `UNIQUE (organisation_id, exam_paper_id, student_id)` (`uq_examinations_candidate_paper_student`) implements the PRD rule "one per (exam paper, student)" within an organisation: `organisation_id` is part of the key, and nothing yet ties a candidate's organisation to its paper's, so future candidate-creation logic must set the candidate's organisation from the paper. `organisation_id` is NOT NULL on this table only, because a NULL in a unique key lets duplicates through on Postgres and SQLite. The table has the `tenant_isolation` policy on Postgres. Nothing writes or reads it: no registration consumers, candidate creation, `listCandidates`, eligibility or override, no event, permission, route or contract change. `pending_inputs` is deferred to the eligibility work; no registration id or type is stored. Supplementary and backlog behaviour waits for Praveen's confirmation (docs/reviewer-decisions.md, section 14). Marks are a separate later change.
- Paper offering fields (issue #325): an exam paper's `course_code`, `course_title` and `department_id` (the contract's optional, read-only strings) are now served from `offering_ref` in `listExamPapers`, `createExamPapers`, `getExamPaper` and `updateExamPaper`, with one batched, organisation-scoped read per response. A field is present only when the read model holds a value and is omitted otherwise (an offering with no row, a row only a status change created, or an offering without a department), as an untitled paper omits `title`; nothing is made up. All other paper fields, `candidate_count` (still not served), the department filter and the duty body are unchanged. No migration, contract or enablement change. **Limits:** an offering created before the consumers shipped may have no row until a backfill (owner and mechanism not confirmed with Praveen or Faizan), and later offering changes are not reflected because `offering.updated` is not consumed (docs/reviewer-decisions.md, section 13).
- Offering read model consumers (issue #325), registered under `eos.event_consumers` and listed in `module.yaml`:
  academic-management `offering.created` fills `offering_ref` (course, period, code, title, credits, department from the
  event's snapshot) and `offering.status-changed` sets its `status`. Migration `ex_0004` adds `processed_event` (with
  `organisation_id` and the forced `tenant_isolation` policy), makes the creation-event columns of `offering_ref`
  nullable and adds `status` and `status_as_of`, because an event can arrive before its creation. Idempotent on the
  envelope id, in the handler's own transaction, in the event's organisation only. `offering.updated` and `course.*`
  are not consumed: they carry no new values (docs/reviewer-decisions.md, section 13). No route, contract or enablement
  change; the duty body already reads `course_code` and the paper department filter already reads `department_id`
  from this table, so they now return data for offerings whose events have been delivered.
- Faculty dashboard widget `examinations.exam-duties` (frontend, issue #325): the caller's upcoming exam duties from
  `GET /me/duties` (permission `examinations:duty:read-own`) with loading, empty, error and "not available" states, as
  the Examination Staff widgets. Typed client function `listMyDuties` and `ExamDuty` types from the contract; only fields
  the contract defines are shown. The endpoint is served by the exam duty APIs (listMyDuties, below), so the widget shows data.
- Exam duty APIs (issue #325): listExamDuties, assignExamDuty, cancelExamDuty and listMyDuties, with an audit entry per
  change and the two contracted events `examinations.duty.assigned` and `.cancelled`. Assigning needs a scheduled
  session or a paper, in a cycle up to `evaluation`; invigilation cannot overlap (back-to-back is fine, a cancelled session
  never counts); a live duplicate is a 409, backed by migration `ex_0003` (two partial unique indexes, assigned and
  completed duties only). `duty:read-all` lists the organisation's duties and `duty:read-department` alone gets none until
  the caller's department is known. `staff_id` is stored without an identity lookup. Recorded in
  `docs/reviewer-decisions.md` section 12.
- Paper and session APIs (issue #325): listExamPapers, createExamPapers, getExamPaper, updateExamPaper, listExamSessions,
  scheduleExamSession, getExamSession, rescheduleExamSession and cancelExamSession, with an audit entry per change and the
  three contracted events `examinations.exam-session.scheduled`, `.rescheduled` and `.cancelled` (papers publish none).
  Scheduling moves the papers to `scheduled`; cancelling returns them to `draft` and frees them, and is allowed while
  the cycle is draft, scheduled or in progress. Migration `ex_0002` adds the nullable `title` of a paper, which
  `updateExamPaper` stores and returns. Not enforced, and recorded in `docs/reviewer-decisions.md` section 11: the
  session-within-cycle rule (no organisation time zone) and candidate clashes.
- Enabled in `apps/backend/config/modules.enabled.yaml` (mounted at `/api/v1/examinations` behind the entitlement gate,
  next to its entry in `apps/frontend/config/modules.enabled.yaml`), so the 15 configuration and exam-cycle operations
  are served and the widgets stop answering 404 for them. Added `test_api_permissions.py`: every route is refused with 403
  for a caller without its key (checked against the roles' real grants) and 401 without a token.
- Configuration and exam-cycle APIs (issue #325): the 15 operations for grading schemes (list, create, get, replace,
  set default), assessment schemes (list, create, get, replace a draft, activate) and exam cycles (list, create, get,
  update, change status), with the router, the use cases, organisation-scoped queries, an audit entry per change and the
  two contracted events (`examinations.exam-cycle.created`, `.closed`); grading- and assessment-scheme changes publish
  none. Fixed `ExaminationsError` failing when a domain error carried a `status` detail (cycle_not_configurable). No
  migration: the foundation schema is unchanged. Contract gaps and deferrals: `docs/reviewer-decisions.md` section 10.
- Backend foundation (issue #325): domain rules for exam cycles (the lifecycle of PRD section 6), grading and assessment
  schemes (weightages add up to 100 on activation, activating supersedes the previous active scheme), papers (one per
  component and cycle, marks pipeline), sessions (within the cycle's dates, a paper in one session, reschedule and cancel)
  and duties (a session or a paper, no overlapping invigilation). Persistence: 11 `examinations_` tables with
  `organisation_id` on every one, `ex_0001` with the forced `tenant_isolation` policy, organisation-scoped repository,
  the 43 permission keys and token authentication guard. The database holds one default grading scheme per organisation,
  one active assessment scheme per offering, one paper per component and cycle, a paper in one session, and the duty
  target rule. No routes, candidates, hall tickets, marks, results or consumers yet; they wait on the decisions in
  `docs/reviewer-decisions.md`. Dropped the phantom `eos-sdk` dependency so a real install works.
- Examination Staff dashboard widgets (frontend): examinations.schedule, examinations.hall-tickets-issued, examinations.results-pending.
- PRD: attendance for eligibility comes from timetable-attendance's bulk read (owner decision C7,
  PR #183); the attendance-event consumption row is removed. Where the minimum lives stays open (Q5).
- PRD (`docs/prd.md`) and contracts for exam cycles, assessment and grading schemes, papers,
  sessions, candidates and eligibility, hall tickets, exam duties, mark entry, moderation,
  results and examination reports, with endpoints for the schedule, hall-tickets-issued,
  results-pending, exam-duties, upcoming-assessments and results-summary widgets. Published
  events proposed pending consumer confirmation; consumed events pending owner confirmation.
- Module scaffolded.
