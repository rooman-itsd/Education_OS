# Changelog — audit

All notable changes to this module. Follows Keep a Changelog, semver per module.

## [Unreleased]
- Records identity's privacy events: `identity.notice.acknowledged`, `identity.data_request.submitted` and
  `identity.data_request.closed` (DPDP gap D16, #148). Ids, the notice version and the request type only.
- One erased person's trail is redacted (DPDP gaps D9 and D19, #148; ADR-0009). Migration `audit_0003` adds
  `audit_redact_person(org, person)`, SECURITY DEFINER and executable by `eos_app`, with the trigger and tombstone of
  the organisation purge unchanged; it refuses unless the person is an erased identity user or an erased
  student-information person of that organisation. audit consumes `identity.user.erased` and the new
  `student-information.person.erased`: it redacts the records whose entity or payload names the id, records the event,
  and appends `audit` / `person.redacted` with the count (no id in its payload). Also records `tenancy.person.exported`
  (the per-person export, ids and counts).
- Records three student-information events: `person.status-changed`, `person.account-linked` and
  `person.guardian-consent-changed` (DPDP gap D7, #690). Not `person.created` or `person.updated`, which carry names that
  an append-only record could never erase, and not the id-card events, which carry the card number.
- Records `workflow.step.overdue` in `AUDITED` (declared in `contracts/events.yaml` and `module.yaml`), matching `platform/workflow`'s expectation that SLA escalations are recorded in the audit trail.
- Impersonated actions name the super admin (security review N3, #672). The consumer records the envelope's
  `impersonated_by` as `context.impersonated_by`, as `POST /records` already did from the token: until now a record
  written from an event under impersonation named only the impersonated user.
- Records identity's new user events: `identity.user.updated`, `identity.user.disabled`, `identity.user.enabled` and
  `identity.user.erased` (DPDP gap D10, #148). Their payloads carry ids and field names only, never a name or address.
- Contact details never reach an immutable record (review of #434). `tenancy.organisation.registered` carries
  `admin_email` and the consumer stored the payload verbatim in `after`; a record cannot be edited or deleted, so the
  address could never be removed on a DPDP erasure request. The consumer now drops a key that names a contact detail
  (`email`, `phone`, `mobile`, in any spelling) and any string value that contains an email address, under any key
  and at any depth, including items of a list. The record keeps the key's name in `context.dropped_keys`, never the
  address. Tested for every one of the audited events, in the organisation's record and in the platform copy.
- Tamper protection at the database (#317 follow-up, audit finding A3). Migration `audit_0002`:
  - the API's role `eos_app` loses UPDATE, DELETE and TRUNCATE on `audit_record` (INSERT and SELECT only);
    `infra/docker/db-roles.py` re-applies this after its grants on every deploy (`APPEND_ONLY`);
  - retention runs through `audit_prune(cutoff)` (SECURITY DEFINER, granted to eos_app), which refuses a cutoff
    younger than the 2555-day floor; `prune()` calls it on PostgreSQL;
  - `audit_redact(record_id)` (SECURITY DEFINER, owner only) writes a tombstone and nothing else;
  - the trigger allows a delete or a tombstone only as the table owner: setting `audit.pruning` no longer lets
    any session delete a chosen record, and a "redaction" can no longer write arbitrary before/after values.
- A purged organisation's trail is kept with its payloads redacted (decision on #317): on
  `tenancy.organisation.purged`, `redact_organisation()` tombstones its records and the platform-level copies about
  it, through `audit_redact_organisation(org)` (SECURITY DEFINER, granted to eos_app, refuses while the
  organisation still exists). tenancy's purge leaves `audit_record` alone (#450).
- Audit is fed by the outbox (#317 follow-up). Nothing called `record()` outside this module and audit consumed no
  events, so the store and both widgets stayed empty. `application/consumers.py` (entry point
  `eos.event_consumers`) records 32 state-change events from tenancy, identity, billing, workflow, documents and
  reporting, idempotent on the event id, with the event's actor and time (`record()` takes `occurred_at`). Super
  admin operations also get a platform-level record for `audit.super-admin-actions`. Secret-looking payload keys
  are dropped and named in `context.dropped_keys` rather than refusing the record.
- Retention runs: the platform job `audit.prune` (`30 2 * * *`, entry point `eos.scheduler_jobs`) consumes
  `scheduler.job.due`, runs `prune()` and reports `audit.job.finished`. `prune()` existed but nothing ran it.
- `contracts/openapi.yaml`: append a record, search, read one, full history of an entity,
  and a per-organisation compliance export. No PUT, PATCH or DELETE on a record: immutability
  is enforced by the absence of the endpoints, not by convention.
- Writes are idempotent on `client_token`, so a retried request cannot double-record.
- `contracts/events.yaml`: `audit.export.ready`, `audit.record.redacted`,
  `audit.retention.pruned`. Audit is a sink and re-publishes nothing it records.
- `contracts/permissions.yaml`: `audit:record:write|read|export`, plus super-admin
  `platform:audit:read` and `platform:audit:redact`. Applied role-id rule: dropped dead
  `audit-reader` and `audit-officer` blocks; granted `audit:record:read` and `audit:record:export`
  to `org-admin`. Cross-organisation reads are themselves audited.
- Widgets: `audit.recent-activity` for Organisation Admin and `audit.super-admin-actions` for Super Admin.
- `docs/prd.md`: the four places immutability is enforced, the one deliberate redaction
  exception, retention rules, and the scope boundary against logs, reporting and event-bus.
- `depends_on` narrowed to `identity` only, with the reason recorded: audit must stay writable
  when the rest of the platform is not.
- Module scaffolded with models, migrations, API, widgets and tests.
