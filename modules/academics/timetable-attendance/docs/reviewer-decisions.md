# timetable-attendance: decisions for the reviewer

Issue #325 · Reviewer: @praveen-rooman · Raised by: Shivani

This page has four parts: the decisions the reviewer has confirmed, what is still unresolved, the design choices the
code has made that nobody has reviewed, and the original nine points as submitted with PR #459 (sections 1 to 9, which
describe the code as it was then); section 10 records the publication work. The contracts (`contracts/*.yaml`) have not been changed by any of this work.
Times are UTC.

## A. Confirmed by the reviewer

Praveen's review of PR #459
([comment 6598201117, 2026-11-03T07:45Z](https://github.com/rooman-itsd/Education_OS/pull/459#issuecomment-6598201117)),
where he approved the PR and asked for these to be recorded. "Contract change" means a change to
`contracts/*.yaml`, to be made in a separate `contract/timetable-attendance/...` PR.

| Point | Confirmed decision | Status in the code |
|---|---|---|
| Percentage with no counted class (section 1) | `null`, plus the `no_eligible_classes` flag | Domain already returns `None`. **Contract change** (nullable `percentage`) not made yet |
| Date range for generating classes (section 2) | Keep a `term_ref`; generate inside the term, narrowed by each slot's effective dates; refuse to publish if the term is unknown. `academic-management.term.created` carries `starts_on` and `ends_on` | `term_ref` and its `term.created` consumer exist. Publish refuses an unknown term (section 10). Generation is not built |
| Cancelling a class with an open session (section 3) | Mark the session cancelled; do not run close (which would make unmarked students absent). Cancelled classes never count | Not built. The contract's session status has only `open` and `closed`, so a cancelled status is a **contract change** |
| Read models (section 4) | The events exist. `offering_ref`, `section_ref`, `assignment_ref` come from academic-management `offering.*`, `section.*` and `faculty-assignment.created/ended`; `section_member` from enrolment-registration `course-registration.confirmed/withdrawn` and `section-allocation.changed` (`effective_on`). Copy enrolment-registration's `consumers.py` and register it under `eos.event_consumers` | Partly built (this PR): `term_ref`, `offering_ref`, `section_ref`. See B for what is not |
| Department scope | Waiting on Faizan (Q9). Until then the `*-department` keys grant nothing | Nothing enforces a department. No department claim is read |
| Exam eligibility | The API, `POST /reports/attendance-eligibility`, as decided in C7 | Contract merged; endpoint not implemented |
| 401/403 and the unused keys | Agreed, as a separate contract PR using `x-permission-any`. It needs Faizan, because other modules use this contract | Not done. **Contract change** |
| Student report paths | Intended: students use `/me/...` only | No implementation needed |
| Deviations from the PRD (schema naming, interim audit table) | All fine: the table prefix and separate version table follow every other module | none |

## B. Not decided, and not built because of it

| Open point | Owner | Effect on the code |
|---|---|---|
| Whether `faculty_id` (the person on `academic-management.faculty-assignment.*`) may be stored as the instructor (`instructor_id`). The rename is proposed in academic-management's PR #168; no record of Faizan's confirmation was found in the sources inspected | Faizan | **Built on that assumption** (decision D15 is still open): the `faculty-assignment.created` and `.ended` consumers store `faculty_id` as `instructor_id` (academic-management's PRD says the faculty member is the identity user id, and lms stores it the same way). The mapping is one line (`_assignment_row` in `application/consumers.py`); if Faizan says otherwise, that line and the rows already written change**Evidence added 1 Dec 2026 (not a confirmation of D15):** academic-management's own contract defines the field: `FacultyAssignment.faculty_id` is described as "User id from platform/identity" in its `openapi.yaml`, and its PRD (section on identifiers) lists "the faculty member is the platform/identity user id, `faculty_id`" as a decision. So storing it as `instructor_id` follows the owner's contract, not a guess. It is also exercised against real assignment data: the faculty journey (`tests/e2e/dashboards/faculty.spec.ts`) has an instructor created through academic-management see exactly their own classes and nobody else's. What is still open is Faizan's explicit confirmation of the rename, so the one-line mapping stays easy to change |
| Whether `student_id` is the `person_id` carried by the enrolment events (Praveen proposed it and asked for Faizan's confirmation under Q3) | Faizan | **Built on that assumption** at the lead's request (section E). enrolment-registration's `docs/integration-points.md` records `person_id` (the student-information Person id, agreed on issue #100) as the answer to Q3. `/me` now maps the caller's identity user id to their person id through `person_account`, filled from student-information's `person.account-linked`, and falls back to the user id while no link is known |
| How `offering.updated` and `course.*` are applied: they carry only `changed_fields`, not the new values | Shivani, with Faizan | Not consumed. A change to an offering's course code or title after creation is not reflected |
| How a department is known (Q9) | Faizan | See A |

## C. Design choices of the event consumers (not reviewed)

These are decisions the code makes that no one has approved. They follow `platform/event-bus/contracts/events.yaml`
(at-least-once, unordered, idempotent on the envelope id) but are the author's.

- **Idempotency** is keyed on the envelope id, kept per organisation in `processed_event`, and written in the handler's
  own transaction so a failure rolls it back.
- **A status is unknown until an event reports it.** `offering.created` and `section.created` carry no status, so
  `status` stays NULL rather than assuming a starting status (`planned`, `open`).
- **Partial rows.** An event can arrive before its creation event, so `offering_ref` and `section_ref` columns that only
  the creation fills (and `status`) are nullable. A row is treated as known only after its creation event (`academic_period_id`
  or `code` is set). Slot validation therefore refuses an offering or section that has only been mentioned.
- **Ordering** uses the envelope `occurred_at`, compared per row, to decide whether a status change is stale (an equal
  time applies). The event-bus contract says `occurred_at` is "not a reliable ordering key across modules" and tells
  consumers that need order to use "the entity's own state or occurred_at". Arrival order is never used.
- **A creation never overwrites**: a second `offering.created`, `section.created` or `term.created` for a known id is
  ignored, and the status a later event set is kept.
- **A malformed payload is refused** (the relay records the failure and retries, then dead-letters), not half applied.
  An envelope version other than 1 is refused too.
- **An event is applied only in its own organisation.** The handler refuses to run if the session is not scoped to the
  event's organisation, and an event with no organisation is not applied.

## D. Scheduled classes, attendance and reports: choices made (not reviewed)

Made by the classes-and-attendance PR (issue #325), from the contract, the PRD and section A. Each needs the reviewer's
confirmation; none is hidden behind a flag.

| Point | Choice | Why |
|---|---|---|
| Who "teaches" a class | `instructor_id` (from `assignment_ref`) equals the caller's user id | The faculty-assignment mapping (section B) is unconfirmed; this is the PRD's intent |
| Who "is" a student | the person linked to the caller's user id (`person_account`), else the caller's user id, is the `student_id` of `section_member` | `section_member` holds enrolment-registration's `person_id`; student-information's `person.account-linked` gives the link |
| An ad-hoc class's date | the start's date in the offset the request gives (`09:30+05:30` is that day in India) | The organisation's time zone has no source (section 10); this uses the caller's own wall clock and assumes no zone |
| Today, when `date` is omitted | the UTC date | Same reason; the widgets pass the viewer's date, so they are not affected |
| The active academic period | the known term (`term_ref`) containing today; the latest-starting if several | academic-management answers 404 `active_term_not_found` the same way; the contract adds the 404 |
| Department scope (Q9) | `report:read-department` and `attendance-record:correct-department` grant nothing more. Department and student reports need `report:read-all`; a head without it gets 403 `department_unknown` (after the period is resolved, so a new organisation sees the widget's empty state) | Section A: "Until then the `*-department` keys grant nothing" |
| Reading sessions and records | the instructor, `report:read-all` or `override` | PRD section 12 read-scope rule, without the department step |
| What counts in reports | closed sessions of classes not cancelled; open sessions wait; cancelled sessions never count | FR-13, FR-18 and decision A3 |
| `override` | lifts the own-class limit and the marking window for open and mark; corrections at any time | permissions.yaml: "outside own-class and time-window limits" |
| Rescheduling an open session's class | its marking deadline follows the new end | The deadline is the end plus the window (FR-7) |
| Records of unmarked students | listed with `id: null` until marked, though a row exists (the snapshot) | The contract: "Null for an eligible student not yet marked" |
| Student history | covers every period when `academic_period_id` is omitted | A history has no natural "current"; the summary keeps the active-term default |
| Department report average | the mean of the students' percentages, students with no counted class left out | The contract names it `average_percentage` |

Closing sessions automatically at the deadline (FR-11) is built as a scheduler job (section 11).

## E. Section membership from enrolment-registration (for Praveen: PRD Q2)

PRD Q2 (the enrolment-registration events for section allocation, with an effective date) is answered by that module's
published `contracts/events.yaml`, which lists timetable-attendance as a consumer of all three. The consumers are built
on it; please confirm the mapping:

| Event | Effect on `section_member` |
|---|---|
| `course-registration.confirmed` | in `section_id` from the date of `confirmed_at` (read in the offset it carries) |
| `section-allocation.changed` | `from_section_id` ends the day before `effective_on`; `to_section_id` starts on it |
| `course-registration.withdrawn` | every membership of the registration ends on the date of `withdrawn_at` (inclusive) |

Each event adds a fact to `registration_ref` (one row per `registration_id`), and the registration's memberships are
rebuilt from all of its facts, so arrival order does not matter. A move received before its confirmation opens the new
section at once; the confirmation adds the first section later. A repeated fact (a second confirmation or withdrawal,
the same move twice) changes nothing, and the latest `student_name` wins by envelope `occurred_at`. A registration
always has the same `person_id` and offering; an event naming others is refused. The confirmation's `section_id` is
trusted over a move's `from_section_id`.


## Original submission (PR #459)

The nine points below are as submitted with PR #459. Where section A now records an answer, A is current.

Contract check run on the three files: 31 operations, unique operation ids, every `x-permission` is in
`permissions.yaml`, every `$ref` resolves, every role grant names a catalogue key.

## 1. Percentage when no class was counted

- **Contract:** `OfferingAttendance.percentage` and the student summary's `overall_percentage` are numbers; `percentage`
  is required.
- **Implemented now:** the domain returns `None` when no class is held (all excused or no closed session), and never
  flags that student as short. FR-18 reports the case as `no_eligible_classes`.
- **Proposal:** make `percentage` nullable in the contract and show "no classes yet" in the widget. Alternative: `0`,
  which reads as a shortage.
- **Needs:** reviewer choice; a contract change if nullable.

## 2. Date range for generating classes and publishing

- **Contract/PRD:** publishing generates classes (FR-3, FR-5); `generate-classes` takes a range. Slots carry only
  optional `effective_from` / `effective_to`. No academic-period dates exist in the PRD's read models.
- **Implemented now:** generation takes an explicit `first` and `last` date and narrows them by the slot's effective
  dates. It does not know where the range comes from.
- **Proposal:** (a) academic-management publishes period start and end dates, cached in a read model; or (b) publish
  requires the range in the request. Neither is built.
- **Needs:** the source of period dates (academic-management owner, Q1).

## 3. Cancelling a class that has an open attendance session

- **Contract:** cancelling is refused only when the class has a *closed* session.
- **Implemented now:** a class with an open session can be cancelled; the session is not touched by the domain.
- **Proposal:** close the open session when its class is cancelled (unmarked students would then become absent, which
  is wrong for a cancelled class), or refuse the cancellation while a session is open. Neither is built.
- **Needs:** reviewer choice.

## 4. Trusted source of instructor assignments and eligible students

- **PRD:** `instructor_id` comes from the instructor-assignment read model, and the eligible students from the
  section-allocation read model; both are filled from other modules' events, whose names are still unconfirmed
  (Q1, Q2, Q3).
- **Implemented now:** the four tables exist (`offering_ref`, `section_ref`, `assignment_ref`, `section_member`).
  Nothing writes them. The domain takes the resolved values as arguments. Slot validation against these tables is
  written but would answer 422 for every id until they are filled.
- **Not built, as instructed:** the event consumer, and any substitute API or event.
- **Needs:** event names and payloads from academic-management and enrolment-registration, and which id `student_id`
  is (Q3).

## 5. Trusted source of department-level authorization

- **PRD/contract:** HoD scope (department timetables, department reports, `correct-department`) needs the caller's
  department. Q9 is open with platform/identity.
- **Implemented now:** the domain has a `department` correction scope as an input only. The caller's department is
  not read from anywhere, and `department_id` is stored as a plain id, never as a grant.
- **Proposal:** none; no claim is assumed. Until Q9 is answered, department-scoped keys cannot be enforced as
  department-scoped.
- **Needs:** Faizan (platform/identity).

## 6. Eligibility for examinations: event or API

- **PRD:** examinations reads attendance through `POST /reports/attendance-eligibility` (FR-18, decided C7); how the
  population and the minimum are decided is open (Q4, Q5).
- **Implemented now:** the arithmetic only (present plus late over classes not excused; `no_eligible_classes` flag).
  No endpoint, no event, no consumer.
- **Needs:** the examinations owner and Faizan (Q4, Q5), after the allocation events (item 4).

## 7. Missing 401/403 responses and unused permission keys

- **Contract today:** 22 of 31 operations declare no 403, and none declares a 401. The 9 that do: open and close
  session, list and mark records, correct record, both student reports, department report, eligibility.
  academic-management declared 403 everywhere in #235 and tests that every route matches its contract.
- **Unused keys:** `attendance-session:override`, `attendance-record:correct-department` and `report:read-all` appear
  in no `x-permission`. They widen scope; academic-management lists widening keys with `x-permission-any`.
- **Implemented now:** nothing; the API layer is not written.
- **Proposal:** a separate `contract/timetable-attendance/...` PR that adds the 401 and 403 responses and
  `x-permission-any` for the widening keys. Needs the consumers' owners as second reviewers if they use the
  contract.

## 8. Student access to `/reports/students/{id}/...`

- **Contract:** both endpoints require `report:read-department`. A student holds only `report:read-own`, and reads
  their own data through `/me/attendance-summary` and `/me/attendance-history`.
- **Implemented now:** nothing.
- **Question:** is that intended (students use `/me/...` only), and how is a HoD limited to their department (item 5)?
  If students should also use the `{student_id}` path for themselves, the key needs `report:read-own` with an own-id
  check.
- **Needs:** reviewer choice.

## 9. Deviations from the PRD (implemented now)

| PRD | Implemented | Why |
|---|---|---|
| "Own schema `timetable_attendance`" (section 8) | Table prefix `timetable_attendance_` and own version table `timetable_attendance_alembic_version` | The convention of every module with a backend; `module-standard.md` rule 2 still says one schema. |
| `instructor_assignment_ref` | `assignment_ref` | PostgreSQL rejects the generated index name (65 characters over the 63 limit). |
| `attendance_record_change` | `record_change` | The same limit (66 characters). |
| Audit written to `platform/audit` through `packages/sdk` (FR-16) | Interim table `timetable_attendance_audit_entry`, shaped like platform/audit's `Record`, to be backfilled by `client_token` | The SDK does not exist; the same approach as academic-management. |
| Eligible students "snapshotted" at open; table not specified | `attendance_record` rows are created at open with a NULL status; closing turns NULL into `absent` | A stored snapshot is needed for the counts; no separate table. |
| `slot_id` on a scheduled class (foreign key implied) | Plain id, no foreign key | Replacing slots must not orphan classes already taught. |

Other choices made in the domain, also unreviewed: a slot's section must belong to its offering and its assignment
must match both; a conflict pair inside one timetable is reported once with the lower slot id first; location labels
compare ignoring case and spacing; a correction to the same status is a 400.

## 10. Publish and unpublish (implemented), class generation (not built)

Implemented in the publication PR (issue #325), from the reviewed rules and the contract:

- **Publish** (`POST /timetables/{id}/publish`): refused with 409 when the timetable is already published
  (`already_published`), when a blocking conflict remains (`blocking_conflicts`, with `details.conflicts` listing them, as
  the contract says "409 and the conflict list"), or when the academic period is not a known term (`unknown_term`).
  The unknown-term refusal is 409 because that is the contract's declared status for publish; the contract declares no
  422 for it. Success raises the version by one and sets `published_at`.
- **Unpublish** (`POST /timetables/{id}/unpublish`): only from `published` (409 `not_published`); the version stays.
  It cancels the timetable's scheduled classes that start after now and have no attendance session (open or closed),
  one audit entry and one `scheduled-class.cancelled` event per class; past classes, classes that already started,
  completed or cancelled classes and ad-hoc classes of other timetables are not touched. A class starting exactly now
  is not in the future. The optional `reason` (1 to 500 characters) is recorded as the classes' cancel reason and on
  the audit entries.
- Every write is audited and its event published in the same transaction as the change, and any failure rolls all of
  it back, including a failure on the second of several class cancellations.

**Not built, and why:** the contract says publishing generates the scheduled classes, and `generate-classes` is its own
operation. Both need each slot's wall-clock times (`09:00`) as instants, "in the organisation's time zone" (contract),
and the repository has no source for an organisation's time zone (no module setting, no platform setting, nothing in
the PRD or in the decisions above). It was asked and the decision was to leave generation out rather than assume UTC.
Until it is decided and built, publishing creates no class (`scheduled_class_count: 0` in the event), and unpublishing
has classes to cancel only if they were created some other way.

| Open point | Owner | Effect |
|---|---|---|
| The organisation's time zone: where it is stored and how the module reads it | Faizan (platform), with Shivani | `generate-classes` and the generation step of publish are not built; the contract's description of publish is not met until then |

## 11. Automatic closing at the deadline (FR-11)

`timetable-attendance.close-expired-sessions` (`application/auto_close.py`) closes an organisation's open sessions whose
`marking_deadline` is before now, using the domain's `plan_close` and `is_due_for_auto_close`. It does not call
`classes.close_session`, which is bound to an actor: it checks the instructor's or `override` permission and records the
actor as `closed_by`, and the contract says `closed_by` is null when the system closes. So the job repeats that
function's few state changes (absent marks, class completed, event, audit entry) with no actor; the event payload is
tested field for field against a manual close's. If `close_session` changes, change the job with it.

| Choice | Why |
|---|---|
| Organisation scope, no `default_cron` | Platform/scheduler seeds a default only for platform jobs; nothing in the repository or the PRD gives a cadence, so none is invented |
| One savepoint per session; a failing session stays open and the run reports `failed` | One bad session must not hold back the rest; the next scheduled run retries it |
| A deadline equal to now is not past | `is_due_for_auto_close` compares `now > marking_deadline` |

| Open point | Owner | Effect |
|---|---|---|
| How often, and for which organisations, the job is scheduled | Faizan (platform/scheduler operators), with Shivani | Until a schedule exists per organisation, sessions are closed only by hand |

## E. Open question found while testing the faculty journey against the real stack

| Point | Observed | Owner |
|---|---|---|
| Overlapping ad-hoc classes | `POST /scheduled-classes` accepts a second class for the same instructor, section and time (201), although the contract declares a 409 on that operation. The PRD checks conflicts between timetable slots only (FR-4). No rule was added: whether an ad-hoc class that overlaps another of the same instructor or section is refused is a business rule | Shivani (PRD), with Faizan |
| Who creates classes in the dashboards | No dashboard layout lists `timetable-attendance-admin` in `module_roles`, so the default `org-admin` role cannot create a class (403); the journey seeds a user with the `timetable-attendance-admin` role instead | Faizan (layouts are platform/identity) |

## 12. Class generation, the time zone and clashes (issues #325 and #326; approved directions G, H and I, 30 Nov 2026)

Supersedes the "not built" parts of section 10.

| Rule | What the code does | Open with |
|---|---|---|
| Time zone | The organisation's IANA zone (decision D1) is stored by tenancy (`PATCH /organisation`) and read through `eos_core.organisation` (entry point `eos.organisation_timezone`). **There is no default**: an organisation with none gets 409 `organisation_timezone_not_set` and no class, never a guessed hour. Instants stay UTC; a slot's wall-clock time is read in the zone. A time that does not exist on a date (a daylight-saving gap) is moved to the instant after the gap; a repeated one takes its first occurrence (`zoneinfo` semantics) | Faizan (who sets it per organisation after deploy) |
| Generation | `POST /timetables/{id}/generate-classes` creates the missing (slot, date) classes of a **published** timetable between `from` and `to` inside its academic period (defaults: today in the organisation's zone or the term start, to the term end). One class per slot and date (unique key; the timetable row lock serialises two runs), so it is idempotent; a cancelled class still holds its date and is not recreated. Occurrences with an unknown or ended assignment are `skipped_unassignable`; ones that clash with an existing class are `skipped_conflicting` (retried at the next run). A `scheduled-class.created` event per class, one audit entry per run that created any | none |
| On publication | Publishing generates the whole default range in its own savepoint: if that fails (no zone yet) the timetable is still published, `scheduled_class_count` is 0 and the job recovers it | none |
| Reconciliation job | `timetable-attendance.generate-classes`, organisation-scoped, idempotent, `default_cron` `*/15 * * * *`: for each published timetable, generates inside a bounded window (`TIMETABLE_ATTENDANCE_GENERATION_WINDOW_DAYS`, default 14). One failing timetable does not stop the others; with no zone the run reports `failed` with the reason | Faizan (scheduling it per organisation) |
| Session closure job | `timetable-attendance.close-expired-sessions` was already declared on `eos.scheduler_jobs` (#609); it now also declares `default_cron` `*/5 * * * *`. Both declarations are in `application/jobs.py` | Faizan |
| **Is it running?** | **Not proven.** Declaring a job does not schedule it: the scheduler seeds default schedules for *platform*-scoped jobs only, so until it also seeds organisation-scoped ones (or an operator creates each organisation's schedule) neither job runs. The compose file has `relay` and `scheduler` services, but I have no access to the deployment to see them run | Faizan |
| Clashes | A new or rescheduled class that overlaps in time another class of its **section, instructor or room** is refused with 409 `class_conflict` and the list of what it clashes with (`conflicts`: kind, class id, shared value, times). Back-to-back classes, cancelled classes and unrelated sections, instructors and rooms are never refused. Rooms are compared as normalised text (case and spacing ignored) | Praveen (room ownership, Q4) |
| Inconsistency to settle | Timetable **slots** still treat a shared room as a *warning* (FR-4, Q4), while a **class** now treats it as blocking because the approved direction names rooms. Free-text room labels can name two buildings' "Room 1" alike | Praveen, Faizan |
