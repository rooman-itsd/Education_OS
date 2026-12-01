"""The Alembic chain creates exactly the tables the models describe, each with organisation_id, in the module's own version
table, and downgrades cleanly. Its Postgres output enables forced row-level security on every table."""

import io
import re
import tempfile
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from eos_examinations.infrastructure.models import PREFIX, TABLES
from sqlalchemy import create_engine, inspect

DB_DIR = Path(__file__).resolve().parents[2] / "db"
POSTGRES_IDENTIFIER_LIMIT = 63


def _config(url: str) -> Config:
    cfg = Config(str(DB_DIR / "alembic.ini"))
    cfg.cmd_opts = type("Opts", (), {"x": [f"url={url}"]})()
    return cfg


def _upgraded():
    url = f"sqlite:///{tempfile.mkdtemp()}/migrations.db"  # a fresh throwaway file, never a real database
    cfg = _config(url)
    command.upgrade(cfg, "head")
    return cfg, create_engine(url)


def test_the_chain_is_ex_0001_to_ex_0013_with_one_head():
    script = ScriptDirectory.from_config(_config("sqlite://"))
    assert script.get_heads() == ["ex_0013"]
    assert script.get_revision("ex_0013").down_revision == "ex_0012"
    assert script.get_revision("ex_0012").down_revision == "ex_0011"
    assert script.get_revision("ex_0011").down_revision == "ex_0010"
    assert script.get_revision("ex_0010").down_revision == "ex_0009"
    assert script.get_revision("ex_0009").down_revision == "ex_0008"
    assert script.get_revision("ex_0008").down_revision == "ex_0007"
    assert script.get_revision("ex_0007").down_revision == "ex_0006"
    assert script.get_revision("ex_0006").down_revision == "ex_0005"
    assert script.get_revision("ex_0005").down_revision == "ex_0004"
    assert script.get_revision("ex_0004").down_revision == "ex_0003"
    assert script.get_revision("ex_0003").down_revision == "ex_0002"
    assert script.get_revision("ex_0002").down_revision == "ex_0001"
    assert script.get_revision("ex_0001").down_revision is None


def test_ex_0002_adds_only_a_nullable_title_to_papers_and_downgrades_cleanly():
    cfg, engine = _upgraded()
    with engine.connect() as conn:
        columns = {c["name"]: c for c in inspect(conn).get_columns(f"{PREFIX}exam_paper")}
        assert columns["title"]["nullable"] and columns["title"]["default"] is None
        assert "organisation_id" in columns
        uniques = {u["name"] for u in inspect(conn).get_unique_constraints(f"{PREFIX}exam_paper")}
        assert "uq_examinations_paper_component" in uniques  # the batch rebuild keeps the constraints
    command.downgrade(cfg, "ex_0001")
    with engine.connect() as conn:
        columns = {c["name"] for c in inspect(conn).get_columns(f"{PREFIX}exam_paper")}
        assert "title" not in columns and "organisation_id" in columns
        assert f"{PREFIX}exam_cycle" in inspect(conn).get_table_names()  # nothing else went with it
    command.upgrade(cfg, "head")
    with engine.connect() as conn:
        assert "title" in {c["name"] for c in inspect(conn).get_columns(f"{PREFIX}exam_paper")}


DUTY_INDEXES = {"uq_examinations_duty_session_live", "uq_examinations_duty_paper_live"}


def _duty_indexes(conn) -> dict:
    return {i["name"]: i for i in inspect(conn).get_indexes(f"{PREFIX}exam_duty") if i["name"] in DUTY_INDEXES}


def test_ex_0003_adds_two_partial_unique_duty_indexes_and_downgrades_cleanly():
    cfg, engine = _upgraded()
    with engine.connect() as conn:
        found = _duty_indexes(conn)
        assert set(found) == DUTY_INDEXES
        assert all(i["unique"] for i in found.values())
        assert found["uq_examinations_duty_session_live"]["column_names"] == [
            "organisation_id",
            "staff_id",
            "duty_type",
            "exam_session_id",
        ]
        assert found["uq_examinations_duty_paper_live"]["column_names"] == [
            "organisation_id",
            "staff_id",
            "duty_type",
            "exam_paper_id",
        ]
        sql = " ".join(
            conn.exec_driver_sql(
                "SELECT sql FROM sqlite_master WHERE type = 'index' AND name LIKE 'uq_examinations_duty%'"
            )
            .scalars()
            .all()
        )
        assert sql.count("status IN ('assigned', 'completed')") == 2  # partial: a cancelled duty is not covered
    command.downgrade(cfg, "ex_0002")
    with engine.connect() as conn:
        assert _duty_indexes(conn) == {}
        assert "title" in {c["name"] for c in inspect(conn).get_columns(f"{PREFIX}exam_paper")}  # ex_0002 stays
        assert f"{PREFIX}exam_duty" in inspect(conn).get_table_names()
    command.upgrade(cfg, "head")
    with engine.connect() as conn:
        assert set(_duty_indexes(conn)) == DUTY_INDEXES


