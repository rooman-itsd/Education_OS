"""Erasing a person's applications (DPDP s.12(3), gap D9) and the per-person export contribution (gap D8); ADR-0009.

- `erase` anonymises the applications whose `applicant_user_id` is one of the ids, deletes their uploaded documents,
  blanks offer notes and decline reasons, and blanks the detail of their audit entries. It keeps the admission
  decision record: status, dates, programme, academic year, merit list rank and score, offer status and dates.
- `export` returns the rows about those ids, by table, for every table this module owns.

Registered on the `eos.person_data` and `eos.event_consumers` entry points in backend/pyproject.toml. Every query
filters on the organisation explicitly. Both operations are idempotent."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from sqlalchemy import delete, null, select
from sqlalchemy.orm import Session

from .infrastructure.models import (
    TABLES,
    Application,
    ApplicationDocument,
    AuditEntry,
    MeritListEntry,
    Offer,
    iso,
)

FIRST_NAME = "Erased"
LAST_NAME = "person"


def tombstone_email(application_id: str) -> str:
    return f"erased-{application_id}@erased.invalid"


def _applications(db: Session, organisation_id: str, ids: Iterable[str]) -> list[Application]:
    ids = sorted({i for i in ids if i})
    if not ids:
        return []
    query = select(Application).where(
        Application.organisation_id == organisation_id, Application.applicant_user_id.in_(ids)
    )
    return list(db.scalars(query.order_by(Application.id)))


def _entity_ids(db: Session, organisation_id: str, applications: list[Application]) -> list[str]:
    """Ids of the applications, their documents and their offers: the audit entities that are about the person."""
    app_ids = [a.id for a in applications]
    if not app_ids:
        return []
    docs = db.scalars(
        select(ApplicationDocument.id).where(
            ApplicationDocument.organisation_id == organisation_id, ApplicationDocument.application_id.in_(app_ids)
        )
    )
    offers = db.scalars(
        select(Offer.id).where(Offer.organisation_id == organisation_id, Offer.application_id.in_(app_ids))
    )
    return [*app_ids, *docs, *offers]


def erase(db: Session, organisation_id: str, ids: Iterable[str]) -> dict[str, int]:
    """Erase what this module holds about the persons `ids` names. Returns rows changed per table."""
    changed = {
        Application.__tablename__: 0,
        ApplicationDocument.__tablename__: 0,
        Offer.__tablename__: 0,
        AuditEntry.__tablename__: 0,
    }
    applications = _applications(db, organisation_id, ids)
    if not applications:
        return changed
    app_ids = [a.id for a in applications]
    entity_ids = _entity_ids(db, organisation_id, applications)

    for app in applications:
        email = tombstone_email(app.id)
        if (
            app.applicant_first_name == FIRST_NAME
            and app.applicant_last_name == LAST_NAME
            and app.applicant_email == email
            and app.applicant_phone is None
            and app.applicant_date_of_birth is None
        ):
            continue
        app.applicant_first_name, app.applicant_last_name = FIRST_NAME, LAST_NAME
        app.applicant_email = email
        app.applicant_phone = None
        app.applicant_date_of_birth = None
        changed[Application.__tablename__] += 1

    # The uploaded documents exist only to support the application; the files stay in platform/documents.
    result = db.execute(
        delete(ApplicationDocument).where(
            ApplicationDocument.organisation_id == organisation_id, ApplicationDocument.application_id.in_(app_ids)
        )
    )
    changed[ApplicationDocument.__tablename__] = result.rowcount or 0

    offers = db.scalars(
        select(Offer).where(Offer.organisation_id == organisation_id, Offer.application_id.in_(app_ids))
    )
    for offer in offers:
        if offer.note is None and offer.decline_reason is None:
            continue
        offer.note = None
        offer.decline_reason = None
        changed[Offer.__tablename__] += 1

    entries = db.scalars(
        select(AuditEntry).where(
            AuditEntry.organisation_id == organisation_id,
            AuditEntry.entity_id.in_(entity_ids),
            AuditEntry.detail.is_not(None),
            AuditEntry.detail.is_not(null()),
        )
    )
    for entry in entries:
        entry.detail = null()  # SQL NULL, not the JSON value null
        changed[AuditEntry.__tablename__] += 1
    db.flush()
    return changed


def _audit_dict(entry: AuditEntry) -> dict[str, Any]:
    return {
        "id": entry.id,
        "actor": entry.actor,
        "action": entry.action,
        "entity": entry.entity,
        "entity_id": entry.entity_id,
        "detail": entry.detail,
        "occurred_at": iso(entry.occurred_at),
    }


def export(db: Session, organisation_id: str, ids: Iterable[str]) -> dict[str, list[dict[str, Any]]]:
    """Every row of this module about the persons `ids` names, by table. Merit lists themselves are not about a
    person, so that table is always empty; the person's place in one is in merit_list_entry."""
    applications = _applications(db, organisation_id, ids)
    app_ids = [a.id for a in applications]
    out: dict[str, list[dict[str, Any]]] = {t.name: [] for t in TABLES}
    if not app_ids:
        return out
    out[Application.__tablename__] = [{**a.to_dict(), "applicant_user_id": a.applicant_user_id} for a in applications]
    docs = db.scalars(
        select(ApplicationDocument)
        .where(ApplicationDocument.organisation_id == organisation_id, ApplicationDocument.application_id.in_(app_ids))
        .order_by(ApplicationDocument.id)
    )
    out[ApplicationDocument.__tablename__] = [d.to_dict() for d in docs]
    offers = db.scalars(
        select(Offer)
        .where(Offer.organisation_id == organisation_id, Offer.application_id.in_(app_ids))
        .order_by(Offer.id)
    )
    out[Offer.__tablename__] = [o.to_dict() for o in offers]
    ranks = db.scalars(
        select(MeritListEntry)
        .where(MeritListEntry.organisation_id == organisation_id, MeritListEntry.application_id.in_(app_ids))
        .order_by(MeritListEntry.id)
    )
    out[MeritListEntry.__tablename__] = [{**r.to_dict(), "merit_list_id": r.merit_list_id} for r in ranks]
    entity_ids = [i["id"] for i in out[ApplicationDocument.__tablename__]]
    entity_ids += [i["id"] for i in out[Offer.__tablename__]] + app_ids
    audit = db.scalars(
        select(AuditEntry)
        .where(AuditEntry.organisation_id == organisation_id, AuditEntry.entity_id.in_(entity_ids))
        .order_by(AuditEntry.occurred_at, AuditEntry.id)
    )
    out[AuditEntry.__tablename__] = [_audit_dict(a) for a in audit]
    return out


PERSON_DATA = {"tables": [t.name for t in TABLES], "export": export}
