"""Erasing a person and exporting what hostel holds about them (DPDP s.11, s.12(3); ADR-0009).

Erasure (`erase`, run by the handlers in application/consumers.py):
- allocations: room, bed, dates and status kept (occupancy history); name and every free-text note become NULL
- leave requests: dates, hostel, status and gate times kept; name and contact phone NULL; destination and reason
  "[erased]" (NOT NULL columns); the warden's decision reason NULL
- visits: deleted (a visit log exists only for the resident and their visitor; nothing references a visit)
- incidents: kept as safety records (category, dates, status); description "[erased]", action taken NULL
- audit entries hold ids and the action only, so there is nothing personal to blank and they are kept

Export (`export`, registered on the `eos.person_data` entry point): the person's rows in every table this module owns.

Every query filters on the organisation explicitly, whatever scope the caller's session is in."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, or_, select, update
from sqlalchemy.orm import Session

from .infrastructure.models import (
    TABLES,
    Allocation,
    AuditEntry,
    Incident,
    LeaveRequest,
    Visit,
    iso,
)

ERASED_TEXT = "[erased]"


def _ids(ids: Iterable[str]) -> list[str]:
    return sorted({i for i in ids if i})


def _json(value: Any) -> Any:
    if isinstance(value, datetime | date):
        return iso(value)
    if isinstance(value, Decimal):
        return str(value)
    return value


def _row(row) -> dict[str, Any]:
    return {c.name: _json(getattr(row, c.name)) for c in row.__table__.columns}


def erase(db: Session, organisation_id: str, ids: Iterable[str]) -> dict[str, int]:
    """Erase or anonymise everything about the persons `ids` names. Returns rows changed per table; a second call
    changes nothing."""
    ids = _ids(ids)
    changed: dict[str, int] = {}
    if not ids:
        return changed

    def count(model, values: dict[str, Any]) -> None:
        # Only rows not already erased are touched, so a replay changes nothing and counts nothing.
        stale = or_(*[getattr(model, col).is_distinct_from(val) for col, val in values.items()])
        res = db.execute(
            update(model)
            .where(model.organisation_id == organisation_id, model.person_id.in_(ids), stale)
            .values(**values)
            .execution_options(synchronize_session=False)
        )
        changed[model.__tablename__] = res.rowcount or 0

    count(Allocation, {"person_name": None, "notes": None, "condition_notes": None, "cancel_reason": None})
    count(
        LeaveRequest,
        {
            "person_name": None,
            "destination": ERASED_TEXT,
            "reason": ERASED_TEXT,
            "contact_phone": None,
            "decision_reason": None,
        },
    )
    count(Incident, {"description": ERASED_TEXT, "action_taken": None})
    res = db.execute(
        delete(Visit)
        .where(Visit.organisation_id == organisation_id, Visit.person_id.in_(ids))
        .execution_options(synchronize_session=False)
    )
    changed[Visit.__tablename__] = res.rowcount or 0
    db.expire_all()
    return changed


def _about(db: Session, model, organisation_id: str, ids: list[str]) -> list:
    if not ids:
        return []
    query = select(model).where(model.organisation_id == organisation_id, model.person_id.in_(ids))
    return list(db.scalars(query.order_by(model.id)))


def export(db: Session, organisation_id: str, ids: Iterable[str]) -> dict[str, list[dict[str, Any]]]:
    """Every row of this module about the persons `ids` names, by table (tables about no person are empty)."""
    ids = _ids(ids)
    out: dict[str, list[dict[str, Any]]] = {t.name: [] for t in TABLES}
    entity_ids = set(ids)
    for model in (Allocation, LeaveRequest, Visit, Incident):
        rows = _about(db, model, organisation_id, ids)
        out[model.__tablename__] = [_row(r) for r in rows]
        entity_ids.update(r.id for r in rows)
    if entity_ids:
        audit = db.scalars(
            select(AuditEntry)
            .where(AuditEntry.organisation_id == organisation_id, AuditEntry.entity_id.in_(sorted(entity_ids)))
            .order_by(AuditEntry.occurred_at, AuditEntry.id)
        )
        out[AuditEntry.__tablename__] = [_row(r) for r in audit]
    return out


PERSON_DATA = {"tables": [t.name for t in TABLES], "export": export}