def _insert_duty(conn, ids, **over):
    from sqlalchemy import text

    row = {
        "id": ids.pop(),
        "o": "o" * 36,
        "c": "c" * 36,
        "s": "s" * 36,
        "t": "invigilation",
        "x": "x" * 36,
        "p": None,
        "st": "assigned",
    }
    row.update(over)
    conn.execute(
        text(
            "INSERT INTO examinations_exam_duty (id, organisation_id, created_at, exam_cycle_id, staff_id, duty_type, "
            "exam_session_id, exam_paper_id, status) VALUES (:id, :o, '2026-11-05 00:00:00', :c, :s, :t, :x, :p, :st)"
        ),
        row,
    )


def test_ex_0003_lets_a_cancelled_duty_repeat_but_not_a_live_one():
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError

    cfg, engine = _upgraded()
    ids = [f"{i:036d}" for i in range(1, 30)]
    with engine.begin() as conn:
        conn.execute(text("PRAGMA foreign_keys=OFF"))
        _insert_duty(conn, ids)
        _insert_duty(conn, ids, st="cancelled")  # a cancelled duty on the same target
        _insert_duty(conn, ids, st="cancelled")
        _insert_duty(conn, ids, o="p" * 36)  # another organisation
        _insert_duty(conn, ids, s="u" * 36)  # another staff member
        _insert_duty(conn, ids, t="invigilation", x="y" * 36)  # another session
        _insert_duty(conn, ids, t="evaluation", x=None, p="q" * 36)
        _insert_duty(conn, ids, t="moderation", x=None, p="q" * 36)  # another type, same paper
    for live in ("assigned", "completed"):
        with pytest.raises(IntegrityError, match="UNIQUE constraint failed"), engine.begin() as conn:
            conn.execute(text("PRAGMA foreign_keys=OFF"))
            _insert_duty(conn, ids, st=live)
    with pytest.raises(IntegrityError, match="UNIQUE constraint failed"), engine.begin() as conn:
        conn.execute(text("PRAGMA foreign_keys=OFF"))
        _insert_duty(conn, ids, t="evaluation", x=None, p="q" * 36)


def test_ex_0003_upgrades_a_database_that_already_holds_duties():
    from sqlalchemy import text

    cfg = _config(f"sqlite:///{tempfile.mkdtemp()}/duties.db")
    command.upgrade(cfg, "ex_0002")
    engine = create_engine(cfg.cmd_opts.x[0].removeprefix("url="))
    ids = [f"{i:036d}" for i in range(1, 10)]
    with engine.begin() as conn:
        conn.execute(text("PRAGMA foreign_keys=OFF"))
        _insert_duty(conn, ids)
        _insert_duty(conn, ids, st="cancelled")
        _insert_duty(conn, ids, st="cancelled")
    command.upgrade(cfg, "head")
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM examinations_exam_duty")).scalar() == 3


def test_ex_0002_keeps_existing_papers_untitled_and_intact():
    from sqlalchemy import text

    cfg = _config(f"sqlite:///{tempfile.mkdtemp()}/upgrade.db")
    command.upgrade(cfg, "ex_0001")
    url = cfg.cmd_opts.x[0].removeprefix("url=")
    engine = create_engine(url)
    with engine.begin() as conn:
        ids = ["a" * 36, "b" * 36, "c" * 36, "d" * 36, "e" * 36, "f" * 36, "g" * 36]
        conn.execute(text("PRAGMA foreign_keys=OFF"))
        conn.execute(
            text(
                "INSERT INTO examinations_exam_paper (id, organisation_id, created_at, exam_cycle_id, course_offering_id, "
                "assessment_component_id, max_marks, status) VALUES (:i, :o, '2026-11-05 00:00:00', :c, :f, :k, 100, 'draft')"
            ),
            {"i": ids[0], "o": ids[1], "c": ids[2], "f": ids[3], "k": ids[4]},
        )
    command.upgrade(cfg, "head")
    with engine.connect() as conn:
        row = conn.execute(text("SELECT id, organisation_id, status, title FROM examinations_exam_paper")).one()
        assert tuple(row) == (ids[0], ids[1], "draft", None)


def test_upgrade_matches_models_and_downgrade_removes_tables():
    cfg, engine = _upgraded()
    with engine.connect() as conn:
        tables = set(inspect(conn).get_table_names())
        assert {t.name for t in TABLES} <= tables
        assert f"{PREFIX}alembic_version" in tables
        for t in TABLES:
            assert "organisation_id" in {c["name"] for c in inspect(conn).get_columns(t.name)}
        ctx = MigrationContext.configure(
            conn,
            opts={
                "compare_type": True,
                "include_object": lambda obj, name, type_, *_: (
                    type_ != "table" or (name.startswith(PREFIX) and "alembic" not in name)
                ),
            },
        )
        diff = [d for d in compare_metadata(ctx, TABLES[0].metadata) if PREFIX in repr(d)]
        assert diff == []
    command.downgrade(cfg, "base")
    with engine.connect() as conn:
        assert not [t for t in inspect(conn).get_table_names() if t.startswith(PREFIX) and "alembic" not in t]


