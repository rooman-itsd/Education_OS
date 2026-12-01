"""What examinations holds about one person: erasure and the per-person export (DPDP s.8 and s.11, ADR-0009).

Erasure starts from `identity.user.erased` (`{user_id}`) or `student-information.person.erased` (`{person_id,
identity_user_id}`) and is applied by the handlers in application/consumers.py. Ids are matched against the columns that
name the person a row is ABOUT (`student_id`, `person_id`, `staff_id`, a person account's two ids), never against the
columns that name who acted (`entered_by`, `overridden_by`, `approved_by`...).

University regulations require marks and results to be kept, so a candidate's eligibility status, marks, results, grades
and hall-ticket facts stay with the subject id (which now names a tombstone). What goes is free text that can describe
the person: override and eligibility reason details, moderation and revision remarks, a withheld ticket's reason, a
duty's cancellation reason, and the personal parts of the audit trail. The person's `person_account` and `person_status` rows are deleted.

`PERSON_DATA` is registered on the `eos.person_data` entry point: platform/tenancy's export finds the person's rows
here without importing this module. Every query filters on the organisation explicitly, whatever the session's scope."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from .infrastructure.models import (
    TABLES,
    AuditEntry,
    CandidateRow,
    ExamDutyRow,
    HallTicketRow,
    MarkEntryRow,
    PersonAccount,
    PersonStatus,
    RegistrationRef,
    ResultRow,
    iso,
)

TOMBSTONE = "[erased]"


def _clean(ids: Iterable[str]) -> list[str]:
    return sorted({i for i in ids if i})


def widen(db: Session, organisation_id: str, ids: Iterable[str]) -> list[str]:
    """`ids` plus the other id of each person account they name: a learner's rows may be keyed by either."""
    ids = _clean(ids)
    if not ids:
        return []
    query = select(PersonAccount).where(
        PersonAccount.organisation_id == organisation_id,
        or_(PersonAccount.person_id.in_(ids), PersonAccount.identity_user_id.in_(ids)),
    )
    out = set(ids)
    for row in db.scalars(query):
        out.add(row.person_id)
        if row.identity_user_id:
            out.add(row.identity_user_id)
    return sorted(out)


def _of(db: Session, model, column, organisation_id: str, ids: list[str]) -> list:
    if not ids:
        return []
    query = select(model).where(model.organisation_id == organisation_id, column.in_(ids))
    return list(db.scalars(query.order_by(model.id)))


def _marks(db: Session, organisation_id: str, candidates: list[CandidateRow]) -> list[MarkEntryRow]:
    if not candidates:
        return []
    query = select(MarkEntryRow).where(
        MarkEntryRow.organisation_id == organisation_id,
        MarkEntryRow.candidate_id.in_([c.id for c in candidates]),
    )
    return list(db.scalars(query.order_by(MarkEntryRow.id)))


def _set(row, **values) -> bool:
    """Set the columns that differ; true when something changed."""
    changed = False
    for name, value in values.items():
        if getattr(row, name) != value:
            setattr(row, name, value)
            changed = True
    return changed


def _audit(db: Session, organisation_id: str, entity_ids: list[str]) -> list[AuditEntry]:
    if not entity_ids:
        return []
    query = select(AuditEntry).where(
        AuditEntry.organisation_id == organisation_id, AuditEntry.entity_id.in_(entity_ids)
    )
    return list(db.scalars(query.order_by(AuditEntry.id)))


