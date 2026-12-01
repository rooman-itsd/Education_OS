"""The scheduled-job path across platform services, as the host composes them: scheduler fires a due schedule,
event-bus's relay hands `scheduler.job.due` to the module that owns the job, that module reports with
`<module>.job.finished`, and the relay hands the report back to scheduler, which closes the run.

The owning module here is a stand-in for billing; billing's own handler is billing's code."""

import uuid
from datetime import UTC, datetime, timedelta

from eos_core.db import SessionLocal
from eos_core.events import publish
from eos_core.tenant import get_current_organisation, is_bypass, platform_scope
from eos_event_bus.application.consumers import Consumers
from eos_event_bus.application.relay import Relay
from eos_event_bus.application.transport import InProcessTransport
from eos_event_bus.infrastructure.config import EventBusConfig
from eos_scheduler.application import jobs as jobs_module
from eos_scheduler.application.consumers import CONSUMERS as SCHEDULER_CONSUMERS
from eos_scheduler.application.jobs import Job
from eos_scheduler.application.ticker import Ticker
from eos_scheduler.domain.models import Run, Schedule
from eos_scheduler.infrastructure.config import SchedulerConfig
from sqlalchemy import select

JOB = "billing.expire-trials"


def _relay_until_quiet(relay: Relay) -> None:
    for _ in range(20):
        if relay.run_once().claimed == 0:
            return
    raise AssertionError("the outbox did not drain")


def test_a_due_platform_job_reaches_its_module_and_the_report_closes_the_run(client, monkeypatch):
    jobs = {JOB: Job.declare("billing", JOB, {"scope": "platform", "default_cron": "15 0 * * *", "idempotent": True})}
    monkeypatch.setattr(jobs_module, "discover", lambda: dict(jobs))
    handled = []
    tag = uuid.uuid4().hex[:8]

    def billing_on_job_due(db, event):
        if event.payload.get("job") != JOB or event.payload.get("arguments", {}).get("tag") != tag:
            return  # another schedule's run, left by an earlier test in the same database
        handled.append((get_current_organisation(), is_bypass(), event.payload["trigger"]))
        publish(
            db,
            "billing.job.finished",
            None,
            {"run_id": event.payload["run_id"], "outcome": "succeeded", "detail": "2 trials expired"},
        )

    now = datetime.now(UTC)
    ticker = Ticker(jobs, SchedulerConfig(), clock=lambda: now)
    with platform_scope(), SessionLocal() as db:
        db.add(
            Schedule(
                organisation_id=None,
                job=JOB,
                scope="platform",
                cron="15 0 * * *",
                timezone="UTC",
                arguments={"tag": tag},
                enabled=True,
                allow_overlap=False,
                catch_up="once",
                created_at=now,
                next_run_at=now - timedelta(seconds=1),
            )
        )
        db.commit()
    assert ticker.tick().fired >= 1

    consumers = Consumers({"billing": {"scheduler.job.due": billing_on_job_due}, "scheduler": SCHEDULER_CONSUMERS})
    _relay_until_quiet(Relay(InProcessTransport(consumers), EventBusConfig()))

    assert handled == [(None, True, "schedule")]  # a platform job runs once, in platform scope
    with platform_scope(), SessionLocal() as db:
        run = db.scalar(
            select(Run)
            .join(Schedule, Run.schedule_id == Schedule.id)
            .where(Schedule.arguments["tag"].as_string() == tag)
        )
        assert run.status == "succeeded" and run.detail == "2 trials expired"
        assert db.get(Schedule, run.schedule_id).last_status == "succeeded"