def test_the_migration_creates_every_model_table_and_no_other():
    from importlib import util

    created = []
    for pattern, name, attribute in (  # the migration's own list of the tables it creates
        ("*_0001_initial.py", "ex_0001", "TABLES"),
        ("*_0004_offering_ref_consumers.py", "ex_0004", "NEW_TABLES"),
        ("*_0005_candidate_table.py", "ex_0005", "TABLE"),
        ("*_0006_mark_entry.py", "ex_0006", "TABLE"),
        ("*_0007_registration_ref.py", "ex_0007", "TABLE"),
        ("*_0008_result.py", "ex_0008", "TABLE"),
        ("*_0009_hall_ticket.py", "ex_0009", "TABLE"),
        ("*_0010_person_account.py", "ex_0010", "TABLE"),
        ("*_0011_person_status.py", "ex_0011", "TABLE"),
    ):
        path = next((DB_DIR / "migrations" / "versions").glob(pattern))
        spec = util.spec_from_file_location(name, path)
        module = util.module_from_spec(spec)
        spec.loader.exec_module(module)
        listed = getattr(module, attribute)
        created += [listed] if isinstance(listed, str) else listed
    assert sorted(created) == sorted(t.name for t in TABLES)


def test_every_model_table_is_prefixed_and_tenant_scoped():
    assert len(TABLES) == 19
    for table in TABLES:
        assert table.name.startswith(PREFIX), table.name
        assert "organisation_id" in table.columns, table.name
        assert table.columns["organisation_id"].index, table.name


def test_no_table_for_a_decision_that_is_not_taken():
    """The tables that carry `student_id` (the canonical `person_id`) are the candidate, result and hall-ticket ones (the canonical `person_id`), and the registration read model carries the same id
    as `person_id`."""
    names = {t.name for t in TABLES}
    assert {f"{PREFIX}candidate", f"{PREFIX}mark_entry", f"{PREFIX}registration_ref"} <= names
    for table in TABLES:
        if table.name not in (f"{PREFIX}candidate", f"{PREFIX}result", f"{PREFIX}hall_ticket"):
            assert "student_id" not in table.columns, table.name


def test_no_foreign_key_leaves_the_module():
    names = {t.name for t in TABLES}
    for table in TABLES:
        for fk in table.foreign_keys:
            assert fk.column.table.name in names, (table.name, fk.target_fullname)


def test_identifiers_fit_postgres():
    """PostgreSQL silently truncates identifiers over 63 characters, which would make two names collide or a migration's
    index differ from its model's."""
    for table in TABLES:
        names = [table.name, *(i.name for i in table.indexes), *(c.name for c in table.constraints if c.name)]
        for name in names:
            assert len(name) <= POSTGRES_IDENTIFIER_LIMIT, (len(name), name)


def test_the_partial_unique_indexes_and_the_duty_check_exist_in_the_database():
    _, engine = _upgraded()
    with engine.connect() as conn:
        indexes = {i["name"]: i for i in inspect(conn).get_indexes(f"{PREFIX}grading_scheme")}
        assert indexes["uq_examinations_grading_scheme_default"]["unique"]
        indexes = {i["name"]: i for i in inspect(conn).get_indexes(f"{PREFIX}assessment_scheme")}
        assert indexes["uq_examinations_assessment_scheme_active"]["unique"]
        sql = conn.exec_driver_sql("SELECT sql FROM sqlite_master WHERE name = 'examinations_exam_duty'").scalar()
        assert "ck_examinations_duty_target" in sql


def test_postgres_migration_enables_forced_rls_on_every_table():
    pytest.importorskip("psycopg")
    buffer = io.StringIO()
    cfg = _config("postgresql+psycopg://offline/offline")
    cfg.output_buffer = buffer
    command.upgrade(cfg, "head", sql=True)
    sql = buffer.getvalue()
    for table in TABLES:
        assert f"ALTER TABLE {table.name} ENABLE ROW LEVEL SECURITY;" in sql, table.name
        assert f"ALTER TABLE {table.name} FORCE ROW LEVEL SECURITY;" in sql, table.name
        assert f"CREATE POLICY tenant_isolation ON {table.name}" in sql, table.name
    assert sql.count("CREATE POLICY tenant_isolation") == len(TABLES)
    assert (
        "ALTER TABLE examinations_exam_paper ADD COLUMN title VARCHAR(200)" in sql
    )  # nullable: no NOT NULL, no default
    assert sql.count("CREATE UNIQUE INDEX uq_examinations_duty_") == 2  # ex_0003, on Postgres too
    assert "exam_session_id IS NOT NULL AND status IN ('assigned', 'completed')" in sql
    assert "exam_paper_id IS NOT NULL AND status IN ('assigned', 'completed')" in sql
    assert "WHERE is_default" in sql and "WHERE status = 'active'" in sql  # the partial indexes exist on Postgres too


