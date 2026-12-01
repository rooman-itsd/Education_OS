# scheduler

**Domain:** platform
**Kind:** platform
**Status:** in progress — schedules, the tick, run history, operator API

Jobs, cron, reminders and alert dispatch.

## Scope
Work on a clock: nightly jobs, reminders, expiries. Scheduler owns *when*; the module that declared a job owns
*what*. It never imports that module: a due job is handed over as `scheduler.job.due` through event-bus, and
the module reports back with `<module>.job.finished`. It is not a queue for work offloaded from a request
(`arq` inside the module), and it does not send reminders itself (`platform/notification`). Design and open
questions: [docs/prd.md](docs/prd.md).

## Declaring a job

```toml
# <your module>/backend/pyproject.toml
[project.entry-points."eos.scheduler_jobs"]
billing = "eos_billing.application.jobs:JOBS"

[project.entry-points."eos.event_consumers"]
billing = "eos_billing.application.consumers:CONSUMERS"
```

```python
# eos_billing/application/jobs.py
JOBS = {
    "billing.expire-trials": {
        "scope": "platform",  # once per deployment; "organisation" runs per academy
        "default_cron": "15 0 * * *",  # a platform job with a default gets a UTC schedule automatically
        "idempotent": True,  # required: delivery is at-least-once
        "description": "Trials past their end go read-only or suspended.",
    },
}


# eos_billing/application/consumers.py
def on_job_due(db, event):
    if event.payload["job"] != "billing.expire-trials":
        return
    expired = expire_trials(db)
    publish(
        db,
        "billing.job.finished",
        event.organisation_id,
        {"run_id": event.payload["run_id"], "outcome": "succeeded", "detail": f"{expired} trials expired"},
    )


CONSUMERS = {"scheduler.job.due": on_job_due}
```

A handler that raises is retried by the relay; one that never reports is failed after
`SCHEDULER_RUN_TIMEOUT_S`. Only the module that owns a job can close its run.

## What this release provides

| Piece | State |
|---|---|
| Cron in an explicit timezone (`*`, numbers, ranges, lists, steps; day-of-month OR day-of-week; daylight-saving gaps and repeats) | built, 17 tests |
| The tick: fire due schedules (FOR UPDATE SKIP LOCKED on Postgres), catch-up once or never within a horizon, overlap refused and announced, unknown or non-idempotent jobs failed visibly | built, tested |
| Runs: started by the tick or "run now", closed by the owner's report or the timeout; `scheduler.run.succeeded|failed|skipped`; history pruned after `SCHEDULER_RUN_RETENTION_DAYS` | built, tested |
| Default UTC schedules for platform jobs that ship a `default_cron`: seeded once per job (`scheduler_seeded_default`, keyed on the job), so schedulers starting together create one, and a default an operator deleted stays deleted | built, tested; concurrent start-ups on PostgreSQL |
| Operator API: jobs, schedules, run now, runs; cross-tenant leak test | built, tested |
| `python -m eos_scheduler` (no Redis) and `arq eos_scheduler.worker.WorkerSettings` | the loop runs in tests; the arq worker is wired but has not run against Redis |
| The whole path through the host: tick → relay → owning module → report → relay → run closed | `apps/backend/tests/test_scheduled_job_chain.py`, also on PostgreSQL as `eos_app` |

## Default schedules for organisation-scoped jobs

A job that runs once per organisation and ships a `default_cron` (timetable-attendance: `*/15 * * * *` class generation, `*/5 * * * *` session
closure) gets a schedule **per organisation**, once, without anyone creating it:

- **Existing organisations:** at start-up the scheduler lists the active organisations from the `eos.active_organisations` entry point
  (tenancy publishes it; the scheduler may not import tenancy) and seeds each one's defaults (`Ticker.seed_organisation_defaults`).
- **New organisations:** the scheduler consumes `tenancy.organisation.activated` and seeds that organisation.
- **Idempotent:** "seeded" is recorded in `scheduler_seeded_organisation_default` (job, organisation; migration `scheduler_0003`) before the
  schedule is made, so concurrent seeders create one, a default an organisation deleted does not come back, and an operator's own schedule for the
  job is kept. A job must be organisation-scoped, idempotent and have a `default_cron` to be seeded.
- **Time zone:** the schedule takes the organisation's IANA zone (`eos_core.organisation`), or UTC when it has none. The cadences above are every few
  minutes, which no zone changes; a job with a wall-clock cadence ("every day at 02:00") should not be seeded until an organisation without a zone is handled.
- A schedule keeps the zone it was created with; changing the organisation's zone later does not move it.

## What this release does NOT do

1. **Modules that declare jobs:** billing, audit, notification, workflow, integration-hub and timetable-attendance (class
   generation and session closure). A module's job only runs once a schedule exists for it.
2. **Whether the loop runs in a deployment is a deployment fact this repository cannot show.** `infra/docker/docker-compose.api.yml`
   defines the `scheduler` and `relay` services (`python -m eos_scheduler`, `python -m eos_event_bus`), and
   `apps/backend/tests/test_scheduled_job_chain.py` proves the path in code (tick, relay, owning module, report, run closed). Whether those
   containers are up on a given host needs someone with access to look at it.
3. **No audit record** of creating, changing or running a schedule: `platform/audit` is not built yet, so these
   are recorded on the `eos.scheduler.audit` log.
4. **`scheduler.run.skipped` is raised for overlap only.** Missed windows beyond the catch-up horizon, or with
   `catch_up: never`, are logged, not announced.
5. **No Super Admin widget** yet.

## Configuration

Every key is in [config/env.example](config/env.example), prefixed `SCHEDULER_`, each bounded.

## Tests

```
pytest platform/scheduler/backend/tests -q
```

## Public surface
- API: [contracts/openapi.yaml](contracts/openapi.yaml)
- Events: [contracts/events.yaml](contracts/events.yaml)
- Permissions: [contracts/permissions.yaml](contracts/permissions.yaml)

## Dependencies
See `module.yaml`. This module must not import code from any other module under `modules/`.

## Porting this module to another repo
Follow [docs/architecture/module-standard.md](../../docs/architecture/module-standard.md#portability-checklist).