def erase(db: Session, organisation_id: str, ids: Iterable[str]) -> dict[str, int]:
    """Anonymise this organisation's rows about the persons `ids` names; returns the rows changed per table. Replaying it
    changes nothing more. The caller commits."""
    ids = widen(db, organisation_id, ids)
    done: dict[str, int] = {}
    if not ids:
        return done

    candidates = _of(db, CandidateRow, CandidateRow.student_id, organisation_id, ids)
    marks = _marks(db, organisation_id, candidates)
    results = _of(db, ResultRow, ResultRow.student_id, organisation_id, ids)
    tickets = _of(db, HallTicketRow, HallTicketRow.student_id, organisation_id, ids)
    duties = _of(db, ExamDutyRow, ExamDutyRow.staff_id, organisation_id, ids)
    registrations = _of(db, RegistrationRef, RegistrationRef.person_id, organisation_id, ids)
    accounts = _of(db, PersonAccount, PersonAccount.person_id, organisation_id, ids) + [
        a
        for a in _of(db, PersonAccount, PersonAccount.identity_user_id, organisation_id, ids)
        if a.person_id not in ids
    ]

    # Audit entries about the person's own rows; read before anything changes (they are keyed by id, not by content).
    entity_ids = _clean([*ids, *(r.id for r in [*candidates, *marks, *results, *tickets, *duties, *registrations])])

    def count(table: str, n: int) -> None:
        if n:
            done[table] = n

    n = 0
    for c in candidates:
        # The status stays (the eligibility decision is part of the record); each reason keeps its code, loses its detail.
        reasons = [{"code": r.get("code")} if isinstance(r, dict) else r for r in c.eligibility_reasons or []]
        n += _set(c, override_reason=None, eligibility_reasons=reasons)
    count(CandidateRow.__tablename__, n)
    count(MarkEntryRow.__tablename__, sum(_set(m, moderation_reason=None) for m in marks))
    count(ResultRow.__tablename__, sum(_set(r, revision_reason=None) for r in results))
    count(HallTicketRow.__tablename__, sum(_set(t, reason=None) for t in tickets))
    count(ExamDutyRow.__tablename__, sum(_set(d, cancel_reason=None) for d in duties))

    n = 0
    for entry in _audit(db, organisation_id, entity_ids):
        n += _set(entry, before=None, after=None, reason=None, summary=TOMBSTONE)
    count(AuditEntry.__tablename__, n)

    for account in accounts:
        db.delete(account)
    count(PersonAccount.__tablename__, len(accounts))
    statuses = _of(
        db, PersonStatus, PersonStatus.person_id, organisation_id, ids
    )  # a copy of student-information's status
    for status in statuses:
        db.delete(status)
    count(PersonStatus.__tablename__, len(statuses))
    db.flush()
    return done


def _plain(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return iso(value)
    if isinstance(value, Decimal):
        return str(value)
    return value


def _dict(row) -> dict[str, Any]:
    return {c.key: _plain(getattr(row, c.key)) for c in row.__mapper__.column_attrs}


def export(db: Session, organisation_id: str, ids: Iterable[str]) -> dict[str, list[dict[str, Any]]]:
    """Every row of this module about the persons `ids` names, by table; tables that hold none are present and empty."""
    ids = widen(db, organisation_id, ids)
    candidates = _of(db, CandidateRow, CandidateRow.student_id, organisation_id, ids)
    marks = _marks(db, organisation_id, candidates)
    results = _of(db, ResultRow, ResultRow.student_id, organisation_id, ids)
    tickets = _of(db, HallTicketRow, HallTicketRow.student_id, organisation_id, ids)
    duties = _of(db, ExamDutyRow, ExamDutyRow.staff_id, organisation_id, ids)
    registrations = _of(db, RegistrationRef, RegistrationRef.person_id, organisation_id, ids)
    accounts = {
        a.id: a
        for a in [
            *_of(db, PersonAccount, PersonAccount.person_id, organisation_id, ids),
            *_of(db, PersonAccount, PersonAccount.identity_user_id, organisation_id, ids),
        ]
    }
    entity_ids = _clean([*ids, *(r.id for r in [*candidates, *marks, *results, *tickets, *duties, *registrations])])
    found = {
        CandidateRow.__tablename__: candidates,
        MarkEntryRow.__tablename__: marks,
        ResultRow.__tablename__: results,
        HallTicketRow.__tablename__: tickets,
        ExamDutyRow.__tablename__: duties,
        RegistrationRef.__tablename__: registrations,
        PersonAccount.__tablename__: list(accounts.values()),
        PersonStatus.__tablename__: _of(db, PersonStatus, PersonStatus.person_id, organisation_id, ids),
        AuditEntry.__tablename__: _audit(db, organisation_id, entity_ids),
    }
    return {t.name: [_dict(r) for r in found.get(t.name, [])] for t in TABLES}


PERSON_DATA = {"tables": [t.name for t in TABLES], "export": export}