def _load(pattern: str):
    from importlib import util

    path = next((DB_DIR / "migrations" / "versions").glob(pattern))
    spec = util.spec_from_file_location(path.stem, path)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_duty_indexes_of_the_model_and_of_ex_0003_have_the_same_exact_predicate():
    from eos_examinations.infrastructure import repository as repo
    from eos_examinations.infrastructure.models import ExamDutyRow

    module = _load("*_0003_duty_uniqueness.py")
    assert (module.revision, module.down_revision) == ("ex_0003", "ex_0002")
    live = "status IN (" + ", ".join(f"'{s}'" for s in repo.LIVE_DUTY_STATUSES) + ")"
    assert module.LIVE == live == "status IN ('assigned', 'completed')"  # the application's duplicate check, too
    indexes = {i.name: i for i in ExamDutyRow.__table__.indexes}
    assert {name for name, _ in module.INDEXES} <= set(indexes)
    for name, target in module.INDEXES:
        index = indexes[name]
        expected = f"{target} IS NOT NULL AND {live}"
        assert index.unique and len(name) <= POSTGRES_IDENTIFIER_LIMIT and name.startswith("uq_examinations_")
        assert [c.name for c in index.columns] == ["organisation_id", "staff_id", "duty_type", target]
        assert str(index.dialect_options["postgresql"]["where"]) == expected
        assert str(index.dialect_options["sqlite"]["where"]) == expected


def test_ex_0003_downgrade_removes_only_its_two_indexes():
    cfg, engine = _upgraded()
    with engine.connect() as conn:
        before = {i["name"] for i in inspect(conn).get_indexes(f"{PREFIX}exam_duty")}
    command.downgrade(cfg, "ex_0002")
    with engine.connect() as conn:
        after = {i["name"] for i in inspect(conn).get_indexes(f"{PREFIX}exam_duty")}
        # the tables of ex_0004, ex_0005, ex_0006 and ex_0007 go with them
        other_tables = {t.name for t in TABLES} - {
            f"{PREFIX}processed_event",
            f"{PREFIX}candidate",
            f"{PREFIX}mark_entry",
            f"{PREFIX}registration_ref",
            f"{PREFIX}result",
            f"{PREFIX}hall_ticket",
            f"{PREFIX}person_account",
            f"{PREFIX}person_status",
        }
        assert other_tables <= set(inspect(conn).get_table_names())
    assert before - after == DUTY_INDEXES and after <= before  # nothing else went, nothing came


def test_postgres_ex_0003_sql_creates_and_drops_exactly_the_two_partial_indexes():
    pytest.importorskip("psycopg")
    up, down = io.StringIO(), io.StringIO()
    for buffer, run in (
        (up, lambda c: command.upgrade(c, "ex_0002:ex_0003", sql=True)),
        (down, lambda c: command.downgrade(c, "ex_0003:ex_0002", sql=True)),
    ):
        cfg = _config("postgresql+psycopg://offline/offline")
        cfg.output_buffer = buffer
        run(cfg)
    created = [line for line in up.getvalue().splitlines() if line.startswith("CREATE")]
    assert created == [
        "CREATE UNIQUE INDEX uq_examinations_duty_session_live ON examinations_exam_duty "
        "(organisation_id, staff_id, duty_type, exam_session_id) "
        "WHERE exam_session_id IS NOT NULL AND status IN ('assigned', 'completed');",
        "CREATE UNIQUE INDEX uq_examinations_duty_paper_live ON examinations_exam_duty "
        "(organisation_id, staff_id, duty_type, exam_paper_id) "
        "WHERE exam_paper_id IS NOT NULL AND status IN ('assigned', 'completed');",
    ]
    dropped = [line for line in down.getvalue().splitlines() if line.startswith(("DROP", "ALTER", "CREATE"))]
    assert sorted(dropped) == [
        "DROP INDEX uq_examinations_duty_paper_live;",
        "DROP INDEX uq_examinations_duty_session_live;",
    ]


def _columns(conn, table: str) -> dict:
    return {c["name"]: c for c in inspect(conn).get_columns(table)}


def test_ex_0004_relaxes_offering_ref_and_adds_processed_event_and_downgrades_cleanly():
    cfg, engine = _upgraded()
    with engine.connect() as conn:
        columns = _columns(conn, f"{PREFIX}offering_ref")
        for name in ("course_id", "academic_period_id", "course_code", "course_title", "credits", "department_id"):
            assert columns[name]["nullable"], name
        assert {"status", "status_as_of"} <= set(columns) and columns["status"]["nullable"]
        assert {"event_id", "name", "organisation_id"} <= set(_columns(conn, f"{PREFIX}processed_event"))
    command.downgrade(cfg, "ex_0003")
    with engine.connect() as conn:
        columns = _columns(conn, f"{PREFIX}offering_ref")
        assert "status" not in columns and "status_as_of" not in columns
        assert not any(columns[n]["nullable"] for n in ("course_id", "course_code", "credits", "department_id"))
        assert f"{PREFIX}processed_event" not in inspect(conn).get_table_names()


