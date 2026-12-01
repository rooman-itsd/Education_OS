"""Erasing a person, and what this module holds about one, for DPDP s.8 and s.11 (ADR-0009).

Registered twice in backend/pyproject.toml: the two erasure events in `application/consumers.py` call `erase`, and
platform/tenancy's per-person export finds `PERSON_DATA` on the `eos.person_data` entry point.

A learner's rows are keyed by the student-information person id (`attendance_record.student_id`, `section_member`,
`registration_ref`) or by the identity user id, so both are widened through `person_account` first. Only the
columns that name the person the row is ABOUT are matched; `marked_by`, `changed_by` and `opened_by` name whoever
acted and are never matched.

Erasure keeps what exam eligibility and the attendance report depend on (the status, the date and the class of every
record: a legal and regulatory input) and removes what describes the person: the cached names, the free-text remark
and the reasons given for a correction. The subject id stays, so a record now names a tombstone. `person_account` rows
exist only to map ids and are deleted.

Every query names the organisation, whatever scope the caller's session is in."""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from .infrastructure.models import (
    TABLES,
    AttendanceRecordChangeRow,
    AttendanceRecordRow,
    AuditEntry,
    PersonAccount,
    RegistrationRef,
    SectionMember,
    iso,
)

TOMBSTONE = "Erased person"
REDACTED = "[erased]"  # for a NOT NULL text column


def clean_ids(ids: Iterable[str]) -> list[str]:
    """The distinct ids, each a uuid. A malformed id is refused (the relay retries, then dead-letters)."""
    out: list[str] = []
    for value in ids:
        if value is None:
            continue
        try:
            uuid.UUID(str(value))
        except ValueError:
            raise ValueError("an id to erase is not a uuid") from None
        if str(value) not in out:
            out.append(str(value))
    return out


def widen(db: Session, organisation_id: str, ids: list[str]) -> list[str]:
    """`ids` plus the other id of every person they name, through `person_account`."""
    if not ids:
        return []
    accounts = db.scalars(
        select(PersonAccount).where(
            PersonAccount.organisation_id == organisation_id,
            or_(PersonAccount.person_id.in_(ids), PersonAccount.identity_user_id.in_(ids)),
        )
    )
    out = list(ids)
    for account in accounts:
        for value in (account.person_id, account.identity_user_id):
            if value and value not in out:
                out.append(value)
    return out


def _record_ids(db: Session, organisation_id: str, ids: list[str]) -> list[str]:
    query = select(AttendanceRecordRow.id).where(
        AttendanceRecordRow.organisation_id == organisation_id, AttendanceRecordRow.student_id.in_(ids)
    )
    return list(db.scalars(query))


def _erase_audit(db: Session, org: str, entity_ids: list[str], ids: list[str]) -> int:
    """Audit entries about the person's rows keep actor, action, entity and time and lose before, after and reason
    (a correction's reason is free text). The session entry listing who was marked drops the person's key."""
    n = db.execute(
        update(AuditEntry)
        .where(
            AuditEntry.organisation_id == org,
            AuditEntry.entity_id.in_(entity_ids),
            or_(AuditEntry.before.is_not(None), AuditEntry.after.is_not(None), AuditEntry.reason.is_not(None)),
        )
        .values(before=None, after=None, reason=None)
    ).rowcount
    marked = db.scalars(
        select(AuditEntry).where(AuditEntry.organisation_id == org, AuditEntry.action == "attendance-record.marked")
    )
    for entry in marked:
        records = (entry.after or {}).get("records")
        if isinstance(records, dict) and any(i in records for i in ids):
            entry.after = {**entry.after, "records": {k: v for k, v in records.items() if k not in ids}}
            n += 1
    return n


