"""Class generation under concurrency on a real PostgreSQL (approved direction H; module standard rule 11): two runs of
`generate_classes` for the same published timetable at once, as the publication hook, the reconciliation job and a manual
`generate-classes` request can be. SQLite has no row locks, so only a server shows that the timetable's `FOR UPDATE` lock makes the
second run wait and then find everything already created, and that the unique (slot, date) key is never the thing that settles it.

Skipped unless TIMETABLE_ATTENDANCE_TEST_POSTGRES_URL points at a PostgreSQL server as a superuser (the variable
test_rls_postgres.py uses; point it at a throwaway server only). The test creates its own database from the module's Alembic
chain and drops it at the end. Row-level security is covered by test_rls_postgres.py; here the connections are the owner's."""

import os
import threading
import uuid
from datetime import UTC, datetime, time, timedelta
from pathlib import Path

import pytest

SERVER_URL = os.environ.get("TIMETABLE_ATTENDANCE_TEST_POSTGRES_URL")
pytestmark = pytest.mark.skipif(not SERVER_URL, reason="TIMETABLE_ATTENDANCE_TEST_POSTGRES_URL is not set")

DB_DIR = Path(__file__).resolve().parents[2] / "db"
ORG = "00000000-0000-4000-8000-0000000000c1"
ROUNDS = 15
WEEKS = 4


def _server_url():
    from sqlalchemy.engine import make_url

    url = make_url(SERVER_URL)
    if url.get_backend_name() != "postgresql":
        pytest.fail("TIMETABLE_ATTENDANCE_TEST_POSTGRES_URL must be a postgresql:// URL")
    return url.set(drivername="postgresql+psycopg") if url.drivername == "postgresql" else url


def _alembic(url, revision: str, upgrade: bool) -> None:
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(DB_DIR / "alembic.ini"))
    cfg.cmd_opts = type("Opts", (), {"x": [f"url={url.render_as_string(hide_password=False)}"]})()
    (command.upgrade if upgrade else command.downgrade)(cfg, revision)


@pytest.fixture(scope="module")
def factory():
    pytest.importorskip("psycopg")
    from eos_core.events import OutboxEvent
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import sessionmaker

    server = _server_url()
    name = f"ta_generation_{uuid.uuid4().hex[:12]}"
    admin = create_engine(server, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f'CREATE DATABASE "{name}"'))
    url = server.set(database=name)
    engine = None
    try:
        _alembic(url, "head", upgrade=True)
        engine = create_engine(url, pool_size=8)
        OutboxEvent.__table__.create(
            engine, checkfirst=True
        )  # the event bus's table: generation publishes one event per class
        yield sessionmaker(bind=engine, expire_on_commit=False)
    finally:
        if engine is not None:
            engine.dispose()
        with admin.connect() as c:
            c.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


@pytest.fixture(autouse=True)
def zone(monkeypatch):
    """The organisation's time zone, as tenancy's provider would give it (this module's tests run without tenancy)."""
    from eos_core import organisation as core_organisation

    monkeypatch.setattr(core_organisation, "_lookup", lambda db, organisation_id: "UTC")
    monkeypatch.setattr(core_organisation, "_looked", True)