def test_ex_0004_downgrade_keeps_known_offerings_and_drops_only_rows_with_no_creation():
    from sqlalchemy import text

    cfg, engine = _upgraded()
    known, partial, no_department = (str(i) for i in (uuid.uuid4(), uuid.uuid4(), uuid.uuid4()))
    with engine.begin() as conn:
        insert = text(
            f"INSERT INTO {PREFIX}offering_ref (id, organisation_id, created_at, course_offering_id, course_id, "
            "academic_period_id, course_code, course_title, credits, department_id, status) "
            "VALUES (:id, :org, '2026-11-13 00:00:00', :id, :course, :period, :code, 'T', 4, :dept, :status)"
        )
        org = str(uuid.uuid4())
        for row_id, code, dept, status in ((known, "K", known, "open"), (no_department, "N", None, None)):
            conn.execute(
                insert,
                {
                    "id": row_id,
                    "org": org,
                    "course": row_id,
                    "period": row_id,
                    "code": code,
                    "dept": dept,
                    "status": status,
                },
            )
        conn.execute(
            text(
                f"INSERT INTO {PREFIX}offering_ref (id, organisation_id, created_at, course_offering_id, status) "
                "VALUES (:id, :org, '2026-11-13 00:00:00', :id, 'open')"
            ),
            {"id": partial, "org": org},
        )
    command.downgrade(cfg, "ex_0003")
    with engine.connect() as conn:
        kept = {
            r[0]: r[1:]
            for r in conn.execute(
                text(f"SELECT course_offering_id, course_code, department_id FROM {PREFIX}offering_ref")
            )
        }
    assert kept == {known: ("K", known), no_department: ("N", "")}


# ------------------------------------------------------------------------------------------------ ex_0005: candidate

CANDIDATE = f"{PREFIX}candidate"
CANDIDATE_COLUMNS = {  # name: (type name, length or None, nullable)
    "id": ("VARCHAR", 36, False),
    "organisation_id": ("VARCHAR", 36, False),  # NOT NULL on this table only
    "created_at": ("DATETIME", None, False),
    "exam_cycle_id": ("VARCHAR", 36, False),
    "exam_paper_id": ("VARCHAR", 36, False),
    "course_offering_id": ("VARCHAR", 36, False),
    "student_id": ("VARCHAR", 36, False),
    "eligibility_status": ("VARCHAR", 20, False),
    "eligibility_reasons": ("JSON", None, False),
    "overridden_by": ("VARCHAR", 36, True),
    "override_reason": ("VARCHAR", 500, True),
    "determined_at": ("DATETIME", None, True),
}


def test_ex_0005_creates_only_the_candidate_table_with_the_approved_columns():
    cfg, engine = _upgraded()
    with engine.connect() as conn:
        columns = _columns(conn, CANDIDATE)
        assert set(columns) == set(CANDIDATE_COLUMNS)  # no pending_inputs, registration id or type, updated_at
        for name, (type_name, length, nullable) in CANDIDATE_COLUMNS.items():
            column = columns[name]
            assert type(column["type"]).__name__.upper() == type_name, name
            assert getattr(column["type"], "length", None) == length, name
            assert column["nullable"] is nullable, name
            # no database default on any column, least of all the eligibility ones
            assert column["default"] is None, name
        assert inspect(conn).get_pk_constraint(CANDIDATE)["constrained_columns"] == ["id"]
    command.downgrade(cfg, "ex_0004")
    with engine.connect() as conn:
        names = set(inspect(conn).get_table_names())
        assert CANDIDATE not in names
        assert {t.name for t in TABLES} - {
            CANDIDATE,
            f"{PREFIX}mark_entry",
            f"{PREFIX}registration_ref",
            f"{PREFIX}result",
            f"{PREFIX}hall_ticket",
            f"{PREFIX}person_account",
            f"{PREFIX}person_status",
        } <= names  # nothing else went
    command.upgrade(cfg, "head")
    with engine.connect() as conn:
        assert CANDIDATE in inspect(conn).get_table_names()


def test_ex_0005_keys_and_indexes_follow_the_approved_schema():
    _, engine = _upgraded()
    with engine.connect() as conn:
        inspector = inspect(conn)
        uniques = {u["name"]: u["column_names"] for u in inspector.get_unique_constraints(CANDIDATE)}
        assert uniques == {
            "uq_examinations_candidate_paper_student": ["organisation_id", "exam_paper_id", "student_id"]
        }
        foreign_keys = {
            fk["constrained_columns"][0]: (fk["referred_table"], fk["referred_columns"])
            for fk in inspector.get_foreign_keys(CANDIDATE)
        }
        assert foreign_keys == {
            "exam_cycle_id": (f"{PREFIX}exam_cycle", ["id"]),
            "exam_paper_id": (f"{PREFIX}exam_paper", ["id"]),
        }  # inside the module; student_id, course_offering_id and overridden_by are external ids
        indexes = {i["name"]: i["column_names"] for i in inspector.get_indexes(CANDIDATE)}
        assert indexes == {
            f"ix_{CANDIDATE}_organisation_id": ["organisation_id"],
            f"ix_{CANDIDATE}_exam_cycle_id": ["exam_cycle_id"],
        }  # no filter indexes yet; the unique key serves paper lookups


def test_the_candidate_model_has_the_columns_and_no_defaults_of_the_migration():
    table = next(t for t in TABLES if t.name == CANDIDATE)
    assert set(table.columns.keys()) == set(CANDIDATE_COLUMNS)
    assert table.columns["organisation_id"].nullable is False
    for column in table.columns:
        assert column.server_default is None, column.name
        if column.name not in {"id", "created_at"}:
            assert column.default is None, column.name  # the writer sets eligibility_status and eligibility_reasons
    assert type(table.columns["eligibility_reasons"].type).__name__ == "JSON"
    assert table.columns["eligibility_reasons"].type.none_as_null is True  # None is SQL NULL, so NOT NULL rejects it


