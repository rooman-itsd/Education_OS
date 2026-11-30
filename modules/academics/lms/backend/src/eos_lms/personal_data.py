"""Erasure and per-person export for lms (DPDP s.11, s.12(3); ADR-0009).

Two events start an erasure, handled here and registered in `application/consumers.CONSUMERS` (this module imports
neither publisher): `identity.user.erased` (`user_id`) and `student-information.person.erased` (`person_id`, and
`identity_user_id` when linked). A learner's rows are keyed by the person id or by the identity user id (docs/prd.md
LQ6), so the ids are first widened through `person_account`; that table's rows for the person are then deleted.

What happens, by table (subject columns only; `created_by`, `graded_by` and the like say who acted, so they never
select a row, except the author of a discussion post or thread, whose text is theirs):
- submission: the text and the file references are removed; the row stays (attempt, time, late, status), because
  attempts are counted and never deleted (FR-20);
- quiz_attempt: answers removed; scores kept (academic record);
- grade: points kept (academic record); feedback and change reason removed;
- discussion_post and discussion_thread authored by the person: body becomes "[erased]", so threads stay readable;
- member_ref: the cached student name removed; the registration stays;
- person_account: deleted.
`audit_entry` holds ids, an action and a time only, never content, so it is kept as is.

Idempotent: a repeated event id does nothing (recorded in `processed_event`), and erasing again changes no row.
Every query filters on the organisation explicitly. `export` returns what remains, by table, for every table."""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from eos_core.tenant import resolve_organisation
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from .infrastructure.models import (
    TABLES,
    DiscussionPost,
    DiscussionThread,
    Grade,
    InstructorRef,
    MemberRef,
    PersonAccount,
    ProcessedEvent,
    QuizAttempt,
    Submission,
    iso,
)

log = logging.getLogger("eos.lms")

USER_ERASED = "identity.user.erased"
PERSON_ERASED = "student-information.person.erased"
ERASED = "[erased]"
UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


def _widen(db: Session, organisation_id: str, ids: Iterable[str]) -> list[str]:
    """The ids plus the other id of every person_account row that names one of them."""
    wanted = {i for i in ids if i}
    if not wanted:
        return []
    rows = db.scalars(
        select(PersonAccount).where(
            PersonAccount.organisation_id == organisation_id,
            or_(PersonAccount.person_id.in_(wanted), PersonAccount.identity_user_id.in_(wanted)),
        )
    )
    for row in rows:
        wanted.add(row.person_id)
        if row.identity_user_id:
            wanted.add(row.identity_user_id)
    return sorted(wanted)


def erase(db: Session, organisation_id: str, ids: Iterable[str]) -> dict[str, int]:
    """Erase or anonymise what lms holds about the persons `ids` names; rows changed per table (zero on a replay)."""
    ids = _widen(db, organisation_id, ids)
    changed: dict[str, int] = {}
    if not ids:
        return changed

    def rows(model, column):
        return db.scalars(select(model).where(model.organisation_id == organisation_id, column.in_(ids))).all()

    def count(model, n: int) -> None:
        if n:
            changed[model.__tablename__] = n

    n = 0
    for s in rows(Submission, Submission.student_id):
        if s.text is not None or s.document_ids:
            s.text, s.document_ids = None, []
            n += 1
    count(Submission, n)

    n = 0
    for a in rows(QuizAttempt, QuizAttempt.student_id):
        if a.answers:
            a.answers = []
            n += 1
    count(QuizAttempt, n)

    n = 0
    for g in rows(Grade, Grade.student_id):
        if g.feedback is not None or g.change_reason is not None:
            g.feedback = g.change_reason = None
            n += 1
    count(Grade, n)

    for model in (DiscussionPost, DiscussionThread):
        n = 0
        for d in rows(model, model.created_by):
            if d.body != ERASED:
                d.body = ERASED
                n += 1
        count(model, n)

    n = 0
    for m in rows(MemberRef, MemberRef.student_id):
        if m.student_name is not None:
            m.student_name = None
            n += 1
    count(MemberRef, n)

    accounts = db.scalars(
        select(PersonAccount).where(
            PersonAccount.organisation_id == organisation_id,
            or_(PersonAccount.person_id.in_(ids), PersonAccount.identity_user_id.in_(ids)),
        )
    ).all()
    for account in accounts:
        db.delete(account)
    count(PersonAccount, len(accounts))
    db.flush()
    return changed


def _uuid(payload: dict, name: str, required: bool = True) -> str | None:
    value = payload.get(name)
    if value is None and not required:
        return None
    if not isinstance(value, str) or not UUID.match(value):
        raise ValueError(f"{name} must be a uuid")
    return value


def _handle(db: Session, event, ids_of) -> str:
    organisation_id = event.organisation_id
    if not organisation_id:
        log.warning("lms: %s %s has no organisation; not applied", event.name, event.id)
        return "ignored"
    if resolve_organisation(db) != organisation_id:
        raise RuntimeError("the session is not scoped to the event's organisation")
    payload = event.payload or {}
    if not isinstance(payload, dict):
        raise ValueError("payload must be an object")
    ids = ids_of(payload)
    seen = db.scalars(
        select(ProcessedEvent).where(
            ProcessedEvent.organisation_id == organisation_id, ProcessedEvent.event_id == event.id
        )
    ).first()
    if seen is not None:
        return "duplicate"
    db.add(ProcessedEvent(organisation_id=organisation_id, event_id=event.id, name=event.name))
    db.flush()
    changed = erase(db, organisation_id, ids)
    log.info("lms: %s %s erased %s", event.name, event.id, changed)
    return "applied"


def on_user_erased(db: Session, event) -> str:
    return _handle(db, event, lambda p: [_uuid(p, "user_id")])


def on_person_erased(db: Session, event) -> str:
    return _handle(db, event, lambda p: [_uuid(p, "person_id"), _uuid(p, "identity_user_id", required=False)])


ERASURE_CONSUMERS = {USER_ERASED: on_user_erased, PERSON_ERASED: on_person_erased}


def _value(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return iso(value)
    if isinstance(value, Decimal):
        return str(value)
    return value


def _dict(row) -> dict[str, Any]:
    return {c.key: _value(getattr(row, c.key)) for c in row.__mapper__.column_attrs}


def export(db: Session, organisation_id: str, ids: Iterable[str]) -> dict[str, list[dict[str, Any]]]:
    """Every row of this module about the persons `ids` names (widened through person_account), by table."""
    ids = _widen(db, organisation_id, ids)
    subject = {
        Submission: Submission.student_id,
        QuizAttempt: QuizAttempt.student_id,
        Grade: Grade.student_id,
        DiscussionThread: DiscussionThread.created_by,
        DiscussionPost: DiscussionPost.created_by,
        MemberRef: MemberRef.student_id,
        InstructorRef: InstructorRef.instructor_id,
    }
    out: dict[str, list[dict[str, Any]]] = {t.name: [] for t in TABLES}
    if not ids:
        return out
    for model, column in subject.items():
        query = select(model).where(model.organisation_id == organisation_id, column.in_(ids)).order_by(model.id)
        out[model.__tablename__] = [_dict(r) for r in db.scalars(query)]
    query = (
        select(PersonAccount)
        .where(
            PersonAccount.organisation_id == organisation_id,
            or_(PersonAccount.person_id.in_(ids), PersonAccount.identity_user_id.in_(ids)),
        )
        .order_by(PersonAccount.id)
    )
    out[PersonAccount.__tablename__] = [_dict(r) for r in db.scalars(query)]
    return out


PERSON_DATA = {"tables": [t.name for t in TABLES], "export": export}
