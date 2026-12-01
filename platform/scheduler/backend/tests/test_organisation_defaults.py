"""Default schedules for organisation-scoped jobs that ship a `default_cron` (timetable-attendance: class generation every 15
minutes, session closure every 5): seeded once per organisation at start (existing organisations) and when an organisation
activates (new ones), idempotently, in the organisation's IANA zone or UTC when it has none. Runs on SQLite; PostgreSQL's
composite-key race is covered by test_scheduler_postgres.py on a real server."""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from eos_core import organisation as core_organisation
from eos_core.db import SessionLocal
from eos_core.tenant import organisation_scope, platform_scope
from eos_scheduler.application import organisations
from eos_scheduler.application.consumers import CONSUMERS, ORGANISATION_ACTIVATED, on_organisation_activated
from eos_scheduler.application.jobs import Job
from eos_scheduler.application.ticker import seed_organisation
from eos_scheduler.domain.models import Schedule, SeededOrganisationDefault
from scheduler_support import JOBS, NOW, Clock, ticker
from sqlalchemy import select

CLOSE, GENERATE = "timetable-attendance.close-expired-sessions", "timetable-attendance.generate-classes"
DEFAULT_JOBS = {
    **JOBS,
    CLOSE: Job.declare(
        "timetable-attendance", CLOSE, {"scope": "organisation", "idempotent": True, "default_cron": "*/5 * * * *"}
    ),
    GENERATE: Job.declare(
        "timetable-attendance", GENERATE, {"scope": "organisation", "idempotent": True, "default_cron": "*/15 * * * *"}
    ),
}
ZONES: dict[str, str] = {}


@pytest.fixture(autouse=True)
def zones(monkeypatch):
    ZONES.clear()
    monkeypatch.setattr(core_organisation, "_lookup", lambda db, organisation_id: ZONES.get(organisation_id))
    monkeypatch.setattr(core_organisation, "_looked", True)
    yield ZONES
    ZONES.clear()


def schedules(organisation_id: str | None = None) -> list[Schedule]:
    with platform_scope(), SessionLocal() as db:
        q = select(Schedule).where(Schedule.scope == "organisation").order_by(Schedule.job)
        if organisation_id:
            q = q.where(Schedule.organisation_id == organisation_id)
        return list(db.scalars(q))


def new_org() -> str:
    return str(uuid.uuid4())


def test_an_organisation_gets_one_schedule_per_job_with_the_approved_cadence_and_runs_it_idempotently():
    org = new_org()
    t = ticker(Clock(), DEFAULT_JOBS)
    assert t.seed_organisation_defaults([org]) == 2
    assert t.seed_organisation_defaults([org]) == 0  # a second start creates nothing
    rows = schedules(org)
    assert [(s.job, s.cron, s.scope, s.enabled, s.allow_overlap) for s in rows] == [
        (CLOSE, "*/5 * * * *", "organisation", True, False),
        (GENERATE, "*/15 * * * *", "organisation", True, False),
    ]
    assert all(s.next_run_at is not None for s in rows)
    assert not [s for s in rows if s.job in ("fees.reminder-sweep", "fees.unsafe")]  # no default cron: never seeded


def test_the_schedule_uses_the_organisations_zone_and_utc_when_it_has_none():
    with_zone, without = new_org(), new_org()
    ZONES[with_zone] = "Asia/Kolkata"
    ticker(Clock(), DEFAULT_JOBS).seed_organisation_defaults([with_zone, without])
    assert {s.timezone for s in schedules(with_zone)} == {"Asia/Kolkata"}
    assert {s.timezone for s in schedules(without)} == {"UTC"}


def test_an_unavailable_zone_provider_falls_back_to_utc_and_still_seeds(monkeypatch):
    monkeypatch.setattr(core_organisation, "_lookup", None)
    org = new_org()
    assert ticker(Clock(), DEFAULT_JOBS).seed_organisation_defaults([org]) == 2
    assert {s.timezone for s in schedules(org)} == {"UTC"}


def test_a_default_the_organisation_deleted_does_not_come_back_and_an_operators_schedule_is_kept():
    deleted, operator = new_org(), new_org()
    t = ticker(Clock(), DEFAULT_JOBS)
    t.seed_organisation_defaults([deleted])
    with platform_scope(), SessionLocal() as db:
        for s in db.scalars(select(Schedule).where(Schedule.organisation_id == deleted)):
            db.delete(s)
        db.commit()
    assert t.seed_organisation_defaults([deleted]) == 0 and schedules(deleted) == []
    with organisation_scope(operator), SessionLocal() as db:  # the operator scheduled closure first, hourly
        db.add(
            Schedule(
                organisation_id=operator,
                job=CLOSE,
                scope="organisation",
                cron="0 * * * *",
                timezone="UTC",
                created_at=NOW,
            )
        )
        db.commit()
    assert t.seed_organisation_defaults([operator]) == 1  # only the job they had not scheduled
    mine = {s.job: s.cron for s in schedules(operator)}
    assert mine == {CLOSE: "0 * * * *", GENERATE: "*/15 * * * *"}


