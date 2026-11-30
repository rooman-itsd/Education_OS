# Changelog — hostel

All notable changes to this module. Follows Keep a Changelog, semver per module.

## [Unreleased]

## [0.3.0]
- Erasure and export (DPDP s.11, s.12(3); ADR-0009): consumes `identity.user.erased` and
  `student-information.person.erased` and erases or anonymises what the module holds about the person;
  contributes the person's rows to the per-person export (`eos.person_data`). No API or schema change.

## [0.2.0 and earlier]
- Module scaffolded.
- Contracts proposed: hostels and rooms, room requests and allocation with check-in and check-out, mess menu,
  leave requests, visitor log, discipline incidents, notices, and the self-service endpoints behind the
  Student widget `hostel.notices`; events; permissions and roles.
- PRD (`docs/prd.md`).
- Contract 0.2.0: gate pass. Security records a resident leaving and returning on an approved leave request
  (`POST /leave-requests/{id}/gate-out` and `/gate-in`, leave status `out`, event `hostel.leave.departed`,
  permission `hostel:gate:record` for `hostel-security` and `hostel-warden`; security may list leave requests).
- Permissions: the profile role `student` gets `hostel:self:read` and `hostel:self:request`, so students need no
  hostel-specific role. `hostel-resident` stays for residents who are not students.
- Backend (`eos_hostel`): every operation of contract 0.2.0 in domain, application, infrastructure and api layers;
  events to the outbox; an audit entry for every state change; the daily overdue-leave job. Ids in request bodies
  must be uuids (422 otherwise).
- Migration `hostel_0001`: nine tables, each with `organisation_id` and the row-level-security policy.
- Tests: domain rules, every user-story area, the gate pass, real `student` tokens, the cross-tenant leak test,
  and the migration against the models.
- Widget `hostel.notices` for the Student dashboard, built on `@eos/ui-kit`, with tests.
- Registered in the apps: `campus-life/hostel` in `apps/frontend/config/modules.enabled.yaml` (#233); the API mounts
  it through the module loader driven by `apps/backend/config/modules.enabled.yaml` (#258).
