# ADR-0009: Per-person export and erasure across modules (DPDP D8, D9, D19)

- **Status:** proposed (the lead decides)
- **Date:** 2026-11-30
- **Deciders:** Faizan (lead), Himanshu (platform); module owners for their modules

## Context
The DPDP pass ([dpdp-pass-2026-11.md](../dpdp-pass-2026-11.md), #148) found that the platform can export and erase a
whole organisation but not one person. A data principal may ask the institution for a summary of what is held about
them (s.11, gap D8) and for its erasure (s.12(3), gap D9); the audit trail keeps names in its payloads for seven years
with no way to redact one person's (gap D19).

What exists:

- **Organisation export and purge** (`platform/tenancy`, `eos_tenancy/application/tables.py`) need no module code: every
  table that carries `organisation_id` is found from the database and exported or deleted by that column.
- **Audit** is append-only. Its only sanctioned changes are a retention prune and a tombstone (`before` and `after`
  NULL, `redacted` true, every other column unchanged), enforced by a trigger, with the application role holding no
  UPDATE or DELETE. A purged organisation's trail is tombstoned through `audit_redact_organisation(org)`, a SECURITY
  DEFINER function that refuses while the organisation still exists, called on `tenancy.organisation.purged`.
- **identity** erases a user (#685): the row becomes a tombstone and `identity.user.erased` asks every module to
  erase what it holds for the id.
- **Modules never import each other** (ADR-0003). Platform services find module code through entry points:
  `eos.event_consumers` (event handlers), `eos.scheduler_jobs`, and `eos.search_documents`, where platform/search
  collects each module's documents through a provider the module registers.

A whole-organisation operation can be generic because "every row of the organisation" is one column. "Everything
about one person" is not: a person appears as `person_id` in one module, `student_id` or `applicant_user_id` in
another, by name in cached copies (`student_name`, `person_name`), and the right treatment differs (a fee receipt must
keep its amount for GST; a hostel visitor's name can go).

## Decision

### 1. The person keys
A person is named by up to two ids, both UUIDs:

- the **person id**, `student_information_person.id`, which most modules hold as `person_id` or `student_id`;
- the **user id**, `identity_user.id`, the sign-in account, held as `user_id`, `applicant_user_id`, or as `student_id`
  where a module keyed a learner on the account before it knew the person (lms, timetable-attendance and examinations
  map one to the other from `student-information.person.account-linked`).

Because both are UUIDs, a module may match either against its subject columns without confusing key spaces.

### 2. Erasure is a fan-out by event, owned by each module
Two events start an erasure. Both are published by the system of record, after it has anonymised its own row:

| Event | Published by | Payload |
|---|---|---|
| `identity.user.erased` (exists, #685) | `DELETE /identity/users/{id}` | `user_id`, `erased_at` |
| `student-information.person.erased` (new) | `DELETE /student-information/people/{id}` | `person_id`, `identity_user_id` (the account linked at erasure, or null), `erased_at` |

Every module that holds personal data consumes both (`eos.event_consumers`) and, for the ids in the payload
(`user_id`; or `person_id` and `identity_user_id`), anonymises or deletes its rows **in the event's organisation
only**:

- **Anonymise** rows other records depend on (an invoice, an attendance mark, a loan): names become the tombstone
  `Erased person`, free text that can describe the person (notes, reasons, remarks, contact details, addresses) becomes
  NULL, and the id column is **kept**, since it now names a tombstone in identity or student-information and nothing
  else.
- **Delete** rows that exist only to hold the person's data and that nothing references (a hostel visit log entry,
  a reservation, a cached member copy).
- **Keep what the law requires**, and say so in the module's README: fees-accounts keeps amounts, dates, invoice and
  receipt numbers (GST and accounting records) but drops the name and payment-instrument details; examinations keeps
  marks and results (university regulations); grievance and RTI keep what the POSH Act and RTI Act need.

A handler is idempotent (delivery is at-least-once): replaying the event changes nothing more, and an erasure of a
person a module never knew is a no-op. A module that has not been updated yet simply has no consumer, so the event
does nothing there; each module's PR can land in any order.

Erasing the student record (`DELETE /people/{id}`) and erasing the account (`DELETE /identity/users/{id}`) are two
requests, because they are two different things an institution may be asked for (a staff member leaves but their
learner record stays; a learner record is erased while the account is already gone). A complete erasure of a student
is both.

### 3. Audit redacts the person's records (D19)
audit consumes both events. It records the event as usual, then tombstones every record of the organisation (and every
platform-level copy about the organisation) whose `entity_id` is the erased id or whose `before` or `after` payload
holds the id as a value at any depth. The mechanism is the organisation purge's, unchanged: the same trigger, the same
tombstone (`before` and `after` NULL, `redacted` true; actor, action, entity, summary, context and time kept), through a
new SECURITY DEFINER function `audit_redact_person(org, id)` executable by the application role. It refuses unless the
id is an erased identity user (`identity_user.status = 'erased'`) or an erased student-information person
(`student_information_person.erased_at` set), so it cannot blank the trail of anyone who has not been erased. audit
then appends one record, `audit` / `person.redacted`, whose payload holds the number of records redacted and the
triggering event, never the id (which stays in `entity_id`).

Not redacted: a record's `summary` and `context`, which the trigger keeps (event-fed records have no summary; module
records written through `POST /records` should keep names out of both), and records where the person was only the
actor.

### 4. Export is a synchronous collector in tenancy, with module contributors
`platform/tenancy`, where the organisation export lives, answers `GET .../people/export?person_id=&user_id=`
(super admin under `platform:organisation:export`; the organisation's admin under a new `tenancy:person:export`) with
one JSON document about one person in one organisation:

- **Module contributions.** A module registers on a new entry-point group, `eos.person_data`, a mapping with
  `tables` (every table it owns) and `export(db, organisation_id, ids) -> {table: [row, ...]}`, where `ids` is the set
  of the person's ids. The module decides which of its rows are the person's (only the subject's own rows, never rows
  where the person merely acted on someone else) and returns them JSON-ready. student-information also registers
  `resolve(db, organisation_id, ids) -> ids`, which adds the linked account for a person id and the person for a user
  id, so the caller may name either.
- **Everything else is found generically**, as the organisation export does: in every table that carries
  `organisation_id` and is not claimed by a contributor, the rows of the organisation whose subject column
  (`person_id`, `student_id`, `user_id`, `identity_user_id`, `applicant_user_id`, and the like) holds one of the
  person's ids, secrets redacted. So every module is covered from day one, and a module's contributor only makes its
  part precise (its subject row keyed by `id`, names held in JSON, rows the generic columns miss).
- The document lists each section's source (`module` or `generic`), and `tenancy.person.exported` records who exported
  whom (ids and counts only).

Running the export after an erasure is how an institution verifies it: what remains is what the law keeps.

## Consequences
- An institution can answer s.11 and s.12(3) requests with two calls (export; erase the person and, if asked, the
  account), without a platform release per module.
- Each module owns the meaning of its data: what to delete, what to anonymise, what the law keeps. That needs one PR
  per module; the generic export covers modules without a contributor, but **erasure in a module without a consumer
  does nothing**, so the follow-up table below is the list of modules that cannot yet erase a person.
- A late event can write a cached name back. Delivery is unordered: an event published before the erasure (say
  `enrolment-registration.course-registration.confirmed` carrying `student_name`) and delivered after it re-creates
  the copy. The erasing module's own row is already a tombstone, so later events carry the tombstone, but an in-flight
  one does not. Mitigation now: run the export once the relay is idle and erase again (idempotent). Fix later: a
  per-module erased-person marker that refuses names for an erased id.
- Backups keep erased data for up to 8 weeks (`infra/backup-dr/README.md`); a restore must replay the erasures, as it
  must replay organisation purges.
- Module entry points need the module's package reinstalled to be found (`pip install -e`), as for the other groups;
  the host's build does this.

## Alternatives considered
- **One generic erasure in tenancy over subject columns** (as D9 first proposed). Rejected: a generic job cannot know
  which columns are free text about the person, which rows the law keeps, or which rows other rows depend on; it would
  either delete too much (GST records) or too little (names in JSON, notes, cached names).
- **Export by event fan-out** (tenancy publishes `person.export_requested`, each module answers with an event holding
  its rows). Rejected: the person's data would travel through the outbox (kept 30 days) and audit records every
  audited event's payload for seven years, the opposite of what an erasure needs; it also needs a store to collect the
  answers and a timeout for modules that never answer. The entry-point collector is synchronous, keeps the data in
  the request, and is the pattern platform/search already uses.
- **Deleting audit records of the person.** Rejected: the trail must show that something happened, by whom and when
  (accountability, s.8); the tombstone keeps that without the personal data, as for a purged organisation.

## Status of the modules
First wave (data-map priority), each PR independent of the others and harmless before the rest land:

| Area | PR | What |
|---|---|---|
| platform/tenancy | #772 | per-person export collector, `eos.person_data` group, generic subject-column scan, `tenancy:person:export` |
| platform/audit | #774 | `audit_redact_person`, consumer of both erasure events, `person.redacted` record |
| student-information | #761 | `DELETE /people/{id}`, `student-information.person.erased`, contributor and resolver |
| admissions | #767 | application anonymised, documents deleted, decision record kept |
| enrolment-registration | #763 | cached name and reasons anonymised, enrolments and roll numbers kept |
| fees-accounts | #771 | names, instrument details and reasons removed; amounts, numbers, dates kept (GST, accounting) |
| hostel | #764 | visits deleted; allocations, leave and incidents anonymised |
| library | #766 | reservations deleted (held copies passed on), member, loans and fines anonymised |
| transport | #765 | passes anonymised, a driver's licence and phone removed |
| lms | #769 | submissions, answers, feedback and posts blanked, scores kept, account link deleted |
| timetable-attendance | #768 | remarks and change reasons blanked, statuses kept (exam eligibility) |
| examinations | #770 | reasons blanked, marks and results kept (university regulations) |

Follow-up: the modules below hold personal data and have **no erasure consumer yet** (the generic export already
covers their subject columns). Each needs the same PR: consume `identity.user.erased` and
`student-information.person.erased`, anonymise or delete the tables listed, contribute to `eos.person_data`, and the
four tests (personal fields gone and others untouched, idempotent replay, other organisations untouched, the export
holds only the person's rows).

| Module | Tables with the person's data (personal columns) | Key |
|---|---|---|
| academics/academic-management | `roster_entry` (`student_name`) | `person_id` |
| campus-life/alumni | `alumnus` (`full_name`, `email`, `phone`, LinkedIn, employer, city, notes); `mentoring_assignment` (`student_name`), session notes | alumnus record (link by email or user id); `student_id` |
| campus-life/placement-career (not enabled) | `application` (`student_name`, CGPA, backlogs, CTC) | `student_id` |
| facilities/facility-booking | bookings (booked by/for, notes) | user id |
| facilities/inventory-equipment | `loan` (`borrower_id`, purpose, damage notes); movements (issued to) | `borrower_id` |
| facilities/maintenance | tickets (reporter, description, photos, rating, feedback) | reporter id |
| facilities/asset-management | `asset` (`custodian_id`), verifiers, disposal recipient | user id |
| finance-operations/hr-payroll | `employee` (`name`, `email`, `phone`, `date_of_birth`, bank and PAN digits, exit reason); `payslip` (`employee_name`); `leave_request` (reason); `appraisal` (self review, ratings); `service_record` | `user_id` → `employee_id` |
| finance-operations/e-office | `file_holder` (`user_id`); notes (text, author); `dispatch` (`addressee`, `address`, `email`); receipts (sender) | user id |
| finance-operations/procurement | `vendor` (`contact_name`, `email`, `phone`, `address`, PAN) | vendor (a sole proprietor; by request, not by person id) |
| finance-operations/budget-grants | `investigator` (`user_id`) | `user_id` |
| governance/grievance | `case` (`complainant_id`, `respondent_person_id`, description), proceedings, appeals; `committee_member` (`person_id`) | `complainant_id`, `respondent_person_id` (law keeps the case: POSH Act) |
| governance/rti | `request` (`applicant_name`, `applicant_address`, `applicant_email`, `applicant_phone`) | by request (RTI applicants are not users) |
| governance/iqac-accreditation, regulatory-reports | `response`, `action_item`, `filing` (`owner_id`) | user id |
| practice/field-training | `placement` (`trainee_id`, `trainee_name`, `supervisor_name`), log entries, reflections; `site` contacts | `trainee_id` |
| practice/portfolio | items (owner, description, media), reviews, scores | owner id |
| practice/productions | `role` (`user_id`, notes, reason) | `user_id` |
| practice/projects | `member`, `guide` (`person_id`), submissions | `person_id` |
| practice/selection-process | candidates (person id), panel scores and comments | person id |
| practice/skill-progress | `assessment` (`learner_id`, feedback, evidence URLs) | `learner_id` |
| sports/athlete-performance | `athlete` (`full_name`, `date_of_birth`, gender, `user_id`, `student_id`); `result`, `assessment`, `clearance` (medical) | `user_id`, `student_id` → `athlete_id` |
| sports/sports-nutrition-health | `health_record`, `injury`, `appointment`, `plan` (clinical notes, weight); `athlete_link` | `athlete_link.user_id` → `athlete_id` |
| sports/tournament-events | `entry`, `official` (`name`, `user_id`), `logistics` (contact person); `athlete_link` | `user_id` |
| sports/training-video-analysis | videos, `annotation_athlete`, `session_attendee`; `athlete_link` | `athlete_link.user_id` → `athlete_id` |
| support/helpdesk | `ticket` (`requester_id`, description, attachments, rating, feedback), comments | `requester_id` |
| support/incident-management | incidents and problems (reporter, lead, responders, timeline text) | user id |
| support/knowledge-base | `feedback` (`person_id`, comment); `view_seen` reader key | `person_id` |
| support/amc-vendor-support | `contract.vendor_contacts` (JSON) | by request |
| platform/workflow | `workflow_request` (requester id and name, description), `workflow_action` (actor name, comments) | user id |
| platform/notification | `notification_message` (recipient address, user id, rendered body) | user id (D14 prunes history) |
| integrations (not enabled) | digilocker `issued_document`, external-university-portals `exchange`, video-conferencing `attendance`, nad `lodged_award` | person id |

Every module also keeps its own `audit_entry` (actor, action, entity, sometimes before/after snapshots and a reason);
a module's erasure consumer should tombstone its own `audit_entry` payloads for the person the same way.