def _published_timetable(factory) -> str:
    """A published timetable of an active term of four weeks starting today, with one weekly slot: exactly four classes."""
    from eos_timetable_attendance.infrastructure.models import (
        AssignmentRef,
        OfferingRef,
        SectionRef,
        TermRef,
        TimetableRow,
        TimetableSlotRow,
    )

    today = datetime.now(UTC).date()
    period, offering, section, assignment = (str(uuid.uuid4()) for _ in range(4))
    weekday = (today + timedelta(days=3)).strftime("%A").lower()
    with factory() as db:
        db.info["organisation_id"] = ORG
        db.add_all(
            [
                TermRef(
                    organisation_id=ORG,
                    academic_period_id=period,
                    code="T",
                    name="Term",
                    starts_on=today,
                    ends_on=today + timedelta(days=7 * WEEKS - 1),
                ),
                OfferingRef(organisation_id=ORG, course_offering_id=offering, academic_period_id=period, status="open"),
                SectionRef(organisation_id=ORG, section_id=section, course_offering_id=offering, status="open"),
                AssignmentRef(
                    organisation_id=ORG,
                    instructor_assignment_id=assignment,
                    course_offering_id=offering,
                    section_id=None,
                    instructor_id=str(uuid.uuid4()),
                    status="active",
                ),
            ]
        )
        timetable = TimetableRow(
            organisation_id=ORG,
            academic_period_id=period,
            name="Concurrent",
            version=1,
            status="published",
            published_at=datetime.now(UTC),
        )
        db.add(timetable)
        db.flush()
        db.add(
            TimetableSlotRow(
                organisation_id=ORG,
                timetable_id=timetable.id,
                day_of_week=weekday,
                start_time=time(9),
                end_time=time(10),
                course_offering_id=offering,
                section_id=section,
                instructor_assignment_id=assignment,
            )
        )
        db.commit()
        return timetable.id


def test_two_simultaneous_generations_create_each_class_once_and_publish_each_event_once(factory):
    from eos_core.events import OutboxEvent
    from eos_core.tenant import organisation_scope
    from eos_timetable_attendance.application import generation
    from eos_timetable_attendance.application import service as svc
    from eos_timetable_attendance.infrastructure.models import ScheduledClassRow
    from sqlalchemy import func, select

    for round_number in range(ROUNDS):
        timetable_id = _published_timetable(factory)
        start = threading.Barrier(2)
        results: list = []
        errors: list = []

        def run(start=start, results=results, errors=errors, timetable_id=timetable_id):
            try:
                with organisation_scope(ORG), factory() as db:
                    start.wait(timeout=10)  # both runs leave together, then compete for the timetable's lock
                    row = svc._timetable(
                        db, timetable_id, lock=True
                    )  # FOR UPDATE: the second run waits here until the first commits
                    results.append(generation.generate_classes(db, ORG, None, row))
                    db.commit()
            except Exception as err:  # noqa: BLE001 - reported below with the round
                errors.append(repr(err))

        threads = [threading.Thread(target=run) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)
        with factory() as db:
            db.info["organisation_id"] = ORG
            classes = db.scalar(
                select(func.count())
                .select_from(ScheduledClassRow)
                .where(ScheduledClassRow.timetable_id == timetable_id)
            )
            events = db.scalar(
                select(func.count())
                .select_from(OutboxEvent)
                .where(OutboxEvent.name == "timetable-attendance.scheduled-class.created")
                .where(OutboxEvent.payload["timetable_id"].as_string() == timetable_id)
            )
        created = sorted(r.created for r in results)
        assert classes == WEEKS and events == WEEKS, (round_number, classes, events, created, errors)
        assert sum(created) == WEEKS, (
            round_number,
            created,
            errors,
        )  # created once in total, by whichever run got the lock first
        assert not [e for e in errors if "UniqueViolation" in e or "IntegrityError" in e], (
            errors
        )  # the unique key never decided it


def test_a_repeat_generation_on_the_server_creates_nothing_and_reports_what_exists(factory):
    from eos_core.tenant import organisation_scope
    from eos_timetable_attendance.application import generation
    from eos_timetable_attendance.application import service as svc

    timetable_id = _published_timetable(factory)
    outcomes = []
    for _ in range(2):
        with organisation_scope(ORG), factory() as db:
            row = svc._timetable(db, timetable_id, lock=True)
            outcomes.append(generation.generate_classes(db, ORG, None, row))
            db.commit()
    assert [(o.created, o.skipped_existing) for o in outcomes] == [(WEEKS, 0), (0, WEEKS)]