def test_postgres_ex_0005_sql_creates_the_candidate_table_with_rls_and_drops_only_it():
    pytest.importorskip("psycopg")
    up, down = io.StringIO(), io.StringIO()
    for buffer, run in (
        (up, lambda c: command.upgrade(c, "ex_0004:ex_0005", sql=True)),
        (down, lambda c: command.downgrade(c, "ex_0005:ex_0004", sql=True)),
    ):
        cfg = _config("postgresql+psycopg://offline/offline")
        cfg.output_buffer = buffer
        run(cfg)
    created, dropped = up.getvalue(), down.getvalue()
    tables = [n for n in re.findall(r"CREATE TABLE (\w+)", created) if "alembic" not in n]
    assert tables == [CANDIDATE]  # only the candidate table (the version table is not counted)
    assert "organisation_id VARCHAR(36) NOT NULL" in created
    assert (
        "CONSTRAINT uq_examinations_candidate_paper_student UNIQUE (organisation_id, exam_paper_id, student_id)"
        in created
    )
    assert f"ALTER TABLE {CANDIDATE} FORCE ROW LEVEL SECURITY;" in created
    assert f"CREATE POLICY tenant_isolation ON {CANDIDATE}" in created and created.count("CREATE POLICY") == 1
    assert [n for n in re.findall(r"DROP TABLE (\w+)", dropped) if "alembic" not in n] == [CANDIDATE]


# ------------------------------------------------------------------------------------------------ ex_0006: mark entry

MARK_ENTRY = f"{PREFIX}mark_entry"
MARK_COLUMNS = {  # name: (type name, length, precision/scale, nullable)
    "id": ("VARCHAR", 36, None, False),
    "organisation_id": ("VARCHAR", 36, None, True),  # the module's tenant convention (TenantMixin)
    "created_at": ("DATETIME", None, None, False),
    "candidate_id": ("VARCHAR", 36, None, False),
    "marks_obtained": ("NUMERIC", None, (8, 2), True),
    "absent": ("BOOLEAN", None, None, False),
    "entered_by": ("VARCHAR", 36, None, False),
    "entered_at": ("DATETIME", None, None, False),
    "moderation_delta": ("NUMERIC", None, (8, 2), True),
    "moderation_reason": ("VARCHAR", 500, None, True),
    "moderated_by": ("VARCHAR", 36, None, True),
    "status": ("VARCHAR", 20, None, False),
}


def test_ex_0006_creates_only_the_mark_entry_table_with_the_prd_columns():
    cfg, engine = _upgraded()
    with engine.connect() as conn:
        columns = _columns(conn, MARK_ENTRY)
        assert set(columns) == set(MARK_COLUMNS)
        for name, (type_name, length, scale, nullable) in MARK_COLUMNS.items():
            column = columns[name]
            assert type(column["type"]).__name__.upper() == type_name, name
            assert getattr(column["type"], "length", None) == length, name
            if scale:
                assert (column["type"].precision, column["type"].scale) == scale, name
            assert column["nullable"] is nullable, name
            assert column["default"] is None, name  # no database default on any column
        inspector = inspect(conn)
        assert inspector.get_pk_constraint(MARK_ENTRY)["constrained_columns"] == ["id"]
        uniques = {u["name"]: u["column_names"] for u in inspector.get_unique_constraints(MARK_ENTRY)}
        assert uniques == {"uq_examinations_mark_entry_candidate": ["candidate_id"]}
        foreign_keys = {
            fk["constrained_columns"][0]: (fk["referred_table"], fk["referred_columns"])
            for fk in inspector.get_foreign_keys(MARK_ENTRY)
        }
        assert foreign_keys == {"candidate_id": (f"{PREFIX}candidate", ["id"])}  # inside the module
        assert {i["name"]: i["column_names"] for i in inspector.get_indexes(MARK_ENTRY)} == {
            f"ix_{MARK_ENTRY}_organisation_id": ["organisation_id"]
        }
    command.downgrade(cfg, "ex_0005")
    with engine.connect() as conn:
        names = set(inspect(conn).get_table_names())
        assert MARK_ENTRY not in names and f"{PREFIX}candidate" in names  # only its own table went
        assert {t.name for t in TABLES} - {
            MARK_ENTRY,
            f"{PREFIX}registration_ref",
            f"{PREFIX}result",
            f"{PREFIX}hall_ticket",
            f"{PREFIX}person_account",
            f"{PREFIX}person_status",
        } <= names
    command.upgrade(cfg, "head")
    with engine.connect() as conn:
        assert MARK_ENTRY in inspect(conn).get_table_names()


def test_the_mark_entry_model_has_the_columns_and_no_defaults_of_the_migration():
    table = next(t for t in TABLES if t.name == MARK_ENTRY)
    assert set(table.columns.keys()) == set(MARK_COLUMNS)
    for column in table.columns:
        assert column.server_default is None, column.name
        if column.name not in {"id", "created_at", "absent"}:
            assert column.default is None, column.name