def test_two_seeders_for_one_organisation_create_one_schedule_per_job():
    org = new_org()
    a, b = ticker(Clock(), DEFAULT_JOBS), ticker(Clock(), DEFAULT_JOBS)
    assert a.seed_organisation_defaults([org]) + b.seed_organisation_defaults([org]) == 2
    assert len(schedules(org)) == 2
    with platform_scope(), SessionLocal() as db:
        seeded = db.scalars(
            select(SeededOrganisationDefault).where(SeededOrganisationDefault.organisation_id == org)
        ).all()
        assert {s.job for s in seeded} == {CLOSE, GENERATE}


def test_organisations_are_seeded_independently_of_each_other():
    one, two = new_org(), new_org()
    t = ticker(Clock(), DEFAULT_JOBS)
    assert t.seed_organisation_defaults([one]) == 2
    assert t.seed_organisation_defaults([one, two]) == 2  # only the new one
    assert len(schedules(one)) == len(schedules(two)) == 2
    assert {s.organisation_id for s in schedules()} >= {one, two}


def test_startup_seeds_every_active_organisation_the_provider_lists(monkeypatch):
    first, second = new_org(), new_org()

    class Point:
        def load(self):
            return lambda db: [first, second]

    monkeypatch.setattr(
        organisations.metadata, "entry_points", lambda group: [Point()] if group == organisations.GROUP else []
    )
    assert ticker(Clock(), DEFAULT_JOBS).seed_organisation_defaults() == 4
    assert len(schedules(first)) == len(schedules(second)) == 2


def test_with_no_provider_startup_seeds_nothing_and_does_not_fail(monkeypatch):
    monkeypatch.setattr(organisations.metadata, "entry_points", lambda group: [])
    assert ticker(Clock(), DEFAULT_JOBS).seed_organisation_defaults() == 0


def test_the_job_must_be_idempotent_and_organisation_scoped_to_be_seeded():
    org = new_org()
    jobs = {
        "a.unsafe": Job.declare(
            "a", "a.unsafe", {"scope": "organisation", "idempotent": False, "default_cron": "*/5 * * * *"}
        ),
        "a.platform": Job.declare(
            "a", "a.platform", {"scope": "platform", "idempotent": True, "default_cron": "*/5 * * * *"}
        ),
    }
    with platform_scope(), SessionLocal() as db:
        assert seed_organisation(db, org, jobs, catch_up="once", now=NOW) == 0


def test_activation_seeds_the_new_organisation_through_the_consumer_and_a_redelivery_changes_nothing(monkeypatch):
    from eos_scheduler.application import consumers

    monkeypatch.setattr(consumers.jobs, "discover", lambda: DEFAULT_JOBS)
    org = new_org()
    event = SimpleNamespace(name=ORGANISATION_ACTIVATED, organisation_id=org, payload={"organisation_id": org})
    assert CONSUMERS[ORGANISATION_ACTIVATED] is on_organisation_activated
    for _ in range(2):
        with organisation_scope(org), SessionLocal() as db:
            on_organisation_activated(db, event)
            db.commit()
    assert [s.job for s in schedules(org)] == [CLOSE, GENERATE]


def test_the_consumer_is_declared_in_the_manifest():
    from pathlib import Path

    import yaml

    manifest = yaml.safe_load((Path(__file__).resolve().parents[2] / "module.yaml").read_text(encoding="utf-8"))
    assert ORGANISATION_ACTIVATED in manifest["consumes_events"]
    assert ORGANISATION_ACTIVATED in set(CONSUMERS)


def test_a_failing_zone_lookup_seeds_in_utc_and_does_not_abort_the_seeding(monkeypatch):
    """Any failure reading the organisation's zone (tenancy's table missing, a database error) falls back to UTC, in a savepoint,
    so the schedules are still created. Found on real PostgreSQL, where such an error would abort the whole transaction."""
    import eos_scheduler.application.ticker as ticker_module

    def broken(db, organisation_id):
        raise RuntimeError("the lookup failed")

    monkeypatch.setattr(ticker_module, "organisation_timezone", broken)
    org = new_org()
    assert ticker(Clock(), DEFAULT_JOBS).seed_organisation_defaults([org]) == 2
    assert {s.timezone for s in schedules(org)} == {"UTC"}