def test_billing_expire_trials_runs_end_to_end_with_the_installed_modules():
    """No stand-ins: the jobs and consumers the installed modules declare, billing's real handler."""
    from eos_billing.domain.models import Subscription
    from eos_event_bus.application.consumers import discover as discover_consumers
    from eos_scheduler.application.jobs import discover as discover_jobs

    org = str(uuid.uuid4())
    now = datetime.now(UTC)
    with platform_scope(), SessionLocal() as db:
        db.add(
            Subscription(
                organisation_id=org, plan_id="trial", status="trialing", trial_ends_at=now - timedelta(hours=1)
            )
        )
        db.commit()
    jobs = discover_jobs()
    assert {"billing.expire-trials", "billing.trial-reminders"} <= set(jobs)
    ticker = Ticker(jobs, SchedulerConfig(), clock=lambda: now)
    ticker.seed_platform_defaults()
    with platform_scope(), SessionLocal() as db:
        schedule = db.scalar(select(Schedule).where(Schedule.job == "billing.expire-trials"))
        schedule.next_run_at = now - timedelta(seconds=1)
        db.commit()
        schedule_id = schedule.id
    ticker.tick()
    _relay_until_quiet(Relay(InProcessTransport(discover_consumers()), EventBusConfig()))
    with platform_scope(), SessionLocal() as db:
        assert db.scalar(select(Subscription.status).where(Subscription.organisation_id == org)) == "read_only"
        run = db.scalar(select(Run).where(Run.schedule_id == schedule_id).order_by(Run.started_at.desc()))
        assert run.status == "succeeded" and "trial(s) expired" in run.detail


def test_timetable_attendance_defaults_run_end_to_end_with_the_installed_modules(client):
    """No stand-ins (approved direction H): the default schedules the scheduler seeds for an organisation from the jobs
    timetable-attendance declares, fired by the real tick, handed over by the real relay to timetable-attendance's own
    handlers, and the runs closed by their reports. Without a time zone the class-generation run is closed as *failed*, saying
    so; once the administrator sets one it succeeds. This proves the path in the host's code; whether a deployment's scheduler
    and relay processes are running is a deployment fact this test cannot show."""
    from eos_event_bus.application.consumers import discover as discover_consumers
    from eos_scheduler.application.jobs import discover as discover_jobs
    from eos_testing import register_and_login
    from eos_testing.tenancy import auth

    close, generate = "timetable-attendance.close-expired-sessions", "timetable-attendance.generate-classes"
    o = register_and_login(client, slug=f"sch-{uuid.uuid4().hex[:8]}")
    org = o["org"]["id"]
    now = datetime.now(UTC)
    jobs = discover_jobs()
    assert (
        {close, generate} <= set(jobs)
        and jobs[close].default_cron == "*/5 * * * *"
        and jobs[generate].default_cron == "*/15 * * * *"
    )
    ticker = Ticker(jobs, SchedulerConfig(), clock=lambda: now)
    assert ticker.seed_organisation_defaults([org]) == 2 and ticker.seed_organisation_defaults([org]) == 0

    seen: set[str] = (
        set()
    )  # the ticker's clock is frozen, so runs share a timestamp: tell rounds apart by run id, not by order

    def fire_and_collect() -> dict[str, Run]:
        with platform_scope(), SessionLocal() as db:
            for s in db.scalars(select(Schedule).where(Schedule.organisation_id == org)):
                s.next_run_at = now - timedelta(seconds=1)
            db.commit()
        assert ticker.tick().fired >= 2
        _relay_until_quiet(Relay(InProcessTransport(discover_consumers()), EventBusConfig()))
        with platform_scope(), SessionLocal() as db:
            runs = [r for r in db.scalars(select(Run).where(Run.organisation_id == org)).all() if r.id not in seen]
            seen.update(r.id for r in runs)
            assert len({r.job for r in runs}) == len(runs), "each job ran once in this round"
            return {r.job: r for r in runs}  # the runs of this round only

    first = fire_and_collect()
    assert first[close].status == "succeeded", first[close].detail  # nothing is open: closes zero sessions, and says so
    assert first[generate].status == "failed" and "time zone" in first[generate].detail
    set_zone = client.patch("/api/v1/tenancy/organisation", json={"timezone": "Asia/Kolkata"}, headers=auth(o["token"]))
    assert set_zone.status_code == 200, set_zone.text
    second = fire_and_collect()
    assert second[generate].status == "succeeded", second[generate].detail
    assert "class(es) generated" in second[generate].detail