# ------------------------------------------------------------------------------------------ ex_0007: registration ref
REGISTRATION_REF = f"{PREFIX}registration_ref"


def test_ex_0007_creates_only_the_registration_ref_table_and_downgrades_cleanly():
    cfg, engine = _upgraded()
    with engine.connect() as conn:
        columns = _columns(conn, REGISTRATION_REF)
        assert {n: c["nullable"] for n, c in columns.items()} == {
            "id": False,
            "organisation_id": True,  # the TenantMixin column; the unique key below names it
            "created_at": False,
            "registration_id": False,
            "person_id": False,
            "course_offering_id": False,
            "academic_period_id": True,  # filled by the confirmation, which can arrive after a withdrawal
            "registration_type": True,
            "status": False,
            "confirmed_at": True,
            "withdrawn_at": True,
        }
        inspector = inspect(conn)
        uniques = {u["name"]: u["column_names"] for u in inspector.get_unique_constraints(REGISTRATION_REF)}
        assert uniques == {"uq_examinations_registration_ref": ["organisation_id", "registration_id"]}
        assert not inspector.get_foreign_keys(REGISTRATION_REF)  # a read model of another module's rows: no foreign key
    command.downgrade(cfg, "ex_0006")
    with engine.connect() as conn:
        names = set(inspect(conn).get_table_names())
        assert (
            REGISTRATION_REF not in names
            and {t.name for t in TABLES}
            - {
                REGISTRATION_REF,
                f"{PREFIX}result",
                f"{PREFIX}hall_ticket",
                f"{PREFIX}person_account",
                f"{PREFIX}person_status",
            }
            <= names
        )
    command.upgrade(cfg, "head")
    with engine.connect() as conn:
        assert REGISTRATION_REF in inspect(conn).get_table_names()


# ------------------------------------------------------------------------------------------ ex_0008: result

RESULT = f"{PREFIX}result"


def test_ex_0008_creates_only_the_result_table_and_downgrades_cleanly():
    cfg, engine = _upgraded()
    with engine.connect() as conn:
        columns = _columns(conn, RESULT)
        assert {n for n, c in columns.items() if not c["nullable"]} == {
            "id",
            "created_at",
            "exam_cycle_id",
            "student_id",
            "course_offering_id",
            "version",
            "components",
            "weighted_percent",
            "grade",
            "grade_point",
            "passed",
            "status",
        }
        assert columns["organisation_id"]["nullable"]  # the TenantMixin column; the unique key below names it
        inspector = inspect(conn)
        uniques = {u["name"]: u["column_names"] for u in inspector.get_unique_constraints(RESULT)}
        assert uniques == {
            "uq_examinations_result_version": [
                "organisation_id",
                "exam_cycle_id",
                "student_id",
                "course_offering_id",
                "version",
            ]
        }
        foreign_keys = {f["constrained_columns"][0]: f["referred_table"] for f in inspector.get_foreign_keys(RESULT)}
        assert foreign_keys == {"exam_cycle_id": f"{PREFIX}exam_cycle"}  # inside the module
        assert {i["name"] for i in inspector.get_indexes(RESULT)} == {
            f"ix_{RESULT}_organisation_id",
            f"ix_{RESULT}_cycle",
            f"ix_{RESULT}_student",
            f"ix_{RESULT}_approval_set_id",  # ex_0012
        }
    command.downgrade(cfg, "ex_0007")
    with engine.connect() as conn:
        names = set(inspect(conn).get_table_names())
        assert (
            RESULT not in names
            and {t.name for t in TABLES}
            - {RESULT, f"{PREFIX}hall_ticket", f"{PREFIX}person_account", f"{PREFIX}person_status"}
            <= names
        )  # only its own table went
    command.upgrade(cfg, "head")
    with engine.connect() as conn:
        assert RESULT in inspect(conn).get_table_names()


# ------------------------------------------------------------------------------------------ ex_0009: hall ticket

HALL_TICKET = f"{PREFIX}hall_ticket"


def test_ex_0009_creates_only_the_hall_ticket_table_and_downgrades_cleanly():
    cfg, engine = _upgraded()
    with engine.connect() as conn:
        columns = _columns(conn, HALL_TICKET)
        assert {n for n, c in columns.items() if not c["nullable"]} == {
            "id",
            "created_at",
            "exam_cycle_id",
            "student_id",
            "status",
            "exam_paper_ids",
        }
        assert columns["document_id"]["nullable"] and columns["reason"]["nullable"] and columns["issued_at"]["nullable"]
        inspector = inspect(conn)
        foreign_keys = {
            f["constrained_columns"][0]: f["referred_table"] for f in inspector.get_foreign_keys(HALL_TICKET)
        }
        assert foreign_keys == {"exam_cycle_id": f"{PREFIX}exam_cycle"}  # inside the module
        indexes = {i["name"]: (i["column_names"], bool(i["unique"])) for i in inspector.get_indexes(HALL_TICKET)}
        assert indexes["uq_examinations_hall_ticket_current"] == (
            ["organisation_id", "exam_cycle_id", "student_id"],
            True,
        )
        assert {
            f"ix_{HALL_TICKET}_organisation_id",
            f"ix_{HALL_TICKET}_exam_cycle_id",
            f"ix_{HALL_TICKET}_student",
        } <= set(indexes)
    command.downgrade(cfg, "ex_0008")
    with engine.connect() as conn:
        names = set(inspect(conn).get_table_names())
        assert (
            HALL_TICKET not in names
            and {t.name for t in TABLES} - {HALL_TICKET, f"{PREFIX}person_account", f"{PREFIX}person_status"} <= names
        )  # only its own tables went
    command.upgrade(cfg, "head")
    with engine.connect() as conn:
        assert HALL_TICKET in inspect(conn).get_table_names()


