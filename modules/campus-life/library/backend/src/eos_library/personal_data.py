"""Per-person erasure and export for library (DPDP s.11/s.12, ADR-0009).

`erase` runs from the consumers of `identity.user.erased` and `student-information.person.erased`; `export` is
registered on the `eos.person_data` entry point for platform/tenancy's per-person export. Every query filters on the
organisation explicitly, whatever scope the caller's session is in.

- member: name becomes the tombstone, block reason removed (category, blocked flag and person id stay).
- loans: damage note removed; dates, copy, title, rate and status stay (they belong to the copy's history).
- fines: waiver reason removed; amounts, reason code, status, receipt reference and dates stay (money).
- reservations: deleted; a copy held for a deleted reservation goes to the next member in the queue, or is available.
- audit entries hold ids and actions only, so nothing in them needs blanking; they stay."""

from __future__ import annotations

import logging
from collections.abc import Iterable
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from .application import service
from .infrastructure.models import TABLES, AuditEntry, Copy, Fine, Loan, Member, Reservation, iso

log = logging.getLogger(__name__)

TOMBSTONE = "Erased person"
IDENTITY_USER_ERASED = "identity.user.erased"
PERSON_ERASED = "student-information.person.erased"


def _ids(ids: Iterable[str]) -> list[str]:
    return sorted({i for i in ids if i})


def erase(db: Session, organisation_id: str, ids: Iterable[str]) -> dict[str, int]:
    """Erase what library holds about the persons `ids` names. Returns rows changed per table; a repeat changes 0."""
    ids = _ids(ids)
    out: dict[str, int] = {}
    if not ids:
        return out

    n = db.execute(
        update(Member)
        .where(
            Member.organisation_id == organisation_id,
            Member.person_id.in_(ids),
            (Member.person_name.is_(None) | (Member.person_name != TOMBSTONE)) | Member.block_reason.is_not(None),
        )
        .values(person_name=TOMBSTONE, block_reason=None)
    ).rowcount
    if n:
        out[Member.__tablename__] = n

    n = db.execute(
        update(Loan)
        .where(Loan.organisation_id == organisation_id, Loan.person_id.in_(ids), Loan.damage_note.is_not(None))
        .values(damage_note=None)
    ).rowcount
    if n:
        out[Loan.__tablename__] = n

    n = db.execute(
        update(Fine)
        .where(Fine.organisation_id == organisation_id, Fine.person_id.in_(ids), Fine.waive_reason.is_not(None))
        .values(waive_reason=None)
    ).rowcount
    if n:
        out[Fine.__tablename__] = n

    held = (
        db.execute(
            select(Reservation.held_copy_id).where(
                Reservation.organisation_id == organisation_id,
                Reservation.person_id.in_(ids),
                Reservation.status == "ready",
                Reservation.held_copy_id.is_not(None),
            )
        )
        .scalars()
        .all()
    )
    n = db.execute(
        delete(Reservation).where(Reservation.organisation_id == organisation_id, Reservation.person_id.in_(ids))
    ).rowcount
    if n:
        out[Reservation.__tablename__] = n
    db.flush()
    db.expire_all()
    for copy_id in sorted(set(held)):
        copy = db.scalars(
            select(Copy).where(Copy.organisation_id == organisation_id, Copy.id == copy_id).with_for_update()
        ).first()
        if copy is not None and copy.status == "on-hold":
            service._hold_or_release(db, None, copy)  # the held copy goes to the next in the queue
    db.flush()
    return out


def _row(obj) -> dict[str, Any]:
    d: dict[str, Any] = {}
    for col in obj.__table__.columns:
        v = getattr(obj, col.key)
        if isinstance(v, (datetime, date)):
            v = iso(v)
        elif isinstance(v, Decimal):
            v = str(v)
        d[col.name] = v
    return d


def export(db: Session, organisation_id: str, ids: Iterable[str]) -> dict[str, list[dict[str, Any]]]:
    """Every row of this module about the persons `ids` names, by table (all tables, empty ones included)."""
    ids = _ids(ids)
    out: dict[str, list[dict[str, Any]]] = {t.name: [] for t in TABLES}
    if not ids:
        return out
    entity_ids = set(ids)
    for model in (Member, Loan, Reservation, Fine):
        q = select(model).where(model.organisation_id == organisation_id, model.person_id.in_(ids))
        rows = list(db.scalars(q.order_by(model.id)))
        out[model.__tablename__] = [_row(r) for r in rows]
        entity_ids.update(r.id for r in rows)
    audit = select(AuditEntry).where(
        AuditEntry.organisation_id == organisation_id, AuditEntry.entity_id.in_(sorted(entity_ids))
    )
    out[AuditEntry.__tablename__] = [_row(a) for a in db.scalars(audit.order_by(AuditEntry.occurred_at, AuditEntry.id))]
    return out


PERSON_DATA = {"tables": [t.name for t in TABLES], "export": export}
