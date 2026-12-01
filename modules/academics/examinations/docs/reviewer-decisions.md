# examinations: decisions, proposals and open questions

Issue #325 · Module owner: Shivani (@shivanisinghrooman-09)

This page records what the team has decided about examinations, what has only been proposed, and what
is still open, with the evidence for each. It supports [prd.md](prd.md), which states the requirements.

- **Confirmed** means the people who own the question agreed in a recorded comment or a merged contract.
- **Proposed** means someone suggested it and the person who must confirm it has not.
- **Open** means no record of an answer was found in the sources inspected.
- Times are UTC. A comment link looks like `https://github.com/rooman-itsd/Education_OS/pull/<n>#issuecomment-<id>`.

Nothing below is decided by being written here. The staff and instructor identifiers (the student identifier is decided, see section 14), department
authorisation, the minimum attendance, supplementary and backlog candidacy, result approval, and the
transcript and regulatory reporting requirements are **not** resolved by this page.

## 1. Contract availability is not implementation availability

A merged contract means the endpoint or event is defined. It does not mean any code serves or consumes it.

| Item | Contract | Implementation |
|---|---|---|
| examinations API (51 operations) and events (13) | merged (PR #183); the contracts lack 401/403 responses and `x-permission-any` (9 of 51 operations declare a 403, none declares a 401, and 9 permission keys appear in no `x-permission`) | **partly implemented**: backend foundation (PR #462) and 28 operations (grading schemes, assessment schemes, exam cycles, papers, sessions, duties); the other 23 operations are not implemented. Migrations `ex_0001` to `ex_0003` and tests exist |
| examinations widgets `schedule`, `hall-tickets-issued`, `results-pending` | declared in the contract | UI merged (PR #216); their endpoints are not served, so they show "not available" |
| examinations widget `exam-duties` | declared in the contract | UI built (frontend only); `GET /me/duties` is served by the exam duty APIs (section 12) |
| examinations widgets `upcoming-assessments`, `results-summary` | declared in the contract | **not built** |
| timetable-attendance `POST /reports/attendance-eligibility` | merged | **not implemented** (the timetable-attendance backend has timetables only) |
| fees-accounts `GET /dues` and key `fees-accounts:dues:read` | merged (PR #243) | served by the fees-accounts backend; **not called** from examinations |
| academic-management events (`term.*`, `course.*`, `offering.*`, `faculty-assignment.*`, `curriculum.published`) | merged (PR #168) | published by academic-management; **not consumed** by examinations (`consumes_events: []`) |
| enrolment-registration `course-registration.confirmed` / `.withdrawn` | merged | published; **not consumed** by examinations |
| student-information student-status event or API | not defined | none |

## 2. Q1 to Q13

| # | Question | State | Evidence | Next step and owner |
|---|---|---|---|---|
| Q1 | Is candidacy derived entirely from registration? Who registers supplementary and backlog candidates? | **Open** | No record found in the sources inspected. `course-registration.confirmed` carries a string `registration_type`; the contract does not say whether it covers supplementary or backlog registration. | Praveen |
| Q2 | What is `student_id`? Where do status and display name come from? | **Decided for `student_id`** (section 14); the status-to-eligibility mapping is pending Praveen | **Decided:** the architecture decision recorded on #325 ([comment 6852967916](https://github.com/rooman-itsd/Education_OS/issues/325#issuecomment-6852967916)) establishes `person_id` as the canonical student identifier across module boundaries; the contract's `student_id` field keeps its name and holds that `person_id`. The earlier record follows as history. Praveen proposed `student_id = person_id` from the enrolment events and asked for Faizan's confirmation ([PR #459, 2026-11-03T07:45Z](https://github.com/rooman-itsd/Education_OS/pull/459#issuecomment-6598201117)). Shivani's comment on PR #168 ([2026-10-10T15:53Z](https://github.com/rooman-itsd/Education_OS/pull/168#issuecomment-6099354051)) makes the canonical identifier for staff and person references, including instructors, pending Faizan's confirmation; `student_id` stays under C1, which that comment records as still open. Same question: timetable-attendance Q3, LMS LQ6. When that evidence was collected no answer from Faizan had been found; the decision above was recorded afterwards. | Status-to-eligibility mapping: Praveen |
| Q3 | Exam venues: free text or facility-booking resources? | **Open** | No record found in the sources inspected. The contract currently uses a free-text `venue_label`; that is not a confirmed decision. | Ashritha |
| Q4 | Can dues withhold eligibility or hall tickets? How are dues read? Who raises the invoice? | **Confirmed in principle by both owners; contract merged; response shape not confirmed by Examinations** | Gokula suggested events ([2026-10-13T06:34Z](https://github.com/rooman-itsd/Education_OS/pull/183#issuecomment-6139782495)); Shivani chose a synchronous `GET /dues` read at the cut-off, with examinations deciding through `check_dues` ([06:45Z](https://github.com/rooman-itsd/Education_OS/pull/183#issuecomment-6139932633)); Gokula agreed ([07:12Z](https://github.com/rooman-itsd/Education_OS/pull/183#issuecomment-6140320875)). Both recorded it as a "proposed decision": Shivani asked for it to be recorded "as the proposed decision, subject to agreement on the endpoint contract and ownership", and Gokula answered "Agreed, recorded as the proposed decision." Contract merged in [PR #243](https://github.com/rooman-itsd/Education_OS/pull/243) (2026-10-23T06:46Z, Faizan approved 06:38Z). | Follow-ups below |
| Q5 | Attendance for eligibility, and the minimum | **Partly decided** | The API part is confirmed: owner decision C7 ([Shivani, 2026-10-10T15:18Z](https://github.com/rooman-itsd/Education_OS/pull/183#issuecomment-6099000605)) and Praveen ([PR #459, 2026-11-03T07:45Z](https://github.com/rooman-itsd/Education_OS/pull/459#issuecomment-6598201117)): bulk read, excused classes excluded from the denominator, no threshold in the API. Where the minimum lives (owner decision C11) is unresolved. | Shivani (timetable-attendance), Akshata |
| Q6 | Does `upcoming-assessments` include LMS items? | **Confirmed** | Tejaswini: exam sessions only; a separate LMS widget would be needed for deadlines, which are not needed for Wave A and could be considered later; her comment does not address the first release beyond Wave A ([PR #175, 2026-10-13T07:06Z](https://github.com/rooman-itsd/Education_OS/pull/175#issuecomment-6140236257), answering [Shivani's question, 06:57Z](https://github.com/rooman-itsd/Education_OS/pull/175#issuecomment-6140101880)). Endpoint and key: [Shivani, 2026-10-10T15:03Z](https://github.com/rooman-itsd/Education_OS/pull/175#issuecomment-6098857599) and [15:04Z](https://github.com/rooman-itsd/Education_OS/pull/175#issuecomment-6098869576). | none |
| Q7 | Transcripts and certificates | **Open** | No record found in the sources inspected. | Praveen, Himanshu, Faizan |
| Q8 | Academic identifier names | **Confirmed** (names); **proposed** (person field) | Owner decision C5 ([Shivani, 2026-10-10T15:18Z](https://github.com/rooman-itsd/Education_OS/pull/183#issuecomment-6099000605)): `academic_period_id`, `course_offering_id`, `instructor_assignment_id`. The merged event payloads use them. Renaming the person on an assignment from `faculty_id` to `instructor_id` was proposed ([PR #168, 2026-10-10T15:53Z](https://github.com/rooman-itsd/Education_OS/pull/168#issuecomment-6099354051)), blocked on Faizan; merged events still say `faculty_id`. | Faizan (rename) |
| Q9 | Does LMS feed the continuous component? | **Confirmed** (Week 1) | Owner decision C9 ([Shivani, 2026-10-10T15:18Z](https://github.com/rooman-itsd/Education_OS/pull/183#issuecomment-6099000605)): no; exam marks are entered here; revisited later. | none |
| Q10 | Result approval: `platform/workflow` or this module's state machine? | **Open** | No record found in the sources inspected. The PRD does not use `platform/workflow` until this is decided. | Himanshu, Faizan |
| Q11 | Duty remuneration through hr-payroll? | **Confirmed** (v1); **proposed** (staff id) | v1: hr-payroll does not consume `examinations.duty.*`; pay is a manual payslip line (Gokula [2026-10-13T06:34Z](https://github.com/rooman-itsd/Education_OS/pull/183#issuecomment-6139782495); Shivani [06:45Z](https://github.com/rooman-itsd/Education_OS/pull/183#issuecomment-6139932633); Gokula [07:12Z](https://github.com/rooman-itsd/Education_OS/pull/183#issuecomment-6140320875)). Shivani said `staff_id` is the identity user id, pending Faizan's confirmation of the canonical identifier. | Faizan (identifier) |
| Q12 | Result fields for reporting, regulatory reports, NAD and DigiLocker | **Open** | No record found in the sources inspected. | Himanshu, Madhumita |
| Q13 | How is the caller's department known? | **Open** | No record found in the sources inspected of an answer from Faizan. Praveen's statement on PR #459 that the `*-department` keys grant nothing until Faizan answers (his Q9) applies to timetable-attendance's keys, not directly to examinations. The same question is timetable-attendance Q9. | Faizan |

## 3. Confirmed decisions

| Decision | Author and time | Evidence |
|---|---|---|
| Dues are read synchronously through `GET /dues` at the cut-off; examinations decides through `check_dues`; fees-accounts raises the invoice with source `{examinations, exam_cycle_id}`; key `fees-accounts:dues:read` (confirmed in principle by both owners; contract merged; response shape not confirmed by Examinations) | Gokula, Shivani; 2026-10-13 | PR #183 comments 6139782495, 6139932633, 6140320875 |
| Attendance for eligibility comes from `POST /reports/attendance-eligibility`; excused classes are excluded; the API applies no threshold | Shivani 2026-10-10T15:18Z; Praveen 2026-11-03T07:45Z | PR #183 comment 6099000605; PR #459 comment 6598201117 |
| `upcoming-assessments` shows exam sessions only; LMS deadlines would be a separate widget, not needed for Wave A and possibly considered later | Tejaswini, 2026-10-13T07:06Z | PR #175 comment 6140236257 |
| Academic identifier names (C5) | Shivani, 2026-10-10T15:18Z | PR #183 comment 6099000605 |
| LMS coursework grades do not feed `continuous` in Week 1 (C9) | Shivani, 2026-10-10T15:18Z | PR #183 comment 6099000605 |
| No hr-payroll consumption of `duty.*` in v1; manual payslip lines | Gokula, Shivani; 2026-10-13 | PR #183 comments 6139782495, 6139932633, 6140320875 |

## 4. Proposed decisions (not confirmed)

| Proposal | Proposed by | Needs | Evidence |
|---|---|---|---|
| `student_id = person_id` from the enrolment events | Praveen, 2026-11-03T07:45Z | No longer pending: decided on #325 ([comment 6852967916](https://github.com/rooman-itsd/Education_OS/issues/325#issuecomment-6852967916), section 14) | PR #459 comment 6598201117 |
| Rename the assignment person field `faculty_id` to `instructor_id` in all three academic modules | Shivani, 2026-10-10T15:53Z | Faizan | PR #168 comment 6099354051 |
| `staff_id` is the identity user id (platform-wide staff identifier) | Shivani, 2026-10-13T06:45Z | Faizan | PR #183 comment 6139932633 |
| The minimum attendance is set per exam cycle (`min_attendance_percent`) | the PRD | Shivani, Akshata | PRD Q5 |

## 5. Unresolved decisions and owners

| Decision | Owner |
|---|---|
| Student status and display name (Q2). `student_id` itself is decided (section 14); the status-to-eligibility mapping is pending | Praveen |
| Canonical staff identifier and the `faculty_id` / `instructor_id` rename (Q8, Q11) | Faizan |
| Department authorisation (Q13) | Faizan |
| Where the minimum attendance lives (Q5; owner decision C11) | Shivani, Akshata |
| Supplementary and backlog candidacy, and what `registration_type` means (Q1) | Praveen |
| Result approval workflow (Q10) | Himanshu, Faizan |
| Transcripts and certificates (Q7) | Praveen, Himanshu, Faizan |
| Result fields for reporting, regulatory reports, NAD, DigiLocker (Q12) | Himanshu, Madhumita |
| Exam venues (Q3) | Ashritha |
| How `course.updated` and `offering.updated` are applied (section 7) | Shivani, with Faizan for the architecture |
| Event envelope `version` (R-1): the outbox now has a `version` column; no record found in the sources inspected that R-1 is closed or how this contract changes | Faizan |
| Whether the merged `GET /dues` fits examinations (Gokula asked on PR #243; no record found in the sources inspected of a reply from Shivani) | Shivani |
| The 401 and 403 responses, and `x-permission-any` for the widening keys, are missing in the examinations contract (9 of 51 operations declare a 403; none a 401; 9 keys appear in no `x-permission`) | Shivani, with Faizan where other modules use the contract |
| How one module calls another module's API (needed for `GET /dues` and the eligibility read); there is no SDK | Faizan |

Owner decisions C1 to C3, C6, C8, C10 to C16, C22 to C25 are listed as still open in the decision record
([PR #183, 2026-10-10T15:18Z](https://github.com/rooman-itsd/Education_OS/pull/183#issuecomment-6099000605)),
but no record of their text was found in the sources inspected. Only C1 (student identifier) and C11 (where the minimum attendance
lives) can be identified from other comments.

## 6. Related decisions outside Q1 to Q13

| Decision | State | Evidence |
|---|---|---|
| Widget split: Akshata builds `examinations.schedule`, `hall-tickets-issued`, `results-pending`; `enrolment-registration.registered-candidates` stays with enrolment | Confirmed; merged in PR #216 | Akshata [2026-10-09T19:03Z](https://github.com/rooman-itsd/Education_OS/pull/183#issuecomment-6087418067); Shivani [PR #216, 2026-10-13T06:33Z](https://github.com/rooman-itsd/Education_OS/pull/216#issuecomment-6139774842) |
| Assessment Scheme belongs to examinations, not academic-management (CR-1) | Confirmed | Akshata, PR #168 [2026-10-08T18:56Z](https://github.com/rooman-itsd/Education_OS/pull/168#issuecomment-6066920488) and [2026-10-11T15:58Z](https://github.com/rooman-itsd/Education_OS/pull/168#issuecomment-6110869429). Whether academic-management's PRD wording was updated was not verified |
| `offering_ref` keeps `course_id` so `course.updated` can be applied | Confirmed (in the PRD data model) | Akshata, PR #168, 2026-10-08T18:56Z |
| Academic-management event names are authoritative once PR #168 merged; each consumer declares them in its own `consumes_events` in a follow-up PR (C4) | Confirmed; the follow-up is not done | PR #183 comment 6099000605 |
| Keep the event names `term.*` and `faculty-assignment.*` | Confirmed | Shivani, PR #168, 2026-10-10T15:53Z |
| Examinations does not consume `timetable.published` / `.unpublished` | Confirmed | Shivani, [PR #179, 2026-10-10T15:54Z](https://github.com/rooman-itsd/Education_OS/pull/179#issuecomment-6099361776) |
| Student-dashboard endpoints and keys: `GET /me/exam-schedule`, `examinations:session:read-own` | Agreed for examinations; others proposed | Shivani's proposed mapping, PR #175, 2026-10-10T15:03Z and 15:04Z ([6098857599](https://github.com/rooman-itsd/Education_OS/pull/175#issuecomment-6098857599), [6098869576](https://github.com/rooman-itsd/Education_OS/pull/175#issuecomment-6098869576)); Tejaswini's confirmation for the examinations item, 2026-10-13T07:06Z ([6140236257](https://github.com/rooman-itsd/Education_OS/pull/175#issuecomment-6140236257)) |
| `fees-accounts:dues:read` is granted to the profile roles `examination-staff` and `finance-staff` | In the merged contract; Faizan approved the PR | PR #243 |

## 7. Event payload limitation

`academic-management.course.updated` and `academic-management.offering.updated` carry only `changed_fields`
(`{course_id, changed_fields[]}` and `{course_offering_id, changed_fields[]}`). Their payloads do not contain
the updated values.

- A consumer cannot bring `offering_ref` up to date from these payloads alone.
- No decision on whether consumers may read academic-management's API to populate their read models
  was found in the sources inspected. The intended approach for this work is not to call the owner's API.
- Akshata noted the same point on PR #168 (2026-10-08T18:56Z): the consumer "re-reads `GET /offerings/{offering_id}`".

An architectural decision is needed before the full read-model update handlers are written. The options
(an enriched event payload, a read of the owner's API, or accepting stale data) are not chosen here.
The handlers for `offering.created`, `offering.status-changed`, `faculty-assignment.*` and
`course-registration.*` do not depend on this decision. The same limitation affects timetable-attendance.

## 8. Choices and gaps of the backend foundation

Found while building the domain rules and tables. None is decided; each is isolated or applied literally.

| Point | What the code does | Needs |
|---|---|---|
| Whether a grading band's `max_percent` is inclusive (PRD FR-3: bands "cover 0 to 100 without gaps or overlaps") | Validates each band and that the scheme has bands, grades are unique and values lie within 0 to 100. **The coverage rule is not enforced**: a test records that gaps and touching bands are accepted | Shivani, the controller's owner: the boundary convention |
| Which time zone "a session must fall within the cycle dates" is read in (FR-5) | `ensure_within_cycle` takes the zone as an argument; nothing supplies one yet | A source for the organisation's time zone (the same gap exists in timetable-attendance) |
| Cycle status moves other than the next one (PRD section 6 shows a line, and says the controller closes a cycle) | Only the next status is allowed, and `results_published` only by publication. Closing early, skipping and going back are refused | Shivani: whether a cycle may be closed or reopened from other statuses |
| Whether a grading scheme or exam cycle `code` must be unique | No uniqueness rule: the contract declares no 409 for creating a cycle | Shivani |
| What a cycle uses as grading scheme when the request names none and no default exists | `new_cycle` takes the scheme from the caller; the module does not choose one | Shivani |
| The candidate table | **Implemented as a schema** (migration `ex_0005`, section 14): the table exists and nothing creates, reads or serves candidates | Shivani; Praveen reviews |
| `registration_ref`, the registration event consumers and candidate creation | **Built, on the owner's decisions D2 and D7 (issue #325), with Q1 still open:** the pairing of registration types and cycle types is this module's rule (section 16). The decision on recovering historical registration events is still open | Praveen (Q1); Praveen or Faizan (recovery) |
| Eligibility determination and overrides | **No code.** Pending the status-to-eligibility mapping, the attendance threshold ownership and the missing-threshold rule; dues are deferred | Praveen; Akshata and Praveen; the dues provider is not identified |
| Marks | **Implemented** (migration `ex_0006`, the five operations; the choices and gaps are in section 15) | Shivani; Praveen reviews |
| Hall tickets and results | **No tables or code.** They depend on eligibility and, for results, on marks and the approval workflow | Shivani; Praveen; Faizan (approval payload) |
| FR-5's rule that a student may not be a candidate in two overlapping sessions | Not implemented (needs candidates) | As above |
| Department-scoped keys (`*-department`) | No department is read or assumed; `Actor` has no department | Faizan (Q13) |
| `offering_ref` | Was strictly NOT NULL and never written. Written now by the two offering consumers; its creation columns were relaxed in `ex_0004` (section 13) | Section 13, and the architectural decision in section 7 |
| The identity of `staff_id` on duties | Stored as a plain external id (PRD 5.8); no identity lookup or mapping | Faizan (Q11) |

## 10. Choices and gaps of the configuration and exam-cycle APIs

Found while serving the 15 operations of grading schemes, assessment schemes and exam cycles. None is decided; each is
applied literally or left out, and none is worked around.

| Point | What the code does | Needs |
|---|---|---|
| 401 and 403 are not declared (none declares a 401; a 403 only on the three assessment-scheme writes) | The API answers 401 and 403 as `api/deps.py` does. `test_api_contract.py` records the gap and fails when the contract changes | A contract change (Shivani, with Faizan where other modules use the contract) |
| Statuses the API returns that the contract does not declare | 400 for a bad filter value on `listExamCycles` and `listAssessmentSchemes`, and for a bad `status` value on `changeExamCycleStatus`; 400 `unknown_grading_scheme` on `updateExamCycle` (which declares no 422) | A contract change |
| A cycle's grading scheme when the request names none and the organisation has no default | 422 `no_grading_scheme`, nothing is chosen. The task text put this rule on assessment schemes, which take no grading scheme; it is applied where the scheme is chosen, on `createExamCycle` | Shivani, to confirm the reading |
| Whether a cycle `code` is unique | No uniqueness: no constraint, no 409 | Shivani: a uniqueness rule (per period? per organisation?) |
| Grading-band coverage of 0 to 100 | Each band is validated; coverage is not enforced (see section 8) | Shivani: the inclusive-boundary rule |
| Locked marks block replacing an assessment scheme (FR-2) | **Not protected yet.** `ensure_editable` is called with `has_locked_marks=False` inline: no marks tables exist and the request is never trusted for it, so only its superseded check is effective. Only a draft can be replaced, so active and superseded schemes are never changed | Persistence-backed validation, deferred until marks management exists |
| Department scope of `assessment-scheme:write-department` | A holder of `write-department` or `write-all` may write any scheme; no department is read | Faizan (Q13) |
| `department_id` on `AssessmentScheme` (readOnly, cached from the offering) | Not served; it is not required. `offering_ref` is filled by the offering consumers since the consumer slice (section 13), but for offerings whose events were delivered to this module only | Section 13 (backfill and refresh limits) |
| `weightage_percent` is `exclusiveMinimum: 0` in the contract | Enforced by the use case (400); the domain still accepts 0 | None |
| Assessment components are returned ordered by code | There is no position column; the order of the request is not kept | A decision on component order |
| A cycle with published results | `GradingScheme.in_use` is true for a cycle at `results_published` or `closed`; nothing sets `results_published` until publication exists | The results slice |
| Course offerings are not checked | `course_offering_id` and `academic_period_id` are accepted as uuids; the offering read model is filled by the consumer slice (section 13) but is still not consulted by these operations | Not decided: whether to check an offering against it, given the backfill limit in section 13 |

## 11. Choices and gaps of the paper and session APIs

Found while serving listExamPapers, createExamPapers, getExamPaper, updateExamPaper, listExamSessions,
scheduleExamSession, getExamSession, rescheduleExamSession and cancelExamSession. None is decided; each is applied
literally or left out, and none is worked around.

| Point | What the code does | Needs |
|---|---|---|
| FR-5: a session falls within the cycle's dates | **Not enforced.** The domain's `ensure_within_cycle` needs the organisation's time zone, which has no source; guessing UTC would refuse valid local times. A test records that a session outside the cycle is accepted | Shivani, Faizan: where the organisation time zone comes from (the same gap exists in timetable-attendance) |
| FR-5: a student in two overlapping sessions | Not implemented (needs candidates). Two sessions may overlap in time | Q1 (Q2 is decided) |
| `ExamPaper.title` and the `title` field of `updateExamPaper` | **Resolved.** Migration `ex_0002` adds a nullable `title` (String 200) to `examinations_exam_paper`: no new table, no policy change (the `ex_0001` policy covers the column), no backfill, no default. `updateExamPaper` stores and returns it, on a draft paper of a draft or scheduled cycle. The contract types `title` as a non-null string, so an untitled paper omits the field and a title can be replaced but not cleared (blank, null and over 200 characters are 400) | None |
| `course_code`, `course_title`, `department_id` of a paper; `department_id` filter | Served in the paper body when the offering read model has them (section 13): each field is present only when `offering_ref` holds a value, and omitted otherwise (an offering with no row, a row only a status change created, or a missing department), as an untitled paper omits `title`; the contract types them as optional, read-only strings. The `department_id` filter reads `offering_ref`, so it matches only offerings whose `offering.created` was delivered to this module | The backfill and refresh limits in section 13; the architectural decision in section 7 |
| FR-4: the course offering must exist in the local read model | Not checked. When written, the read model was empty, which would have made every create impossible. The offering consumers now fill it (section 13), but only for offerings whose events were delivered to this module, so the check would still reject existing offerings until a backfill is confirmed. An active assessment scheme for the offering is required (422 `scheme_not_active`) | Not decided; depends on the backfill limit in section 13 |
| `ExamPaper.candidate_count` and `ExamSession.candidate_count` | The paper omits it (not required); the session serves 0 | Candidates (Q1; Q2 is decided) |
| `ExamSession.invigilators_assigned` | Counts the session's `assigned` invigilation duties from `examinations_exam_duty`; no operation creates one yet | The duties slice |
| A cancelled session's papers | A paper is in at most one session (unique index), so cancelling removes the links and the session is served with no papers; they are in the audit entry and the event | A decision on keeping a history of a session's papers |
| Papers and sessions in a cycle that is past `scheduled` | Creating and editing papers, scheduling and rescheduling need a draft or scheduled cycle (FR-1, applied literally) | None |
| Cancelling a session | **Resolved.** A scheduled session can be cancelled while its cycle is `draft`, `scheduled` or `in_progress` (an examination under way can lose a sitting); in `evaluation` or later it is refused (409 `cycle_not_cancellable`). The session must still be scheduled (409 `session_not_scheduled`) and a reason is mandatory (400). Audit and the `exam-session.cancelled` event are unchanged. Rescheduling stays limited to a draft or scheduled cycle | None |
| Rescheduling | Only a change of time or venue publishes `exam-session.rescheduled`, as the event is defined; a change of `invigilators_required` alone is audited and publishes nothing | Shivani, if the event should cover it |
| Listing by `date_from` and `date_to` | Days are read in UTC for the same missing time zone; a session is listed when it ends on or after `date_from` and starts on or before `date_to` | The time zone source |
| Contract: statuses the API returns but the contract does not declare | 400 for a bad filter on `listExamPapers` and `listExamSessions`, and for a missing or blank `reason` on `cancelExamSession`. 401 is declared nowhere and 403 on none of these operations | A contract change |
| `createExamPapers` unknown cycle, `scheduleExamSession` unknown cycle or paper | 422 (`unknown_exam_cycle`, `unknown_paper`): the contract's create and schedule declare no 404 | None |
| The request body of `createExamPapers` | The contract names the operation `createExamPapers` (one request, several papers) | None |

## 12. Choices and gaps of the exam duty APIs

Found while serving listExamDuties, assignExamDuty, cancelExamDuty and listMyDuties. The rules below were approved for this
slice (the owner's answers to the audit's questions); the gaps are applied literally or left out, and none is worked around.

| Point | What the code does | Needs |
|---|---|---|
| Assigning: the target | Invigilation needs `exam_session_id`, evaluation and moderation need `exam_paper_id`, exactly one of them (the domain's `Duty`; 400). A session or paper that does not exist for the caller is 422 (`unknown_session`, `unknown_paper`): the contract declares no 404 for assign | None |
| Assigning: cycle status | Allowed while the cycle is `draft`, `scheduled`, `in_progress` or `evaluation`; 409 `cycle_not_open_for_duties` in `results_published` and `closed` | None |
| Assigning: session status | Only a `scheduled` session takes duties; a `cancelled` or `completed` one is 409 `session_not_scheduled` | None |
| Assigning: paper status | Evaluation and moderation ignore the paper's pipeline status | None |
| Over-assignment | More invigilators than `invigilators_required` may be assigned; `invigilators_assigned` can exceed it | None |
| Duplicates | The same staff member, type and target while the earlier duty is `assigned` or `completed` is 409 `duty_exists`. A `cancelled` duty frees the target. Migration `ex_0003` adds two partial unique indexes (one for session duties, one for paper duties, over organisation, staff, type and target, only for those two statuses) so two concurrent requests cannot both win: the loser's integrity error becomes the same 409. The tests cover the index directly and the mapping by bypassing the application check; a true two-thread race is not tested because SQLite serialises writers. `ex_0003` fails on a database that already holds two live duties for one target; none can exist, since nothing wrote duties before this slice | None |
| Overlapping invigilation | 409 `invigilation_overlap` with the clashing session id; back-to-back sessions are allowed; only `assigned` invigilation duties count, and a cancelled session never does | None |
| Session cancellation | Does not cancel its duties (no cascade): they stay `assigned` and visible in `GET /duties`. They are left out of the clash check and of the default `/me/duties`, and are in `/me/duties?include_past=true` | A decision on cascading, if wanted |
| Cancelling a duty | Needs a reason and an `assigned` duty (409 `duty_not_assigned` otherwise); works in any cycle status. A foreign or unknown id is 404 | None |
| `staff_id` | **Stored as given, with no identity lookup.** Nothing checks that the user exists or belongs to the organisation: a made-up or foreign uuid is accepted, and `/me/duties` matches it to the token's user id. The identity SDK does not exist | Faizan (Q11), when the identity SDK ships |
| Department scope of `listExamDuties` (Q13) | A holder of `duty:read-all` sees every duty of the organisation. `duty:read-department` alone gets an empty list (`{"items": [], "total": 0}`), not a 403, because the caller's department is unknown. The filters are checked first, so a bad one is still a 400 | Faizan (Q13) |
| Fields of `ExamDuty` | `starts_at`, `ends_at` and `venue_label` are the session's, for invigilation, and null for evaluation and moderation. `course_code` is read from the offering read model for evaluation and moderation, and is null while it has no row (it is not filled yet). `department_id` is not part of the contract and is not served | The consumer slice |
| `GET /me/duties` | The caller's `assigned` duties only. Default: invigilation duties whose session is scheduled and has not ended, plus every paper duty (no date). `include_past=true`: every assigned duty, including past and cancelled sessions'. Ordered by session start, the undated after them in the order assigned. The response is `{items}` with no total, as the contract says | None |
| `GET /duties` order | Newest first; the contract gives none | None |
| Roles | Unchanged: the controller holds `read-all`, `read-department` and `assign` but not `read-own` (so it gets 403 on `/me/duties`); the department head holds `read-department` (an empty list); faculty hold `read-own` (403 on `GET /duties`); student and viewer hold none | None |
| Contract: undeclared statuses | 400 for a bad filter on `listExamDuties`, for a missing or blank `reason` on `cancelExamDuty` and for a bad `include_past` on `listMyDuties`; `listMyDuties` declares only 200. No 401, and no 403 on these operations. `test_api_contract.py` records them | A contract change |

## 13. Choices and gaps of the offering consumers

`application/consumers.py` consumes academic-management's `offering.created` and `offering.status-changed` into
`offering_ref`, using only fields the merged contract defines (`course_offering_id`, `course_id`, `academic_period_id`,
`course_code`, `course_title`, `credits`, `department_id`; `to_status`). It follows timetable-attendance's consumers
(idempotent on the envelope id in `processed_event`, organisation-checked, one transaction with the read-model write).

| Choice | Why |
|---|---|
| `ex_0004` relaxes the creation columns of `offering_ref` and adds `status`, `status_as_of` | Events arrive unordered: a status change can arrive first and leaves a partial row, completed by the creation. `offering.created` carries no status, so `status` is NULL until a status event arrives |
| A malformed event raises `ValueError` and writes nothing, marker included | The relay retries and then dead-letters; an event is never half applied |
| A second `offering.created` for a known offering changes nothing | A creation does not overwrite what a later event set |
| `department_id` may be absent in the event and is then stored as NULL | The contract lists it, but a missing value is not a reason to drop the whole offering |

**Ordering key.** A status is ordered by the event envelope's `occurred_at` (`status_as_of`), not by the payload's
`changed_at`. This follows the event-bus contract and timetable-attendance's consumers. The two instants are normally
close, but `changed_at` is the publisher's business time and is not read at all.

**Integration limitations (not resolved by this slice).**
1. **Existing offerings may not be populated.** The read model is filled only by events delivered to this module after
   it consumes them. An offering created in academic-management before that has no row, and so no `course_code`,
   `department_id` or status here. Repository evidence on replay is limited: the event bus documents replay only for
   dead-lettered events, re-running only the modules that failed (`platform/event-bus/README.md`,
   `docs/outbox-relay.md`), and proposes 30-day retention of published rows. No mechanism was found that delivers
   already-published events to a module that was not consuming them, and none is assumed. Whether a backfill
   (for example reading academic-management's API once, or a replay) is available is **not confirmed**.
2. **`offering.updated` is not consumed.** It carries only `changed_fields`, and no decision allows reading the owner's
   API (section 7).
3. **No deletion event exists** for an offering, so none is handled.
4. **Offering changes after creation therefore leave the read model stale:** a changed code, title, credits or
   department is not applied, and `course.*` events are not consumed either.
5. A row created only by a status change (its creation never delivered) stays partial: `academic_period_id` is NULL
   and the offering is *unknown*. A reader must treat such a row as not known.

**Served from this table:** the paper's `course_code`, `course_title` and `department_id` (one batched, organisation-scoped read per response; a field is omitted when the read model has no value), the duty body's `course_code`, and the paper `department_id` filter. Because of the limits above, a paper of an offering with no row omits the fields, and a paper of an offering that changed after its creation shows the values of its creation. No value is made up; the backfill and refresh owner (Praveen or Faizan) is not confirmed.

| Open point | Owner | Effect |
|---|---|---|
| Backfill or replay of offerings that existed before the consumers: whether it is possible, who owns it and how | Praveen, Faizan (not confirmed) | Existing offerings stay unpopulated until it is decided |
| How an offering's later changes reach `offering_ref` (re-read the API, or an event with values) | Praveen, Faizan | Until decided, a changed code, title, credits or department after creation is not reflected |

## 14. Decisions recorded on 13 November 2026 (issue #325 closure and candidate-table planning)

Recorded by the module owner (Shivani) from the closure-planning review of #325 (rows 1 to 9) and the candidate-table schema review
(rows 10 to 12). Row 10 restates the decision already recorded on #325 and settles Q2 for `student_id`. Apart from that, this section
resolves none of the questions above: a row marked pending stays pending until its owner answers in a recorded comment, and no
default is assumed for it. The architecture direction posted on #325 ([comment 6852967916](https://github.com/rooman-itsd/Education_OS/issues/325#issuecomment-6852967916))
is the context; this section does not replace it.

| # | Topic | Label | Record |
|---|---|---|---|
| 1 | Examination candidate qualification | **Confirmed decision** (the rule); **pending external confirmation** (its details) | Candidacy is qualified by a configurable registration-type rule. The exact registration-type values, where the rule is configured and how candidates are created are pending Praveen's confirmation (Q1) |
| 2 | Supplementary and backlog candidates | **Pending external confirmation** | Praveen's explicit confirmation of the registration types and the candidate-creation rules (Q1) |
| 3 | Student status and eligibility | **Pending external confirmation** | Praveen's explicit mapping from student status to eligibility |
| 4 | Ownership of the organisation, programme and course attendance thresholds | **Pending external confirmation** | Unresolved until Akshata and Praveen confirm (Q5) |
| 5 | Missing attendance threshold | **Pending external confirmation** | The responsible owner's rule. No default is assumed |
| 6 | Dues | **Deferred** | The integration waits until the authoritative provider and data source are identified. This does not change the Q4 record above, whose response shape Examinations has not confirmed |
| 7 | Result approval | **Confirmed decision** (use the platform workflow); **pending external confirmation** (the details) | The request, the approval chain and the event payload are pending Faizan's confirmation. The Q10 row above stays open until he confirms |
| 8 | Scheduled-class organisation timezone | **Pending external confirmation** | Faizan or the platform team confirms the authoritative timezone source. It concerns timetable-attendance's `generateScheduledClasses` |
| 9 | Marks implementation sequence | **Approved implementation sequence** | First a separate PR that creates only the candidate table (schema only). After it is reviewed and merged, a separate PR implements the marks operations |
| 10 | Student identifier | **Confirmed decision** (recorded on #325, [comment 6852967916](https://github.com/rooman-itsd/Education_OS/issues/325#issuecomment-6852967916)) | `person_id` is the canonical student identifier across module boundaries. The contract's `student_id` field keeps its name and holds that `person_id`; Examinations adds no separate student mapping. This restates the existing record and adds nothing to it |
| 11 | Candidate table schema | **Approved implementation decision**; the schema is **implemented** (migration `ex_0005`, schema only) | Column names follow the contract's `Candidate` schema: `eligibility_reasons` and `overridden_by`. `UNIQUE (organisation_id, exam_paper_id, student_id)` is added; it implements the PRD rule "One per (exam paper, student)" (section 5.6) within an organisation: `organisation_id` is part of the key, and nothing yet ties a candidate's organisation to its paper's organisation, so future candidate-creation logic must set the candidate's organisation from the paper. It is a schema decision, not a ruling on supplementary or backlog candidacy. `eligibility_reasons` is NOT NULL with no database default. `override_reason` is nullable and uses `String(500)`. `organisation_id` is NOT NULL on this table only, so the unique key cannot be bypassed by a NULL organisation. `student_id` carries the canonical `person_id` and keeps its contract name. `pending_inputs` is deferred to the eligibility workstream. No registration id or type is stored. Not implemented: registration consumers, candidate creation, `listCandidates`, eligibility and overrides; the Marks operations are a separate later change |
| 12 | Supplementary and backlog behaviour behind that constraint | **Pending external confirmation** | Praveen confirms, before any candidate-creation logic is written, whether supplementary and backlog attempts are always papers of a separate cycle or can sit a regular cycle's paper, whether one candidacy per (paper, student) always holds, and whether a candidate records the registration that created it (Q1) |

## 15. Choices and gaps of the marks operations

`application/marks.py` and `domain/marks.py` serve `listMarks`, `enterMarks`, `submitMarks`, `moderateMarks` and `lockMarks` over
`examinations_mark_entry` (migration `ex_0006`). They apply the rules of PRD FR-10 to FR-12 and the contract, and do not invent others.
Where the sources are silent the code does the smallest literal thing and the point is listed here.

| Point | What the code does | Needs |
|---|---|---|
| Where a paper's candidates come from | The rows of `examinations_candidate` with `eligibility_status = 'eligible'`. Nothing creates candidates yet, so a paper has none: the listing is empty, and submitting or locking such a paper is allowed (no eligible candidate lacks marks) | The registration and eligibility slice (Praveen: registration types, status mapping) |
| How a paper reaches `marks_entry` | **Decided (D3, Shivani, issue #325): an explicit controller operation, `openMarksEntry` (`POST /papers/{id}/marks-entry`, key `examinations:paper:manage`), from `scheduled` only; a paper already in `marks_entry` is returned unchanged; a paper of a cycle with published results answers 409.** The PRD section 6 rule that a finished session moves its papers automatically is **not** built, by that decision. `updateExamPaper` still cannot change a status | A decision on the mechanism (a scheduler job as in timetable-attendance's FR-11, or another), which also needs an organisation time zone: Faizan (scheduler, time zone), Shivani |
| Whether the generic paper `PATCH` can bypass the marks rules | It cannot: `UPDATE_PAPER_FIELDS` is the title and the duration, and only a draft paper is edited. A paper's status changes only through scheduling and cancelling a session, and now through submitting and locking marks, one step at a time (`plan_status_change`) | none |
| Department scope | The `*-department` keys grant nothing on their own, because the caller's department is unknown (PRD Q13). The department head's role holds `marks:moderate-assigned`, so a head moderates a paper only with a `moderation` duty for it; the PRD's "department head for the department's papers" is not built | Q13: Faizan |
| Scope by duty | `marks:read-assigned` reads a paper with a live (assigned or completed) evaluation or moderation duty; `marks:enter-assigned` enters and submits with an evaluation duty; `marks:moderate-assigned` moderates with a moderation duty. The `*-all` keys of read and enter need no duty. The controller's role holds no moderate key, so it moderates only through a duty. A caller without the scope gets 403, not an empty list | none |
| What "after moderation" means for locking | There is no "moderation completed" flag in the schema or the contract. `lockMarks` needs the paper in `moderation` (reached by submitting) and complete marks; a paper can be locked without any adjustment having been applied | Praveen to confirm whether locking needs an applied moderation or a moderator's sign-off |
| A candidate who stops being eligible after marks were entered | The listing and the completeness checks look at eligible candidates only; the existing mark entry is kept, never deleted | Praveen: how pending or ineligible candidates are handled beyond FR-10's "only eligible candidates can have marks" |
| Moderation arithmetic | A delta is added to the original marks and replaces an earlier delta of the same candidate, it is not accumulated. A uniform delta applies to every eligible candidate with marks and skips absent ones; an adjustment for an absent or unmarked candidate is refused (422). The result must stay within 0 and `max_marks` or nothing is applied (422) | Praveen to confirm replace versus accumulate |
| Ranges and precision | Marks below 0 or above `max_marks` are 422 (the contract's "marks out of range"). A value with more than two decimal places is refused (400), because the column holds two and nothing is rounded silently | none |
| Entering the same marks again | An entry that changes nothing writes nothing: no new audit entry, no new `entered_at` | none |
| Locked marks and assessment schemes (section 11 row) | Unchanged: `replaceAssessmentScheme` still passes `has_locked_marks=False`. Only a draft scheme can be replaced and a draft has no papers, so a locked paper cannot be reached through it today | A reviewer to confirm that no further guard is needed |
| Events | The contract declares no marks event, so none is published; a change is audited (`mark_entry.entered`, `mark_entry.moderated`, `exam_paper.marks_submitted`, `exam_paper.marks_locked`) | If marks events are wanted, a contract change reviewed by Praveen |
| The table | One row per candidate (`UNIQUE (candidate_id)`, a globally unique id, so no nullable `organisation_id` member as in the candidate table). The original marks are never changed; the final marks are computed. `marks_obtained` is NULL exactly when `absent`, held by the domain rather than a CHECK | none |
| Concurrent requests | Two first-time entries for one candidate that race both insert; the second hits `UNIQUE (candidate_id)`, which is the retryable 409 `marks_conflict` (the first row is kept). Entering, submitting, moderating and locking take the paper row's lock (`SELECT ... FOR UPDATE`, PostgreSQL only; SQLite has no row locks, so the serialisation itself is not tested here), so a `submitMarks` that races an `enterMarks` waits for it. A user holding both an evaluation and a moderation duty on one paper can enter and moderate their own marks: neither is in the PRD or the contract | Praveen, if either needs a rule |
| Cycle status | The marks operations look at the paper's status only, not the cycle's: the PRD ties neither to the other | Praveen, if a cycle status should gate them |

## 9. Evidence limits

This record covers PR #183 (5 comments, 1 review, no inline comments), PRs #168, #175, #179, #216, #243 and
#459, and parts of #170, #64, #63, #107 and #184. It does **not** cover:

- PRs #176 and #177, and PR #222.
- The Student-dashboard issue #67.
- Any discussion outside GitHub.
- The full text of owner decisions C1 to C25 (section 5).

It does not claim to cover every team discussion. An item marked "open" means no record of an answer was
found in the sources inspected, not that none was given.

## 16. Candidates and eligibility (issue #325, decisions D2, D7 and D5)

Built from the owner's decisions, not from a recorded answer of Praveen's Q1; the pairing below is this module's rule and is
the first thing to correct if Q1 says otherwise (`domain/eligibility.py`, one function).

| Rule | What the code does | Open with |
|---|---|---|
| Registration types (D2) | A `regular` registration makes a candidate in each paper of a cycle that is not `supplementary`; `supplementary` and `backlog` registrations make candidates in a `supplementary` cycle only. A registration type outside the three is refused by the consumer | Praveen (Q1) |
| Withdrawn registration | Makes no candidate; an existing candidate becomes `ineligible` with `not_registered`, unless it was overridden or has marks | none |
| Minimum attendance (D7) | The exam cycle's own `min_attendance_percent` (0 to 100, optional); at least that passes. No constant anywhere | none |
| Student status | No source (Q2): always an unavailable input, so the candidate stays `pending`, with no reason, and `pending_inputs` names `student_status` | Praveen (Q2) |
| Attendance | The cycle sets a minimum and no reading is fetched yet (timetable-attendance's `POST /reports/attendance-eligibility` is not called from here): unavailable, `pending` | Faizan (how a module calls another's API) |
| Dues | With `check_dues` set and no call to fees-accounts `GET /dues` (its response shape is not confirmed by examinations): unavailable, `pending` | Gokula, Shivani |
| Consequence | A run never produces `eligible` by itself today. Eligibility comes from a controller's `PATCH /candidates/{id}` override (a reason is mandatory, `manual_override` is recorded) until the sources are connected | the three rows above |
| Overrides and marks | A run keeps overridden candidates and candidates that have marks; an override cannot make a candidate with marks ineligible (409 `candidate_has_marks`) | none |
| Events | `candidate.eligibility-determined` once per student whose candidacy a run created or changed, naming the papers that changed; an override publishes one; an unchanged run publishes nothing | none |
| `student_id` | The `person_id` of the registration event (the decision on #325); the schedule of a student (`/me/exam-schedule`) matches it against the caller's user id until a sign-in account maps to a person | Faizan |

## 17. Results workflow (issue #325, decisions D4 and D5)

**Superseded in part by section 22** (30 Nov 2026): approval now goes through `platform/workflow`; the rows below that name the module-owned
approval stages (States, Department scope, the approval parts of Cycle status and Retries) describe the retired design. The computation, pass, grade-band,
publication and revision rules below are unchanged. The state machine was this module's own (Q10: no `platform/workflow`). The rules below are settled here because the PRD does
not state them; each is one function in `domain/results.py` and the first thing to correct if its owner says otherwise.

| Rule | What the code does | Open with |
|---|---|---|
| States (D4) | `computed`, then `department_approved` (key `result:approve-department`), then `approved` (key `result:approve-all`), then `published` (key `result:publish`); a revision makes a new `published` version and turns the previous one `superseded`. `ResultStatus` in the contract gained `department_approved`; `approveResults` is now the second stage and `approveResultsDepartment` the first | Praveen (is a two-stage approval what Q10 needs?) |
| Department scope | The caller's department is unknown (Q13, D14), so `result:approve-department` and `result:read-department` alone grant nothing and answer 403. The organisation-wide keys do both stages, and the department stage is still recorded (who, when), so the second stage is a separate decision | Faizan (D14) |
| Cycle status | Compute, both approvals and publish need the cycle in `evaluation` (409 `cycle_not_in_evaluation`); once published, 409 `cycle_results_published`. Publishing again after the cycle moved is not a conflict, it finds nothing left. Revision is allowed at any cycle status | none |
| Weighted percentage | Sum of `weightage_percent * final_marks / max_marks` over the scheme's components, rounded to two places, half up. `final_marks` is the marks plus the moderation delta. An absent component adds nothing | Praveen |
| Pass | The percentage reaches the scheme's `pass_percent`, every component with `pass_marks` reaches it (an absent one fails it), and the grading band is a pass band | Praveen |
| Grade band | The band whose range holds the percentage; where ranges touch (0 to 40 and 40 to 50) the higher minimum wins. A percentage no band holds skips the offering (`no_grading_band`), it is never guessed | Praveen (grading-band coverage, section 3) |
| Offerings that cannot be computed | Skipped with a reason, nothing written: `papers_not_locked`, `components_without_paper` (a component of the scheme with no paper in the cycle, so the percentage would not cover the whole scheme), `results_already_approved`, `no_grading_band`, `no_papers_in_cycle` | Praveen (are there components assessed outside the cycle?) |
| Which students | Those with an `eligible` candidacy for every paper of the offering and a mark entry for each. Others get no result | none |
| Recompute | Replaces `computed` results in place (the same row), and turns the computed result of a student who no longer qualifies `superseded`; nothing is deleted | none |
| Retries | A result already past the stage is reported under `skipped` (`already_<state>`) and changes nothing, so no result is advanced, audited or published twice. A named offering whose results have not reached the stage is a 409 `invalid_status_transition` | none |
| Publication | One `result.published` per student, listing the courses published now; `grade_point_average` is weighted by the offering's credits (the offering read model) over all the student's published results in the cycle, and null when a credit is unknown. When every offering with papers in the cycle has all its papers locked and its results published, the cycle moves to `results_published` (audited) | none |
| Revision | A published result, a mandatory reason (500 characters), corrected `final_marks` for at least one component (the others keep their value, a corrected one is no longer absent); grade and pass are recomputed; the new version is `published`, keeps the approval and publication facts, and `result.revised` carries the previous and new values. Only `published` is revised (409 `result_not_published`) | none |
| Student reads | `GET /me/results` returns published, current versions of the caller's own results, grouped by cycle; the student is the caller's user id (as `/me/exam-schedule`) | Faizan (account to person) |

Not built here and not invented: `GET /reports/results-pending`, `GET /reports/results-summary` and their widgets, and the
rule that a department head sees only their department.

## 18. Hall tickets (issue #325, FR-8)

| Rule | What the code does | Open with |
|---|---|---|
| Who gets a ticket | A student with at least one `eligible` candidacy in the cycle, listing only the eligible papers. Students with only `pending` candidacies are counted under `skipped_pending`; the others under `skipped_no_eligible_paper` | none |
| One current ticket | At most one issued or withheld ticket per student and cycle (a partial unique index); a revoked ticket is kept and final, and issuing again makes a new row. The locked cycle row serialises issuing, withholding and revoking | none |
| Repeats | An issued ticket whose papers still match is left alone (a repeat issues and announces nothing); changed eligible papers update the ticket and announce it again; a withheld ticket is issued again. A repeated withhold or revoke returns the ticket unchanged and audits nothing; a revoked ticket cannot be withheld (409 `invalid_status_transition`) | none |
| Cycle status | No change once the cycle is `results_published` or `closed` (409 `cycle_results_published`). Earlier statuses are not restricted, because the PRD gives none | Praveen |
| Withholding | A manual decision with a mandatory reason (500 characters). **Nothing decides it from dues**: `GET /dues` of fees-accounts (query `person_id`, optional `source_module` and `source_reference`; answers `balance`, `overdue` and the invoices) exists, but how one module calls another's API from `packages/sdk` is not decided, so examinations does not call it. Eligibility's dues input stays unavailable for the same reason (section 16) | Faizan (cross-module calls), Gokula (dues) |
| The ticket file | `platform/documents` is the file store (PRD section 3), and its client is not in `packages/sdk` yet. `document_id` stays null and the `hall-ticket.issued` event omits it: `events.yaml` now declares `document_id` as `uuid?`, with a note. This loosens a contract nothing consumes yet (no module consumes the hall-ticket events), and goes back to required once the file is stored | Faizan (SDK documents client, the event contract) |
| Student reads | `GET /me/hall-tickets` returns the caller's own tickets, current and revoked, matched on the caller's user id; `GET /me/exam-schedule` shows the status of the ticket that lists each paper (a current ticket wins over a revoked one) | Faizan (account to person) |
| Report | `GET /reports/hall-tickets`: per cycle (by default scheduled or in progress), eligible students, issued, withheld, revoked tickets, and eligible students with no issued or withheld ticket (`not_issued`), with the withheld reasons counted | none |

## 19. Result reports and the results-summary widget (issue #325, FR-16)

| Rule | What the code does | Open with |
|---|---|---|
| results-pending stages | Per cycle (by default those in `evaluation`): `marks_entry` and `moderation` count papers; `awaiting_computation` (every paper locked, no result yet), `awaiting_approval` (results computed or department-approved) and `awaiting_publication` (results approved) count course offerings. A stage with nothing in it is left out | none |
| `awaiting_lock` is not reported | A paper in `moderation` has no "moderation complete" flag (`domain/marks.py`), so "moderation" and "awaiting lock" cannot be told apart and none is invented: those papers are counted under `moderation`. The contract lists the stage and the widget shows it as "none" | Praveen (what completes moderation) |
| `oldest_since` | The time the oldest item reached its stage, from the audit trail (marks entry opened, marks submitted, marks locked) and the results' own creation and approval times; null for a paper that was put in its status without an audit entry | none |
| results-summary | Per course offering with published results in the cycle (by default the latest cycle that has any): candidates, passed, pass rate, average percentage and grade distribution, from the current published versions only; narrowed by `department_id` through the offering read model (an offering without a department is not matched) | none |
| Department head | The key is `report:read-department`, and the caller's department is unknown (Q13). The report answers 200 with no items for it, as the duty list does, rather than a 403: the Department Admin dashboard needs the widget's endpoint to answer 200 (`tests/e2e/dashboards/widgets.ts`). The widget therefore says "No published results yet." to a department head until Q13 is decided, which is wrong in wording; the owner of the dashboard may prefer a "department not known" message | Faizan (Q13), Himanshu (widget wording) |
| No results yet | `exam_cycle_id` is null (the contract's field is now nullable) and `items` empty, not an error | none |

## 20. Student identity and the authentication contract (issue #325; approved directions C and F, 30 Nov 2026)

| Rule | What the code does | Open with |
|---|---|---|
| Account to person | The module consumes `student-information.person.account-linked` into `examinations_person_account` (migration `ex_0010`), as timetable-attendance and lms do (#607, #608). `GET /me/exam-schedule`, `/me/results` and `/me/hall-tickets` look the caller's rows up under the person the account is linked to (`registration_ref.person_id`, the id candidates, results and tickets are kept under) | none |
| Fallback | While no link is known the caller's own user id is searched as well, so data keyed on it still reaches its owner (the e2e seeds and any record made before the link). The ids searched are only ever the caller's own: a student reads another student's rows only if the link says the account is that student, and the link comes from student-information | none |
| Ordering | One row per person, replaced only by an event that occurred at or after the one that set it; an unlink clears the user id; when two persons claim one account the later link wins; a repeat of the same envelope id does nothing. The user id is searched in the caller's organisation only | none |
| Republish | Links made before the event existed arrive through student-information's `POST /account-links/republish`, run once per organisation after deploy. Until then a real student sees no rows (they see their own user-id rows only). **This is an operations step, not code** | Faizan (run it after deploy) |
| `events.yaml` | `examinations` is added to the `consumers` of `person.account-linked` in student-information's contract (a one-word change to another module's file, needed so the contract names its consumers) | Praveen / student-information owner |
| 401 | Every one of the 53 operations declares `401` (`components/responses/Unauthorized`). The body is the platform's `{"detail": "<reason>"}` (`AuthenticationError`), **not** `ErrorResponse`, because that is what `api/deps.py` answers; `test_every_operation_declares_401_and_answers_it` calls all 53 with no token, a non-bearer header and a bad token and checks the status and body. The 403 for a signed-in caller without the permission is unchanged, and the contract still declares it on a subset only (known gap, `test_the_contract_gaps_this_batch_records`) | none |

## 21. Eligibility inputs: student status and attendance configuration (issue #325; approved direction J, 30 Nov 2026)

| Rule | What the code does | Open with |
|---|---|---|
| Student status source | The module consumes `student-information.person.created` and `.person.status-changed` into `examinations_person_status` (migration `ex_0011`), keeping the status as received, replaced only by an event that occurred at or after the one that set it. No status received yet means no value | none |
| Status mapping | `active` passes. `suspended` and `withdrawn` fail (reason `student_status`, the candidate is `ineligible`). **Every other status goes to manual review** (the candidate stays `pending`): `pending`, `graduated`, `alumnus`, a status student-information adds later, and none received. The mapping is exact and small on purpose: a status is passed or failed only where the direction names it. Whether `graduated` or `alumnus` students may sit a supplementary paper is **not decided here** | Praveen (the status to eligibility mapping, Q2) |
| Attendance threshold | The cycle's `min_attendance_percent` (D7). A cycle with **no** minimum is now *pending configuration* (`attendance` unavailable), where before it counted as "not required". A configured minimum with no attendance reading is also unavailable. The module never passes or fails a student for want of a threshold | Akshata, Praveen (Q5: who owns an organisation-wide or per-programme default; the 13 Nov precedence Course > Programme > Cycle > Org is not built, only the cycle level exists) |
| Attendance reading | Not wired: timetable-attendance's `POST /reports/attendance-eligibility` exists, but how a module calls another is not available to examinations (no hook beyond `eos_core.workflow`, `packages/sdk` is empty). So attendance stays unavailable and **no candidate becomes `eligible` automatically**: only a controller override makes one eligible, and a run never overrides it | Faizan (cross-module call mechanism) |
| Dues | Unavailable when the cycle checks dues (`check_dues`): a manual review, never an automatic withhold. Nothing is fabricated | Faizan, Gokula (Q4) |
| Why pending | `Candidate.pending_reasons` (new, additive) says for each unavailable input why: `threshold_not_configured`, `no_attendance_reading`, `dues_source_not_connected`, `status_not_received`, `status_needs_review` | none |
| Registration types | Unchanged and explicit (D2, `domain/eligibility.py`): `regular` makes a candidate in a cycle that is not `supplementary`; `supplementary` and `backlog` only in a `supplementary` cycle. Nothing else is inferred | Praveen (Q1, confirmation of the pairing) |
| Backfill | Statuses of people created before the consumer existed arrive only if student-information republishes them (it has a republish for account links, not for person statuses). Until then such a student has no status and is a manual review, which is the safe outcome | Praveen (a person republish) |

## 22. Results approval through platform/workflow (issue #325; approved direction A, 30 Nov 2026; Q10 confirmed by Himanshu and Faizan)

This replaces the module-owned approval stages of section 17 (D4). There is no competing approval mechanism in the module.

| Rule | What the code does | Open with |
|---|---|---|
| Submit | `POST /exam-cycles/{id}/results/submit-for-approval` (`submitResultsForApproval`, key `result:submit`) sends the `computed` results of the selected offerings (all when none are named) in **one** workflow request through `eos_core.workflow.submit`: chain `examinations.results`, entity type `examinations.result_set`, entity id a new id for the set, `client_token` the same id, requester the caller. The results become `pending_approval` and carry the set id and the request id (`approval_request_id` on `Result`) | none |
| Who approves | The chain's steps and approvers (for example a department head, then the organisation) are the organisation's configuration in workflow. This module checks no department and holds no approval key, so **Q13 no longer blocks approval**: it still blocks the department-scoped reads. `result:approve-department` and `result:approve-all` are removed from `permissions.yaml` | Faizan (the department-admin role in workflow chains) |
| Outcome | The module consumes `workflow.request.approved` and `.rejected`. Only `entity_type = examinations.result_set` is ours; other modules' requests are ignored. Approved: the results still `pending_approval` **in that request** become `approved` with `approved_by` the approver and `approved_at` the event time. Rejected: they return to `computed` (the set and request ids are cleared so they can be recomputed or submitted again); the comments are kept in the audit trail (`exam_result.approval_rejected`, `reason`) | none |
| Safe redelivery | An outcome that finds nothing pending in its request (a redelivery under another envelope id, a late outcome of an older request, another organisation's request) changes nothing and reports `ignored`. Nothing is approved twice and the audit trail has one entry per change | none |
| Approval not set up | With no `examinations.results` chain (or a chain with no step), or workflow not wired in the process, the submission answers **409 `approval_not_set_up`** with `details.reason` (`unknown_chain`, `chain_has_no_steps`, `workflow_not_wired`), the chain code and a message starting "Approval not set up". Nothing changes, the results stay `computed` and **publication stays blocked** (nothing is `approved`). An invalid request refused by workflow is not reported as a missing chain | Faizan (creating the chain per organisation) |
| Publication | Unchanged (`result:publish`): only `approved` results publish. A named offering whose results are not approved answers 409 `invalid_status_transition` | none |
| Recompute | `pending_approval` results are not recomputed (`results_already_approved`) until a rejection returns them | none |
| Existing data | **No row is rewritten.** `approved` and `published` rows keep their status, approver and audit trail. A `department_approved` row (a partial approval of the retired flow) keeps who approved it and when, and can be submitted to workflow like a `computed` one. The migration (`ex_0012`) only adds two nullable columns and an index | none |
| Reports | The results-pending report counts `pending_approval` under `awaiting_approval`, as before | none |
| Downgrade | Downgrading `ex_0012` drops the two columns; a row left `pending_approval` would need to be returned to `computed` first (its request lives in workflow) | none |
| Not decided here | A revision of a published result is still done by the key `result:revise` without a workflow request (not asked for). Whether a revision should also be approved is open | Praveen, Himanshu |
| Operations | Each organisation needs the chain `examinations.results` created in workflow before results can be submitted; until then the module says "Approval not set up". `apps/backend` wires the workflow hook only in the API process; the relay delivers the outcome events | Faizan |

## 24. Absent, moderation completed and the standard result fields (issue #325; approved directions L and M, 30 Nov 2026)

| Rule | What the code does | Open with |
|---|---|---|
| Absence | A mark entry has always carried an explicit `absent` flag (not a zero mark). A result now says it outright: `absent_components` lists the components not sat, and `outcome` is `absent` only when **no** component was sat, otherwise `pass` or `fail` by the existing pass rule. A zero mark that was sat is a `fail`, never an absence | none |
| **Not decided: how an absent result is graded** | Nothing about grading changed: a student absent in every component still gets the percentage (0), grade and grade point the existing rules give. Whether that should instead be an `AB`/no-grade result, whether it counts towards the GPA, and whether it can be a pass are academic policy the PRD does not give. Reported as `outcome: absent` so a reader is never misled; the rule is the first thing to change if its owner decides | Praveen |
| Moderation completed | `POST /papers/{id}/moderation/complete` (`completeModeration`): the assigned moderator (the `moderateMarks` duty and permission, never the paper's evaluator, D5) states moderation of a paper in `moderation` is complete. Recorded as `moderation_completed_at` and `moderation_completed_by` on the paper (migration `ex_0013`, nullable, no row changed) and audited once; idempotent | none |
| Lock needs it | `lockMarks` answers 409 `moderation_not_completed` until completion; after completion `moderateMarks` answers 409 `moderation_completed` (the marks are final for moderation). Locked marks change only through result revision, as before. Results can therefore only be computed from papers whose moderation was completed explicitly, which is how approval and publication depend on it (they need computed results, which need locked papers) | none |
| Existing papers | A paper already in `moderation` when this ships has no completion and must be completed before it can be locked; a paper already `locked` is untouched. **There is no "reopen moderation"**: a completion mistaken cannot be undone except through result revision after locking. Whether a controller may reopen is open | Praveen |
| Report | `results-pending`: a paper in `moderation` with no completion is `moderation`; once completed it is `awaiting_lock` (the stage the contract already listed and the widget already shows as "Awaiting lock", which was always "none" before) | none |
| Standard fields | Every result body (`GET /results`, `GET /me/results`, a revision) carries `marks_obtained` (final marks of the components sat), `maximum_marks` (all components), `percentage` (= `weighted_percent`), `grade`, `passed` and the new `outcome`, `status`, `exam_cycle_id` and `exam_cycle_name`, `revision` (= `version`) and `published_at`, all from one function (`domain/results.py: standard_fields`), so APIs cannot drift apart. The results-summary report and widget are a separate aggregate and are unchanged | none |
| History | Revisions keep every earlier version as `superseded` with its audit trail; nothing here rewrites a result | none |
## 23. Session facts for the schedule widget (issue #325)

| Rule | What the code does | Open with |
|---|---|---|
| Course facts | A session's papers carry `course_code` and `course_title` from the offering read model, as papers do; a paper whose offering has no row omits them (nothing is made up). `department_id` is not part of a session's paper | none |
| `candidate_count` | The distinct students who are candidates of the session's papers and **not** `ineligible` (a `pending` candidate may still sit). Previously always 0. Whether a withheld hall ticket should reduce it is not decided | Praveen |
