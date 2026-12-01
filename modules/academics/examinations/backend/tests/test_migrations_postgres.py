"""Upgrading and downgrading examinations on a real PostgreSQL with data in it (module standard rule 11), not only on SQLite.

Skipped unless EXAMINATIONS_TEST_POSTGRES_URL points at a PostgreSQL server as a superuser (the same variable as
test_rls_postgres.py; point it at a throwaway server only). The test creates its own database, builds the schema at an older
revision (ex_0009, before the person, workflow and moderation migrations), writes real rows through the old schema, upgrades to
head, and checks that nothing was lost or rewritten: results keep their status (a legacy `department_approved` one included),
a paper already in `moderation` stays there with no completion, and the new tables carry the forced tenant policy. It then
downgrades back to ex_0009 (the old rows must survive that too) and up again. The database is dropped at the end."""

import os
import uuid
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

SERVER_URL = os.environ.get("EXAMINATIONS_TEST_POSTGRES_URL")
pytestmark = pytest.mark.skipif(not SERVER_URL, reason="EXAMINATIONS_TEST_POSTGRES_URL is not set")

DB_DIR = Path(__file__).resolve().parents[2] / "db"
ORG = "00000000-0000-4000-8000-0000000000a1"
OLD = "ex_0009"
HEAD = "ex_0013"
NEW_TABLES = ("examinations_person_account", "examinations_person_status")


def _server_url():
    from sqlalchemy.engine import make_url

    url = make_url(SERVER_URL)
    if url.get_backend_name() != "postgresql":
        pytest.fail("EXAMINATIONS_TEST_POSTGRES_URL must be a postgresql:// URL")
    return url.set(drivername="postgresql+psycopg") if url.drivername == "postgresql" else url


def _alembic(url, revision: str, upgrade: bool) -> None:
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(DB_DIR / "alembic.ini"))
    cfg.cmd_opts = type("Opts", (), {"x": [f"url={url.render_as_string(hide_password=False)}"]})()
    (command.upgrade if upgrade else command.downgrade)(cfg, revision)


def _filler(data_type: str):
    now = datetime.now(UTC)
    return {
        "character varying": "x",
        "uuid": str(uuid.uuid4()),
        "integer": 1,
        "numeric": 1,
        "boolean": False,
        "date": date.today(),
        "timestamp with time zone": now,
        "timestamp without time zone": now.replace(tzinfo=None),
    }.get(data_type)


def insert(conn, table: str, **given) -> str:
    """Insert one row, filling every NOT NULL column without a default with a value of its type, so the test does not
    depend on the exact column list of the old revision. Returns the row id."""
    from sqlalchemy import text

    columns = conn.execute(
        text(
            "SELECT column_name, data_type, is_nullable, column_default FROM information_schema.columns "
            "WHERE table_schema = 'public' AND table_name = :t ORDER BY ordinal_position"
        ),
        {"t": table},
    ).all()
    values = {"id": str(uuid.uuid4()), "organisation_id": ORG, **given}
    names, params, markers = [], {}, []
    for name, data_type, nullable, default in columns:
        if name not in values and (nullable == "YES" or default is not None):
            continue
        value = values[name] if name in values else ("[]" if data_type in ("json", "jsonb") else _filler(data_type))
        names.append(f'"{name}"')
        params[name] = value
        markers.append(f"CAST(:{name} AS {data_type})" if data_type in ("json", "jsonb") else f":{name}")
    conn.execute(text(f'INSERT INTO "{table}" ({", ".join(names)}) VALUES ({", ".join(markers)})'), params)
    return values["id"]


@pytest.fixture(scope="module")
def database():
    pytest.importorskip("psycopg")
    from sqlalchemy import create_engine, text

    server = _server_url()
    name = f"examinations_mig_{uuid.uuid4().hex[:12]}"
    admin = create_engine(server, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f'CREATE DATABASE "{name}"'))
    try:
        yield server.set(database=name)
    finally:
        with admin.connect() as c:
            c.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


def _count(conn, table: str) -> int:
    from sqlalchemy import text

    return conn.execute(text(f'SELECT count(*) FROM "{table}"')).scalar_one()


def _columns(conn, table: str) -> set[str]:
    from sqlalchemy import text

    return {
        r[0]
        for r in conn.execute(
            text("SELECT column_name FROM information_schema.columns WHERE table_schema='public' AND table_name=:t"),
            {"t": table},
        )
    }


