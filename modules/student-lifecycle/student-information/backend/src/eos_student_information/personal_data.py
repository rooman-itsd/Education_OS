"""What student-information holds about one person, for platform/tenancy's per-person export (DPDP s.11, ADR-0009).

Registered on the `eos.person_data` entry point in backend/pyproject.toml; tenancy calls it without importing this
module and gets plain mappings back:

- `tables`: every table this module owns. Tenancy's generic scan skips them: this module's answer is the whole answer.
- `export(db, organisation_id, ids)`: the person's rows, table name -> rows (JSON-ready), for every id in `ids` that is
  a person id, or the sign-in account linked to a person. An erased person is included: what remains after an erasure
  is what the export shows.
- `resolve(db, organisation_id, ids)`: the other id of each person named, so a caller may name either: the linked
  account for a person id, the person for a user id.

Every query filters on the organisation explicitly, whatever scope the caller's session is in."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from .infrastructure.models import (
    TABLES,
    GuardianConsentEntry,
    IdentityCard,
    Person,
    PersonDocument,
    StatusHistoryEntry,
    iso,
)


def _people(db: Session, organisation_id: str, ids: Iterable[str]) -> list[Person]:
    ids = [i for i in set(ids) if i]
    if not ids:
        return []
    query = select(Person).where(
        Person.organisation_id == organisation_id, or_(Person.id.in_(ids), Person.identity_user_id.in_(ids))
    )
    return list(db.scalars(query.order_by(Person.id)))


def resolve(db: Session, organisation_id: str, ids: Iterable[str]) -> set[str]:
    """The person ids and linked account ids of every person `ids` names."""
    out: set[str] = set()
    for person in _people(db, organisation_id, ids):
        out.add(person.id)
        if person.identity_user_id:
            out.add(person.identity_user_id)
    return out


def _rows(db: Session, model, organisation_id: str, person_ids: list[str]) -> list[dict[str, Any]]:
    if not person_ids:
        return []
    query = select(model).where(model.organisation_id == organisation_id, model.person_id.in_(person_ids))
    return [row.to_dict() for row in db.scalars(query.order_by(model.id))]


def export(db: Session, organisation_id: str, ids: Iterable[str]) -> dict[str, list[dict[str, Any]]]:
    """Every row of this module about the persons `ids` names, by table."""
    people = _people(db, organisation_id, ids)
    person_ids = [p.id for p in people]
    return {
        Person.__tablename__: [{**p.to_dict(), "erased_at": iso(p.erased_at)} for p in people],
        StatusHistoryEntry.__tablename__: _rows(db, StatusHistoryEntry, organisation_id, person_ids),
        PersonDocument.__tablename__: _rows(db, PersonDocument, organisation_id, person_ids),
        IdentityCard.__tablename__: _rows(db, IdentityCard, organisation_id, person_ids),
        GuardianConsentEntry.__tablename__: _rows(db, GuardianConsentEntry, organisation_id, person_ids),
    }


PERSON_DATA = {"tables": [t.name for t in TABLES], "export": export, "resolve": resolve}
