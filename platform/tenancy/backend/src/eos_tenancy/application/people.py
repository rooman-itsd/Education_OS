"""Everything held about one person in one organisation (DPDP s.11, gap D8; ADR-0009).

A person is named by their student-information person id, their identity user id, or both (ADR-0009, "The person
keys"). The document is collected in one request, from three sources:

1. **Module contributions.** A module registers a mapping on the `eos.person_data` entry-point group:

       # modules/<domain>/<module>/backend/pyproject.toml
       [project.entry-points."eos.person_data"]
       hostel = "eos_hostel.personal_data:PERSON_DATA"

       PERSON_DATA = {"tables": [...every table it owns...], "export": export, "resolve": resolve}  # resolve optional

   `export(db, organisation_id, ids)` returns the person's rows, table -> rows, JSON-ready; `resolve(db,
   organisation_id, ids)` returns more ids of the same person (student-information maps a person to the linked
   account and back). Tenancy imports no module: it finds them as platform/search finds its providers.
2. **The account**, from identity (a platform service tenancy already depends on): the `identity_user` row, secrets
   redacted.
3. **A generic scan** of every other table that carries organisation_id (the organisation export's discovery,
   tables.organisation_tables): the organisation's rows whose subject column (SUBJECT_COLUMNS) holds one of the ids. So a
   module with no contributor is still covered; a contributor's tables are skipped here, its answer is the whole answer.

The reading runs in a session of its own that begins in the organisation's scope, so row-level security applies on
PostgreSQL, and every query also filters on the organisation itself. A contributor that fails is named in `incomplete`
rather than failing the whole export: the reader must see what is missing."""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from importlib import metadata

from eos_core import events
from eos_core.db import Base, SessionLocal
from eos_core.tenant import organisation_scope, platform_scope
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from . import service, tables

log = logging.getLogger("eos.tenancy")

GROUP = "eos.person_data"
EXPORT_SCHEMA_VERSION = 1
ACCOUNT_TABLE = "identity_user"
# Columns that name the person a row is ABOUT. Never actor columns (`*_by`, `created_by`, `marked_by`): a row the
# person only acted on belongs to someone else. Values are UUIDs, so ids of different key spaces never collide.
SUBJECT_COLUMNS = frozenset(
    {
        "person_id",
        "student_id",
        "learner_id",
        "user_id",
        "identity_user_id",
        "applicant_user_id",
        "member_id",
        "requester_id",
        "complainant_id",
        "trainee_id",
        "owner_id",
        "candidate_person_id",
    }
)
RESOLVE_PASSES = 3  # a person id gives the account, the account gives nothing new: two passes reach the fixpoint

# Tests replace this with {module: PERSON_DATA}; None means "discover from the installed packages".
registry: Mapping[str, Mapping] | None = None


def contributors() -> dict[str, Mapping]:
    """module -> PERSON_DATA. A broken registration raises: a contributor that cannot load is a deployment fault."""
    if registry is not None:
        return dict(registry)
    found: dict[str, Mapping] = {}
    for point in metadata.entry_points(group=GROUP):
        loaded = point.load()
        if not isinstance(loaded, Mapping) or not callable(loaded.get("export")):
            raise TypeError(f"{point.name}: {point.value} must be a mapping with an export callable")
        found[point.name] = loaded
    return found


def _clean(value: str | None) -> str | None:
    value = (value or "").strip()
    return value or None


def _resolve(db: Session, organisation_id: str, ids: set[str], found: dict[str, Mapping]) -> set[str]:
    for _ in range(RESOLVE_PASSES):
        more = set(ids)
        for module, data in found.items():
            resolver: Callable | None = data.get("resolve")
            if resolver is None:
                continue
            try:
                more |= {str(i) for i in resolver(db, organisation_id, frozenset(ids)) if i}
            except Exception:  # noqa: BLE001  a resolver that fails leaves the ids as named
                db.rollback()
                log.exception("person_data resolve failed in %s", module)
        if more == ids:
            break
        ids = more
    return ids


