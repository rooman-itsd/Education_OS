# hostel

**Domain:** campus-life
**Kind:** feature
**Status:** in-progress (contract 0.2.0 reviewed; backend, migrations, tests and the `hostel.notices` widget merged;
registered in `apps/frontend` (#233); the API mounts it through the module loader (#258))

Room allocation, mess, visitors, discipline and fee linkage.

## Scope
Owner: Tejaswini (@tejaswini-rooman). Requirements: [docs/prd.md](docs/prd.md).

**In scope:** hostels, rooms and beds; room requests, allocation, check-in and check-out; mess menu;
leave requests as gate passes (security records departure and return); visitor log; discipline incidents; notices to residents. Publishes allocation
events that fees-accounts may use to raise hostel fee invoices.

**Not in scope:** charging and collecting hostel or mess fees (fees-accounts), mess inventory and
purchasing (inventory-equipment, procurement), room repairs (maintenance), guest-room booking
(facility-booking).

## Public surface
- API: [contracts/openapi.yaml](contracts/openapi.yaml)
- Events: [contracts/events.yaml](contracts/events.yaml)
- Permissions: [contracts/permissions.yaml](contracts/permissions.yaml)
- Dashboard widget: `hostel.notices` (Student dashboard), exported from `frontend/src/widgets/index.ts`


## Dependencies
See `module.yaml`. This module must not import code from any other module under `modules/`.

What it needs from the host repo:
- `packages/core` (`eos_core`): database base and tenant scoping, row-level-security policy, token checks,
  permission catalogue, outbox for events. `packages/testing` for the cross-tenant leak test.
- `packages/ui-kit` for the widget. No platform service is called directly yet: events go to the outbox, and
  the overdue-leave job (`backend/src/eos_hostel/application/jobs.py`, `flag_overdue_leave`) waits for
  `platform/scheduler` to call it daily.
- The API router is `eos_hostel.api.router:router`, mounted under `/api/v1/hostel` by the module loader from
  `apps/backend/config/modules.enabled.yaml` (#258). The widgets are registered from
  `apps/frontend/config/modules.enabled.yaml` (#233).

## Erasure and export (DPDP, ADR-0009)
- Consumes `identity.user.erased` and `student-information.person.erased` (the latter once it ships); matches the
  event's person id and linked account id against `person_id`, never against `recorded_by`, `decided_by`, `warden_ids`.
- **Deleted:** the person's visits (the visitor log exists only for the resident and their visitor; nothing refers to it).
- **Anonymised:** allocations keep room, bed, dates and status (occupancy history) and lose name and notes;
  leave requests keep dates, status and gate times and lose name and contact phone, destination and reason become
  `[erased]`, the warden's decision reason is cleared.
- **Kept:** discipline incidents are safety records, so category, dates and status stay; description becomes
  `[erased]` and action taken is cleared. Audit entries hold ids and actions only, so they stay unchanged.
- Idempotent: replaying an event or erasing twice changes nothing more. The export (`eos.person_data`) returns the
  person's rows in every table (what remains after an erasure).

## Run the checks
```
pip install -e modules/campus-life/hostel/backend[test]       # into the repo .venv
cd modules/campus-life/hostel/backend && python -m pytest -q  # throwaway SQLite, never a real database
pnpm --filter @eos/hostel typecheck && pnpm --filter @eos/hostel test
cd modules/campus-life/hostel/db && alembic upgrade head      # own tables and hostel_alembic_version only
```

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
