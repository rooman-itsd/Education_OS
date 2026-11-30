"""Erasing a person (DPDP s.12(3), gap D9; ADR-0009) and the per-person export contribution (gap D8).

`erase` is called by the handlers in application/consumers.py for `identity.user.erased` and
`student-information.person.erased`; `export` is registered on the `eos.person_data` entry point in
backend/pyproject.toml and is called by platform/tenancy without importing this module.

Enrolments and registrations are kept (roll number, programme, dates, status: other modules and transcripts depend
on them); the cached student name becomes a tombstone and free-text reasons are removed. Every query filters on the
organisation explicitly, whatever scope the caller's session is in."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .infrastructure.models import (
    TABLES,
    AuditEntry,
    CourseRegistration,
    OfferingRef,
    ProcessedEvent,
    ProgrammeEnrolment,
    RegistrationWindow,
    RollNumberCounter,
    SectionRef,
    TermRef,
    iso,
)

TOMBSTONE = "Erased person"


def _ids(ids: Iterable[str]) -> list[str]:
    return sorted({str(i) for i in ids if i})


def erase(db: Session, organisation_id: str, ids: Iterable[str]) -> dict[str, int]:
    """Anonymise what this module holds about the persons `ids` names; returns rows changed per table."""
    ids = _ids(ids)
    changed: dict[str, int] = {}
    if not ids:
        return changed

    enrolments = list(
        db.scalars(
            select(ProgrammeEnrolment).where(
                ProgrammeEnrolment.organisation_id == organisation_id, ProgrammeEnrolment.person_id.in_(ids)
            )
        )
    )
    n = 0
    for row in enrolments:
        if row.student_name != TOMBSTONE or row.end_reason is not None:
            row.student_name, row.end_reason = TOMBSTONE, None
            n += 1
    if n:
        changed[ProgrammeEnrolment.__tablename__] = n

    registrations = list(
        db.scalars(
            select(CourseRegistration).where(
                CourseRegistration.organisation_id == organisation_id, CourseRegistration.person_id.in_(ids)
            )
        )
    )
    n = 0
    for reg in registrations:
        if reg.withdrawal_reason is not None:
            reg.withdrawal_reason = None
            n += 1
    if n:
        changed[CourseRegistration.__tablename__] = n

    entity_ids = set(ids) | {r.id for r in enrolments} | {r.id for r in registrations}
    n = 0
    for entry in db.scalars(
        select(AuditEntry).where(
            AuditEntry.organisation_id == organisation_id,
            AuditEntry.entity_id.in_(sorted(entity_ids)),
            AuditEntry.detail.is_not(None),
        )
    ):
        entry.detail = None
        n += 1
    if n:
        changed[AuditEntry.__tablename__] = n
    db.flush()
    return changed


def _rows(db: Session, model, organisation_id: str, column, ids: list[str]) -> list[dict[str, Any]]:
    if not ids:
        return []
    query = select(model).where(model.organisation_id == organisation_id, column.in_(ids))
    return list(db.scalars(query.order_by(model.id)))


def _audit_dict(row: AuditEntry) -> dict[str, Any]:
    return {
        "id": row.id,
        "organisation_id": row.organisation_id,
        "actor": row.actor,
        "action": row.action,
        "entity": row.entity,
        "entity_id": row.entity_id,
        "detail": row.detail,
        "occurred_at": iso(row.occurred_at),
    }


def export(db: Session, organisation_id: str, ids: Iterable[str]) -> dict[str, list[dict[str, Any]]]:
    """Every row of this module about the persons `ids` names, by table (empty for tables holding none)."""
    ids = _ids(ids)
    enrolments = _rows(db, ProgrammeEnrolment, organisation_id, ProgrammeEnrolment.person_id, ids)
    registrations = _rows(db, CourseRegistration, organisation_id, CourseRegistration.person_id, ids)
    entity_ids = sorted(set(ids) | {r.id for r in enrolments} | {r.id for r in registrations})
    audit = _rows(db, AuditEntry, organisation_id, AuditEntry.entity_id, entity_ids)
    out: dict[str, list[dict[str, Any]]] = {t.name: [] for t in TABLES}
    out[ProgrammeEnrolment.__tablename__] = [r.to_dict() for r in enrolments]
    out[CourseRegistration.__tablename__] = [r.to_dict() for r in registrations]
    out[AuditEntry.__tablename__] = [_audit_dict(r) for r in audit]
    # Organisation-wide reference and bookkeeping tables (counters, windows, copies of academic-management's data,
    # processed event ids) hold nothing about a person: they stay empty here.
    for model in (RollNumberCounter, RegistrationWindow, TermRef, OfferingRef, SectionRef, ProcessedEvent):
        out.setdefault(model.__tablename__, [])
    return out


PERSON_DATA = {"tables": [t.name for t in TABLES], "export": export}
