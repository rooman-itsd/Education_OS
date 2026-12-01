# examinations

**Domain:** academics
**Kind:** feature
**Status:** in progress (issue #325). Built: the backend domain rules and persistence foundation (exam cycles, grading
and assessment schemes, papers, sessions, duties), the permission keys and the authentication guard, and the Examination
Staff, Department Admin, Faculty and Student widgets (their endpoints are served) and the Faculty widget `exam-duties` (it reads
`GET /me/duties`, which the API serves). The API serves all 53 operations: grading schemes,
assessment schemes, exam cycles, exam papers, exam sessions, exam duties, candidates, marks, results and hall tickets (`api/router.py`), mounted under
`/api/v1/examinations` because the module is listed in `apps/backend/config/modules.enabled.yaml`. Not built: the consumers other than the offering, registration and account-link ones (`student-information.person.account-linked` maps a student's sign-in account to their person for the `/me/*` reads, `ex_0010`; `person.created` and `person.status-changed` give the student-status input of eligibility, `ex_0011`), the ticket file of a hall ticket and a dues check.
`application/consumers.py` fills `offering_ref` from academic-management's `offering.created` and `offering.status-changed`, and papers serve `course_code`, `course_title` and `department_id` from it when it has them (omitted otherwise; an offering created before the consumers may have no row until a backfill, and later offering changes are not applied). Open
decisions: [docs/reviewer-decisions.md](docs/reviewer-decisions.md).
Candidates (`application/candidates.py`, `domain/eligibility.py`, tables `examinations_candidate` and `examinations_registration_ref`, migrations `ex_0005` and `ex_0007`): the registration consumers keep `registration_ref`, `determineEligibility` makes and refreshes candidates from it, `listCandidates` lists them and `overrideCandidateEligibility` is the controller's override. Student status comes from the person events; attendance and dues have no source yet, so a run leaves candidates `pending` (a controller override makes one eligible) (see the decisions file, section 16).
Marks (`application/marks.py`, table `examinations_mark_entry`, migration `ex_0006`): `listMarks`, `enterMarks`, `submitMarks`,
`moderateMarks` and `lockMarks` work on the eligible candidates of a paper. Until candidates are created a paper has none.
`openMarksEntry` (`POST /papers/{id}/marks-entry`, key `paper:manage`) is the controller's explicit move of a scheduled paper into
`marks_entry`; nothing moves it automatically (docs/reviewer-decisions.md, section 15).

Reports (`application/reports.py`): results pending by stage and the results summary per course offering, with the `results-summary` widget (decisions file, section 19).

Hall tickets (`application/hall_tickets.py`, table `examinations_hall_ticket`, migration `ex_0009`): issue, withhold, revoke, list, a student's own tickets and the report behind the `hall-tickets-issued` widget. The ticket file and a dues check are not built (decisions file, section 18).

Results (`application/results.py`, `domain/results.py`, table `examinations_result`, migration `ex_0008`): `computeResults`, `submitResultsForApproval`, `publishResults`, `listResults`, `listMyResults` and `reviseResult` run the results flow: computed, `pending_approval` in `platform/workflow` (chain `examinations.results`, entity `examinations.result_set`; the outcome arrives as `workflow.request.approved` or `.rejected`), approved, published; a revision adds a version. Without the chain the module answers "Approval not set up" and publication stays blocked. The rules are in the decisions file, sections 17 and 22.

Exam scheduling, hall tickets, evaluation, results, transcripts.

## Scope
Runs the examination lifecycle of an organisation: exam cycles, assessment and grading schemes, papers, sessions, candidates
and eligibility, hall tickets, duties, mark entry, moderation and results. What it does not own (student and staff identity,
academic catalogue, attendance, fees, files) is in [docs/prd.md](docs/prd.md) section 3.

## Backend foundation
Under `backend/src/eos_examinations/`:

| Layer | What it holds |
|---|---|
| `domain/` | Rules independent of FastAPI and SQLAlchemy: `cycles` (lifecycle, FR-1), `grading` (FR-3), `assessment` (FR-2, activation supersedes), `papers` (FR-4, marks pipeline), `sessions` (FR-5, FR-6 and duties, FR-9) |
| `infrastructure/` | `models.py` (11 `examinations_` tables, all with `organisation_id`) and `repository.py` (every query goes through `eos_core.db.scoped`) |
| `application/` | `access.py` (the 43 permission keys of `contracts/permissions.yaml`, checked by a test) and `errors.py` |
| `api/` | `deps.py`: token authentication and `require()`; `router.py`: the grading-scheme, assessment-scheme, exam-cycle, paper and session operations (24) |

Tables: `grading_scheme`, `grading_band`, `exam_cycle`, `assessment_scheme`, `assessment_component`, `exam_paper`,
`exam_session`, `session_paper`, `exam_duty`, `offering_ref` and `audit_entry`. The database itself holds one default grading
scheme per organisation, one active assessment scheme per course offering, one paper per component and cycle, a paper in at
most one session, and the rule that a duty names a session (invigilation) or a paper (evaluation, moderation), never both.

Deliberately not built, because they depend on decisions not yet taken: candidate creation, hall tickets, mark entries, results and the
registration read model (which registrations make a candidate, and the eligibility inputs), grading-band coverage (whether `max_percent` is
inclusive), department-scoped authorisation, and every event consumer except the two offering ones. See [docs/reviewer-decisions.md](docs/reviewer-decisions.md).

## Tests
Backend, from `modules/academics/examinations/backend` (a throwaway SQLite database, never a real one):
```
PYTHONPATH="src:../../../../packages/core/src:../../../../packages/testing/src" python -m pytest -q
```
(use `;` instead of `:` on Windows). The PostgreSQL row-level-security tests run only when `EXAMINATIONS_TEST_POSTGRES_URL`
points at a throwaway PostgreSQL server as a superuser.

## Migrations
```
cd modules/academics/examinations/db && alembic upgrade head
```
The database URL comes from `EOS_DATABASE_URL`, or `alembic -x url=... upgrade head`. The chain is `ex_0001`, `ex_0002` (the optional paper title) then `ex_0003` (one live duty per target), with its own
version table `examinations_alembic_version`.

## Public surface
- API: [contracts/openapi.yaml](contracts/openapi.yaml)
- Events: [contracts/events.yaml](contracts/events.yaml)
- Permissions: [contracts/permissions.yaml](contracts/permissions.yaml)

## Dependencies
See `module.yaml`. This module must not import code from any other module under `modules/`.

## Layout
| Path | Purpose |
|---|---|
| `docs/` | PRD, user stories, data model, screen list |
| `contracts/` | OpenAPI, event schemas, permission catalogue |
| `backend/` | Domain, application, infrastructure, API layers + unit tests |
| `frontend/` | Pages, components, API client + tests |
| `mobile/` | Mobile screens (optional) |
| `db/` | Migrations and seed data, own schema only |
| `config/` | `env.example`, feature flags |
| `tests/e2e` | End-to-end tests runnable in isolation |

## Porting this module to another repo
Follow [docs/architecture/module-standard.md](../../../docs/architecture/module-standard.md#portability-checklist).

## Erasure and export (DPDP, ADR-0009)
- **Starts from** `identity.user.erased` and `student-information.person.erased` (consumers in `application/consumers.py`, logic in
  `backend/src/eos_examinations/personal_data.py`). Rows are matched on the columns naming the person (`student_id`, `staff_id`,
  `person_id`, the account link), never on `*_by` columns, always within the event's organisation; the person's other id is found
  through `person_account`. Replays change nothing; each event id is recorded in `processed_event`.
- **Deleted:** the person's `person_account` rows.
- **Anonymised (set to NULL):** the override reason and the reason details of a candidate's eligibility (the reason codes stay), moderation
  remarks on marks, the revision reason of a result, the reason a hall ticket was withheld or revoked, the cancellation reason of a duty; in
  `audit_entry`, for the person's own rows, `before`, `after` and `reason` become NULL and `summary` becomes `[erased]` (actor, action, entity and
  time stay).
- **Kept, because university regulations require it:** candidate eligibility status, marks (including moderation deltas), results, grades and grade points,
  hall-ticket numbers and status, registration references, all under the subject id, which now names a tombstone.
- **Export:** `PERSON_DATA` lists every table and returns the person's rows from each (candidate, mark entry, result, hall ticket, duty,
  registration reference, person account, audit entries); what remains after an erasure is what it shows.
