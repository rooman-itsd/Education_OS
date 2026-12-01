# Changelog — lms

All notable changes to this module. Follows Keep a Changelog, semver per module.

## [Unreleased]
- The `lms-admin` description (and the PRD's role table) said the role is a default of `org-admin`. It is not: a profile role holds a module role only through `module_roles` of its dashboard
  layout, and no layout lists this one, so it is assigned to a user directly. The wording now says so (decision of 1 Dec 2026: no permission added, `org-admin.yaml` untouched,
  authorisation unchanged). Tests: `test_role_assignment.py`.

## [0.2.0]
- Per-person erasure and export (DPDP D8/D9, #148, ADR-0009). lms consumes `identity.user.erased` and
  `student-information.person.erased` (`personal_data.py`, registered in `CONSUMERS`): submission text and file
  references, quiz answers, grade feedback and change reason are removed, the author's discussion posts and threads
  become "[erased]", `member_ref.student_name` is cleared and the person's `person_account` rows are deleted; scores,
  attempts and registrations stay. Ids are widened through `person_account`. Idempotent (`processed_event`), explicit
  organisation filter. `eos.person_data` entry point gives platform/tenancy the person's rows of every table. No
  migration, no API change.
- Learners whose registrations arrive keyed by the student-information person id now see their course spaces,
  materials, submissions, quiz attempts and grades. lms consumes `student-information.person.account-linked` into a new
  `lms_person_account` read model (migration `lms_0002`, `organisation_id` and the forced `tenant_isolation` policy)
  and maps the caller's identity user id to their person id (`common.learner_ids`), falling back to the user id while
  no link is known. New submissions and quiz attempts are recorded under the person id once the account is linked, so
  they sit next to the registration in the instructor's gradebook. Module 0.1.1; no contract change.
- Enabled in `apps/backend/config/modules.enabled.yaml` (mounted at `/api/v1/lms`) and
  `apps/frontend/config/modules.enabled.yaml` (`lms.assignments-to-grade` and `lms.course-materials` on the Faculty and
  Student dashboards).
- Backend (`eos_lms`): every operation of contract 0.1.0 in domain, application, infrastructure and api layers, each
  behind its `x-permission` and narrowed to the caller's course spaces; events to the outbox in the change's
  transaction; an audit entry for every state change; request bodies and query parameters bounded (400, never a 500).
- Consumers of academic-management offering and faculty-assignment events and enrolment-registration
  course-registration and section-allocation events, filling the offering, instructor and membership read models;
  declared in `module.yaml` and the `eos.event_consumers` entry point.
- Migration `lms_0001`: sixteen tables, each with `organisation_id` and the forced `tenant_isolation` policy, in
  `lms_alembic_version`.
- Job `submit_overdue_attempts` for platform/scheduler.
- Tests: contract drift (routes, permissions, bodies, error statuses, enums), event payloads, outbox and audit in one
  transaction, the cross-tenant leak test, consumers, hostile input on every field, migrations against the models,
  and the use cases of every area.
- Widgets `lms.assignments-to-grade` (Faculty) and `lms.course-materials` (Student), built on `@eos/ui-kit`, with
  tests.
- `docs/data-model.md`, `docs/integration-points.md`; README backend, frontend and "Assumptions to revisit".
- PRD (`docs/prd.md`) and contracts for course spaces, content units, materials, assignments,
  submissions, quizzes, quiz attempts, coursework grades and feedback, discussions, gradebook and
  reports, with endpoints for the assignments-to-grade and course-materials widgets. Published
  events proposed pending consumer confirmation; consumed events pending owner confirmation.
- Module scaffolded.
