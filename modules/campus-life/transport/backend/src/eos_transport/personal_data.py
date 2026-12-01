"""What transport holds about one person: erasing it (DPDP s.12(3), gap D9) and exporting it (gap D8); ADR-0009.

Registered on the `eos.event_consumers` entry point (application/consumers.py) for identity.user.erased and
student-information.person.erased, and on `eos.person_data` for platform/tenancy's per-person export.

Subject columns: pass.person_id (the rider) and driver.person_id (the driver's sign-in account). Actor columns
(decided_by, started_by, published_by, withdrawn_by, audit actor) name who acted, not who a row is about, and are left.
Every query filters on the organisation explicitly, whatever scope the caller's session is in."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .infrastructure.models import TABLES, AuditEntry, DocumentFlag, Driver, Pass, iso

TOMBSTONE = "Erased person"
REDACTED = "[erased]"


def _ids(ids: Iterable[str]) -> list[str]:
    return sorted({i for i in ids if i})


def erase(db: Session, organisation_id: str, ids: Iterable[str]) -> dict[str, int]:
    """Anonymise the passes and driver records of the persons `ids` names; rows changed per table.

    Passes keep route, stop, dates, status and decision (the fee invoice and the audit trail depend on them) and lose
    the rider's cached name and the free text. A driver row stays (trips and routes reference it) with a tombstone name,
    no licence number or phone, and is inactive. Positions are about vehicles and are purged on their own schedule.
    The audit entries hold ids and actions only, so there is nothing to blank. Replaying changes nothing more."""
    ids = _ids(ids)
    changed = {Pass.__tablename__: 0, Driver.__tablename__: 0}
    if not ids:
        return changed
    for p in db.scalars(select(Pass).where(Pass.organisation_id == organisation_id, Pass.person_id.in_(ids))):
        if p.person_name is not None or p.reason is not None or p.capacity_override_reason is not None:
            p.person_name = p.reason = p.capacity_override_reason = None
            changed[Pass.__tablename__] += 1
    for d in db.scalars(select(Driver).where(Driver.organisation_id == organisation_id, Driver.person_id.in_(ids))):
        if (d.name, d.licence_no, d.phone, d.active) != (TOMBSTONE, REDACTED, None, False):
            d.name, d.licence_no, d.phone, d.active = TOMBSTONE, REDACTED, None, False
            changed[Driver.__tablename__] += 1
    db.flush()
    return changed


def _value(v: Any) -> Any:
    if isinstance(v, (datetime, date)):
        return iso(v)
    return v


def _dict(row: Any) -> dict[str, Any]:
    return {c.name: _value(getattr(row, c.name)) for c in row.__table__.columns}


def export(db: Session, organisation_id: str, ids: Iterable[str]) -> dict[str, list[dict[str, Any]]]:
    """Every row of this module about the persons `ids` names, by table (every table present, most empty)."""
    ids = _ids(ids)
    out: dict[str, list[dict[str, Any]]] = {t.name: [] for t in TABLES}
    if not ids:
        return out
    passes = list(
        db.scalars(
            select(Pass).where(Pass.organisation_id == organisation_id, Pass.person_id.in_(ids)).order_by(Pass.id)
        )
    )
    drivers = list(
        db.scalars(
            select(Driver)
            .where(Driver.organisation_id == organisation_id, Driver.person_id.in_(ids))
            .order_by(Driver.id)
        )
    )
    out[Pass.__tablename__] = [_dict(r) for r in passes]
    out[Driver.__tablename__] = [_dict(r) for r in drivers]
    driver_ids = [d.id for d in drivers]
    if driver_ids:
        flags = db.scalars(
            select(DocumentFlag)
            .where(
                DocumentFlag.organisation_id == organisation_id,
                DocumentFlag.subject == "driver",
                DocumentFlag.subject_id.in_(driver_ids),
            )
            .order_by(DocumentFlag.id)
        )
        out[DocumentFlag.__tablename__] = [_dict(r) for r in flags]
    entity_ids = ids + [p.id for p in passes] + driver_ids
    audit = db.scalars(
        select(AuditEntry)
        .where(
            AuditEntry.organisation_id == organisation_id,
            AuditEntry.entity_id.in_(entity_ids),
        )
        .order_by(AuditEntry.id)
    )
    out[AuditEntry.__tablename__] = [_dict(r) for r in audit]
    return out


PERSON_DATA = {"tables": [t.name for t in TABLES], "export": export}