def erase(db: Session, organisation_id: str, ids: Iterable[str]) -> dict[str, int]:
    """Erase the persons `ids` names in one organisation. Returns the rows changed per table; a second call changes
    nothing. The caller commits."""
    ids = widen(db, organisation_id, clean_ids(ids))
    changed: dict[str, int] = {}
    if not ids:
        return changed
    org = organisation_id

    records = _record_ids(db, org, ids)
    if records:
        changed[AttendanceRecordRow.__tablename__] = db.execute(
            update(AttendanceRecordRow)
            .where(
                AttendanceRecordRow.organisation_id == org,
                AttendanceRecordRow.id.in_(records),
                AttendanceRecordRow.remark.is_not(None),
            )
            .values(remark=None)
        ).rowcount
        changed[AttendanceRecordChangeRow.__tablename__] = db.execute(
            update(AttendanceRecordChangeRow)
            .where(
                AttendanceRecordChangeRow.organisation_id == org,
                AttendanceRecordChangeRow.attendance_record_id.in_(records),
                AttendanceRecordChangeRow.reason != REDACTED,
            )
            .values(reason=REDACTED)  # NOT NULL; the from and to status of the correction stay
        ).rowcount

    changed[AuditEntry.__tablename__] = _erase_audit(db, org, [*records, *ids], ids)

    changed[SectionMember.__tablename__] = db.execute(
        update(SectionMember)
        .where(
            SectionMember.organisation_id == org,
            SectionMember.student_id.in_(ids),
            SectionMember.student_name.is_not(None),
        )
        .values(student_name=None)
    ).rowcount
    changed[RegistrationRef.__tablename__] = db.execute(
        update(RegistrationRef)
        .where(
            RegistrationRef.organisation_id == org,
            RegistrationRef.student_id.in_(ids),
            RegistrationRef.student_name.is_not(None),
        )
        .values(student_name=None)
    ).rowcount
    # Last, so a second event naming only the user id still widens to the person on a replay of the first.
    changed[PersonAccount.__tablename__] = db.execute(
        PersonAccount.__table__.delete().where(
            PersonAccount.organisation_id == org,
            or_(PersonAccount.person_id.in_(ids), PersonAccount.identity_user_id.in_(ids)),
        )
    ).rowcount
    return {table: n for table, n in changed.items() if n}


# ---------------------------------------------------------------- export


def _value(value: Any) -> Any:
    if isinstance(value, datetime | date | time):
        return iso(value)
    if isinstance(value, Decimal):
        return str(value)
    return value


def _dict(row) -> dict[str, Any]:
    return {c.name: _value(getattr(row, c.name)) for c in row.__table__.columns}


def _rows(db: Session, model, where) -> list[dict[str, Any]]:
    return [_dict(r) for r in db.scalars(select(model).where(where).order_by(model.id))]


def export(db: Session, organisation_id: str, ids: Iterable[str]) -> dict[str, list[dict[str, Any]]]:
    """Every row of this module about the persons `ids` names (the person id or the identity user id), by table.
    Tables that hold nothing about a person (timetables, classes, sessions, term, offering, section and assignment
    read models, processed events) are present and empty."""
    org = organisation_id
    wanted = widen(db, org, [i for i in set(ids) if i])
    out: dict[str, list[dict[str, Any]]] = {t.name: [] for t in TABLES}
    if not wanted:
        return out
    records = _record_ids(db, org, wanted)
    out[AttendanceRecordRow.__tablename__] = _rows(
        db,
        AttendanceRecordRow,
        (AttendanceRecordRow.organisation_id == org) & AttendanceRecordRow.student_id.in_(wanted),
    )
    if records:
        out[AttendanceRecordChangeRow.__tablename__] = _rows(
            db,
            AttendanceRecordChangeRow,
            (AttendanceRecordChangeRow.organisation_id == org)
            & AttendanceRecordChangeRow.attendance_record_id.in_(records),
        )
    out[SectionMember.__tablename__] = _rows(
        db, SectionMember, (SectionMember.organisation_id == org) & SectionMember.student_id.in_(wanted)
    )
    out[RegistrationRef.__tablename__] = _rows(
        db, RegistrationRef, (RegistrationRef.organisation_id == org) & RegistrationRef.student_id.in_(wanted)
    )
    out[PersonAccount.__tablename__] = _rows(
        db,
        PersonAccount,
        (PersonAccount.organisation_id == org)
        & or_(PersonAccount.person_id.in_(wanted), PersonAccount.identity_user_id.in_(wanted)),
    )
    out[AuditEntry.__tablename__] = _rows(
        db, AuditEntry, (AuditEntry.organisation_id == org) & AuditEntry.entity_id.in_([*records, *wanted])
    )
    return out


PERSON_DATA = {"tables": [t.name for t in TABLES], "export": export}