# ------------------------------------------------------------------------------------------ ex_0010: person account

PERSON_ACCOUNT = f"{PREFIX}person_account"


def test_ex_0010_creates_only_the_person_account_table_and_downgrades_cleanly():
    cfg, engine = _upgraded()
    with engine.connect() as conn:
        columns = _columns(conn, PERSON_ACCOUNT)
        assert {n for n, c in columns.items() if not c["nullable"]} == {"id", "created_at", "person_id"}
        assert columns["identity_user_id"]["nullable"] and columns["linked_as_of"]["nullable"]
        inspector = inspect(conn)
        assert not inspector.get_foreign_keys(PERSON_ACCOUNT)  # a read model of another module's rows
        uniques = {u["name"]: u["column_names"] for u in inspector.get_unique_constraints(PERSON_ACCOUNT)}
        assert uniques == {"uq_examinations_person_account": ["organisation_id", "person_id"]}
        indexes = {i["name"]: i["column_names"] for i in inspector.get_indexes(PERSON_ACCOUNT)}
        assert indexes["ix_examinations_person_account_user"] == ["organisation_id", "identity_user_id"]
    command.downgrade(cfg, "ex_0009")
    with engine.connect() as conn:
        names = set(inspect(conn).get_table_names())
        assert (
            PERSON_ACCOUNT not in names
            and {t.name for t in TABLES} - {PERSON_ACCOUNT, f"{PREFIX}person_status"} <= names
        )
    command.upgrade(cfg, "head")
    with engine.connect() as conn:
        assert PERSON_ACCOUNT in inspect(conn).get_table_names()


# ------------------------------------------------------------------------------------------ ex_0011: person status

PERSON_STATUS = f"{PREFIX}person_status"


def test_ex_0011_creates_only_the_person_status_table_and_downgrades_cleanly():
    cfg, engine = _upgraded()
    with engine.connect() as conn:
        columns = _columns(conn, PERSON_STATUS)
        assert {n for n, c in columns.items() if not c["nullable"]} == {
            "id",
            "created_at",
            "person_id",
            "status",
            "status_as_of",
        }
        inspector = inspect(conn)
        assert not inspector.get_foreign_keys(PERSON_STATUS)  # a read model of another module's rows
        uniques = {u["name"]: u["column_names"] for u in inspector.get_unique_constraints(PERSON_STATUS)}
        assert uniques == {"uq_examinations_person_status": ["organisation_id", "person_id"]}
    command.downgrade(cfg, "ex_0010")
    with engine.connect() as conn:
        names = set(inspect(conn).get_table_names())
        assert PERSON_STATUS not in names and {t.name for t in TABLES} - {PERSON_STATUS} <= names
    command.upgrade(cfg, "head")
    with engine.connect() as conn:
        assert PERSON_STATUS in inspect(conn).get_table_names()


# ------------------------------------------------------------------------------------------ ex_0012: result approval request


def test_ex_0012_adds_only_two_nullable_columns_and_an_index_and_changes_no_row():
    cfg, engine = _upgraded()
    with engine.connect() as conn:
        columns = _columns(conn, RESULT)
        assert columns["approval_set_id"]["nullable"] and columns["approval_request_id"]["nullable"]
        assert f"ix_{RESULT}_approval_set_id" in {i["name"] for i in inspect(conn).get_indexes(RESULT)}
    command.downgrade(cfg, "ex_0011")
    with engine.connect() as conn:
        columns = _columns(conn, RESULT)
        assert "approval_set_id" not in columns and "approval_request_id" not in columns
        assert "grade" in columns  # nothing else went
        assert RESULT in inspect(conn).get_table_names()
    command.upgrade(cfg, "head")
    with engine.connect() as conn:
        assert "approval_set_id" in _columns(conn, RESULT)


# ------------------------------------------------------------------------------------------ ex_0013: moderation completed

PAPER = f"{PREFIX}exam_paper"


def test_ex_0013_adds_only_two_nullable_columns_and_changes_no_row():
    cfg, engine = _upgraded()
    with engine.connect() as conn:
        columns = _columns(conn, PAPER)
        assert columns["moderation_completed_at"]["nullable"] and columns["moderation_completed_by"]["nullable"]
    command.downgrade(cfg, "ex_0012")
    with engine.connect() as conn:
        columns = _columns(conn, PAPER)
        assert "moderation_completed_at" not in columns and "moderation_completed_by" not in columns
        assert "status" in columns and PAPER in inspect(conn).get_table_names()  # nothing else went
    command.upgrade(cfg, "head")
    with engine.connect() as conn:
        assert "moderation_completed_at" in _columns(conn, PAPER)