def _version(conn) -> str:
    from sqlalchemy import text

    return conn.execute(text("SELECT version_num FROM examinations_alembic_version")).scalar_one()


def test_data_written_at_an_older_revision_survives_the_upgrade_to_head_and_a_downgrade_and_back(database):
    from sqlalchemy import create_engine, text

    _alembic(database, OLD, upgrade=True)
    engine = create_engine(database)
    try:
        with engine.begin() as c:
            assert _version(c) == OLD
            scheme = insert(c, "examinations_grading_scheme", name="old", is_default=False)
            cycle = insert(c, "examinations_exam_cycle", grading_scheme_id=scheme, status="evaluation")
            assessment = insert(c, "examinations_assessment_scheme", status="active")
            component = insert(c, "examinations_assessment_component", assessment_scheme_id=assessment, code="END")
            paper = insert(
                c,
                "examinations_exam_paper",
                exam_cycle_id=cycle,
                assessment_component_id=component,
                status="moderation",
            )
            other_component = insert(
                c, "examinations_assessment_component", assessment_scheme_id=assessment, code="INT"
            )  # one paper per component
            locked = insert(
                c,
                "examinations_exam_paper",
                exam_cycle_id=cycle,
                assessment_component_id=other_component,
                status="locked",
            )
            results = {
                status: insert(
                    c, "examinations_result", exam_cycle_id=cycle, status=status, student_id=str(uuid.uuid4())
                )
                for status in ("computed", "department_approved", "approved", "published")
            }
            ticket = insert(
                c, "examinations_hall_ticket", exam_cycle_id=cycle, status="issued", student_id=str(uuid.uuid4())
            )
            before = {
                t: _count(c, t) for t in ("examinations_exam_paper", "examinations_result", "examinations_hall_ticket")
            }
        assert before == {"examinations_exam_paper": 2, "examinations_result": 4, "examinations_hall_ticket": 1}

        _alembic(database, "head", upgrade=True)
        with engine.begin() as c:
            assert _version(c) == HEAD
            assert {t: _count(c, t) for t in before} == before  # nothing lost
            statuses = dict(c.execute(text("SELECT id, status FROM examinations_result")).all())
            assert statuses == {
                rid: status for status, rid in results.items()
            }  # nothing rewritten, legacy status included
            row = c.execute(
                text("SELECT approval_set_id, approval_request_id FROM examinations_result WHERE id = :i"),
                {"i": results["approved"]},
            ).one()
            assert tuple(row) == (None, None)  # approved before workflow: no request, and none is invented
            papers = dict(
                (r[0], (r[1], r[2], r[3]))
                for r in c.execute(
                    text(
                        "SELECT id, status, moderation_completed_at, moderation_completed_by FROM examinations_exam_paper"
                    )
                )
            )
            assert papers[paper] == (
                "moderation",
                None,
                None,
            )  # still in moderation, to be completed before it can be locked
            assert papers[locked] == ("locked", None, None)  # a locked paper is untouched
            assert (
                c.execute(text("SELECT status FROM examinations_hall_ticket WHERE id = :i"), {"i": ticket}).scalar_one()
                == "issued"
            )
            forced = {
                r[0]
                for r in c.execute(text("SELECT relname FROM pg_class WHERE relrowsecurity AND relforcerowsecurity"))
            }
            policies = {
                r[0] for r in c.execute(text("SELECT tablename FROM pg_policies WHERE policyname = 'tenant_isolation'"))
            }
            assert set(NEW_TABLES) <= forced and set(NEW_TABLES) <= policies

        _alembic(database, OLD, upgrade=False)  # the way back, with the old rows still there
        with engine.begin() as c:
            assert _version(c) == OLD
            assert {t: _count(c, t) for t in before} == before
            assert "moderation_completed_at" not in _columns(c, "examinations_exam_paper")
            assert "approval_set_id" not in _columns(c, "examinations_result")
            existing = {
                r[0]
                for r in c.execute(text("SELECT table_name FROM information_schema.tables WHERE table_schema='public'"))
            }
            assert not set(NEW_TABLES) & existing

        _alembic(database, "head", upgrade=True)  # and up again
        with engine.begin() as c:
            assert _version(c) == HEAD and {t: _count(c, t) for t in before} == before
    finally:
        engine.dispose()
        _alembic(database, "base", upgrade=False)