def _account(db: Session, organisation_id: str, ids: set[str]) -> list[dict]:
    table = Base.metadata.tables.get(ACCOUNT_TABLE)
    if table is None:
        return []
    query = select(table).where(table.c.organisation_id == organisation_id, table.c.id.in_(ids))
    return tables.redacted_rows(db.execute(query).mappings())


def _generic(db: Session, organisation_id: str, ids: set[str], claimed: set[str]) -> dict[str, list[dict]]:
    found: dict[str, list[dict]] = {}
    for table in tables.organisation_tables(db):
        if table.name in claimed or table.name in (ACCOUNT_TABLE, tables.ORGANISATION_TABLE):
            continue
        subject = [c for c in table.c if c.name in SUBJECT_COLUMNS]
        if not subject:
            continue
        query = select(table).where(table.c.organisation_id == organisation_id, or_(*(c.in_(ids) for c in subject)))
        rows = tables.redacted_rows(db.execute(query).mappings())
        if rows:
            found[table.name] = rows
    return found


def _collect(organisation_id: str, ids: set[str]) -> dict:
    found = contributors()
    with organisation_scope(organisation_id), SessionLocal() as db:
        db.info["organisation_id"] = organisation_id
        ids = _resolve(db, organisation_id, ids, found)
        frozen = frozenset(ids)
        modules: dict[str, dict[str, list[dict]]] = {}
        incomplete: list[str] = []
        claimed: set[str] = set()
        for module in sorted(found):
            data = found[module]
            claimed |= set(data.get("tables") or [])
            try:
                section = data["export"](db, organisation_id, frozen)
                modules[module] = {name: [tables.json_safe(r) for r in rows] for name, rows in section.items()}
                claimed |= set(section)
            except Exception:  # noqa: BLE001  named in the document, never silently left out
                db.rollback()
                log.exception("person_data export failed in %s", module)
                incomplete.append(module)
        account = _account(db, organisation_id, ids)
        generic = _generic(db, organisation_id, ids, claimed)
        db.rollback()  # read only
    return {"ids": ids, "account": account, "modules": modules, "generic": generic, "incomplete": incomplete}


def export_person(
    db: Session, organisation_id: str, *, person_id: str | None = None, user_id: str | None = None, actor: str
) -> dict:
    """Everything the organisation holds about one person, named by person id, user id or both. Leaves
    tenancy.person.exported (ids and counts only) in the outbox."""
    named = {i for i in (_clean(person_id), _clean(user_id)) if i}
    if not named:
        raise service.TenancyError("name the person: person_id, user_id or both", 422)
    org = service.get_organisation(db, organisation_id)
    collected = _collect(org.id, named)
    row_counts: dict[str, int] = {}
    references: list[dict] = []
    for section in [*collected["modules"].values(), collected["generic"], {ACCOUNT_TABLE: collected["account"]}]:
        for name, rows in section.items():
            row_counts[name] = row_counts.get(name, 0) + len(rows)
            references += tables.file_references(name, rows)
    exported_at = service.clock()
    with platform_scope():
        events.publish(
            db,
            "tenancy.person.exported",
            org.id,
            {
                "organisation_id": org.id,
                "actor": actor,
                "person_id": _clean(person_id),
                "user_id": _clean(user_id),
                "tables": sum(1 for n in row_counts.values() if n),
                "rows": sum(row_counts.values()),
            },
            actor=actor,
        )
        db.commit()
    return {
        "schema_version": EXPORT_SCHEMA_VERSION,
        "exported_at": exported_at.isoformat(),
        "exported_by": actor,
        "organisation_id": org.id,
        "person": {"person_id": _clean(person_id), "user_id": _clean(user_id), "ids": sorted(collected["ids"])},
        "account": collected["account"],
        "modules": collected["modules"],
        "tables": collected["generic"],
        "incomplete": collected["incomplete"],
        "row_counts": {name: n for name, n in sorted(row_counts.items()) if n},
        "files": {
            "note": "platform/documents is not enabled: these are references only; the files follow once it is.",
            "references": references,
        },
    }
