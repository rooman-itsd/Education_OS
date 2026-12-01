# audit

**Domain:** platform
**Kind:** platform
**Status:** in-progress

Immutable, append-only audit log for every state-changing action.

## Scope
- **Responsible for:** Permanent, append-only recording of intentional state changes across all modules (`who, when, what entity, before/after values`); tenant-isolated queries via RLS; cross-org read tracking for super admins; legal redaction tombstones; compliance exports; retention window pruning.
- **Explicitly NOT:** Application/diagnostic logs (Sentry/structlog), event delivery buffers (`platform/event-bus`), analytics or reporting (`platform/reporting`), row-level CDC replication, live system of record for domain data, or binary document storage (`platform/documents`).

## How records arrive
- **From the outbox.** `application/consumers.py` is published on event-bus's `eos.event_consumers` entry point and
  records every event in its `AUDITED` list (tenancy lifecycle and super admin operations, identity users,
  billing subscription and invoice state, workflow decisions, documents, report runs and exports) as one record
  in the event's organisation: `module` and `action` from the event name, the event's actor and time, the
  payload as `after`. Idempotent on the event id. Keys that look like secrets, keys that name a contact detail
  (`email`, `phone`, `mobile`) and any string that contains an email address are dropped and named in
  `context.dropped_keys` (a record cannot be edited, so an address stored in one could never be erased). An event
  raised while a super admin impersonated the actor carries `impersonated_by` on its envelope, recorded as
  `context.impersonated_by` (security review N3); `actor` stays the impersonated user. Anything else that fails raises, so the relay retries and finally dead-letters.
- **Super admin operations** (`SUPER_ADMIN_ACTIONS`: approve, package change, suspend, archive, export, deletion
  request, restore, purge, impersonation) also get a platform-level record (`organisation_id` null,
  `context.organisation_id` set), which `audit.super-admin-actions` reads.
- **Directly**, in the caller's transaction, through `service.record()` or `POST /records` (role `service`).
- **Retention:** the scheduled platform job `audit.prune` (daily, 02:30 UTC) runs `service.prune()`, which on
  PostgreSQL calls `audit_prune()`.

## Immutability, at the database
- The API's role (`eos_app`) may only INSERT and SELECT on `audit_record` (migration `audit_0002`, re-applied by
  `infra/docker/db-roles.py` on every deploy). The immutability trigger also refuses UPDATE, DELETE and TRUNCATE to
  anyone but the table owner, a superuser included.
- `audit_prune(cutoff)`: retention, SECURITY DEFINER, executable by `eos_app`, never younger than 2555 days.
- `audit_redact(record_id)`: a single legal erasure, SECURITY DEFINER, owner only (database maintenance).
- `audit_redact_organisation(org)`: after a purge, tombstones that organisation's records (executable by
  `eos_app`, refused while the organisation exists); run on `tenancy.organisation.purged`.
- `audit_redact_person(org, person)` (migration `audit_0003`; DPDP gaps D9 and D19, [ADR-0009](../../docs/architecture/adr/0009-per-person-export-and-erasure.md)):
  tombstones every record of the organisation, and every platform-level copy about it, whose `entity_id` is the
  person's id or whose `before`/`after` holds the id as a value at any depth. Same tombstone as the purge (payloads
  removed; actor, action, entity, summary, context and time kept). Executable by `eos_app`; refused unless the id is an
  erased `identity_user` (status `erased`) or an erased `student_information_person` (`erased_at` set) of that
  organisation. Run on `identity.user.erased` and `student-information.person.erased` (for the person id, and for the
  linked account only if that account is erased too); audit then appends one `audit` / `person.redacted` record with
  the count. The records of the erasure itself (`identity` `user.erased`, `student-information` `person.erased`,
  `audit` `person.redacted`) hold ids only and are kept, so the trail shows that the erasure happened. Not redacted:
  `summary` and `context`, which the trigger keeps (a module writing through `POST /records` keeps names out of
  both), and records where the person was only the actor.
- Deployment requirements: migrations run as the owner (`infra/docker/migrate.sh` does), and `db-roles.py`'s
  `APPEND_ONLY` must keep listing `audit_record`.

## Public surface
- API: [contracts/openapi.yaml](contracts/openapi.yaml)
- Events: [contracts/events.yaml](contracts/events.yaml)
- Permissions: [contracts/permissions.yaml](contracts/permissions.yaml)

## Dashboard Widgets
- `audit.recent-activity`: Displays recent organization-scoped audit records for administrators.
- `audit.super-admin-actions`: Displays platform-level audit records: super admin operations on organisations (from tenancy's events, see above) and audit's own `audit_trail.read` cross-organisation access trail.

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
Follow [docs/architecture/module-standard.md](../../docs/architecture/module-standard.md#portability-checklist).
