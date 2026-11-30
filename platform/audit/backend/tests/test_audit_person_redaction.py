"""Redacting one erased person's trail (DPDP s.12(3), gaps D9 and D19; ADR-0009). SQLite here; the database function
audit_redact_person() and its refusal are checked in test_audit_postgres.py.

- identity.user.erased tombstones every record of the organisation (and the platform-level copies about it) whose
  entity or payload names the user, keeps actor, action, entity, summary and time, leaves every other record alone,
  and appends one person.redacted record holding the count, not the id
- replaying the event redacts nothing more and appends nothing
- another organisation's records naming the same id are untouched
- a person who is not erased is never redacted: the event's linked account that is still live keeps its trail, and the
  service refuses outright
- student-information.person.erased redacts the person by person id, once the person carries erased_at
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from audit_support import Org
from eos_audit.application import consumers, service
from eos_audit.application.service import AuditError
from eos_audit.domain.models import AuditRecord
from eos_core.db import SessionLocal
from eos_core.tenant import organisation_scope, platform_scope
from eos_identity.application import service as identity
from sqlalchemy import select, text


def _event(name, organisation_id, payload):
    return SimpleNamespace(
        id=str(uuid.uuid4()),
        name=name,
        organisation_id=organisation_id,
        payload=payload,
        actor=None,
        version=1,
        occurred_at=datetime.now(UTC) - timedelta(minutes=1),
        impersonated_by=None,
    )


def _deliver(e) -> None:
    with organisation_scope(e.organisation_id), SessionLocal() as db:
        consumers.CONSUMERS[e.name](db, e)
        db.commit()


def _record(organisation_id, *, entity_id="x-1", after=None, actor=None, context=None) -> str:
    with SessionLocal() as db, organisation_scope(organisation_id) if organisation_id else platform_scope():
        rec, _ = service.record(
            db,
            organisation_id=organisation_id,
            actor=actor,
            module="hostel",
            action="allocation.created",
            entity_type="allocation",
            entity_id=entity_id,
            summary="Allocated",
            after=after,
            context=context,
        )
        db.commit()
        return rec.id


def _get(record_id: str) -> AuditRecord:
    with platform_scope(), SessionLocal() as db:
        return db.get(AuditRecord, record_id)


def _redactions(organisation_id: str) -> list[AuditRecord]:
    with platform_scope(), SessionLocal() as db:
        q = select(AuditRecord).where(
            AuditRecord.organisation_id == organisation_id, AuditRecord.action == service.PERSON_REDACTED
        )
        return list(db.scalars(q))


def _org_with_records():
    with SessionLocal() as db:
        org, other = Org(db), Org(db)
    person = org.member.id
    ids = {
        "entity": _record(org.id, entity_id=person, after={"room": "B-12"}),
        "nested": _record(org.id, after={"residents": [{"id": person, "name": "Asha Rao"}], "room": "B-12"}),
        "someone_else": _record(org.id, after={"person_id": org.writer.id, "name": "Ravi"}),
        "as_actor": _record(org.id, actor=person, after={"person_id": org.writer.id}),
        "platform_copy": _record(None, after={"user_id": person}, context={"organisation_id": org.id}),
        "other_platform": _record(None, after={"user_id": person}, context={"organisation_id": other.id}),
        "other_org": _record(other.id, entity_id=person, after={"person_id": person, "name": "Asha Rao"}),
    }
    return org, other, person, ids


def _erase(org, user) -> None:
    with SessionLocal() as db:
        identity.erase_user(db, organisation_id=org.id, user_id=user.id, actor=org.admin.id)
        db.commit()


def test_an_erased_users_records_become_tombstones_and_nothing_else_changes():
    org, _, person, ids = _org_with_records()
    before = {k: _get(v).to_dict() for k, v in ids.items()}
    _erase(org, org.member)

    _deliver(_event("identity.user.erased", org.id, {"user_id": person, "erased_at": "2026-11-30T10:00:00+00:00"}))

    for key in ("entity", "nested", "platform_copy"):
        rec = _get(ids[key]).to_dict()
        assert rec["redacted"] is True and rec["before"] is None and rec["after"] is None, key
        kept = ("actor", "module", "action", "entity_type", "entity_id", "summary", "context", "occurred_at")
        assert {k: rec[k] for k in kept} == {k: before[key][k] for k in kept}, key
    for key in ("someone_else", "as_actor", "other_platform", "other_org"):
        assert _get(ids[key]).to_dict() == before[key], key

    (redaction,) = _redactions(org.id)
    assert redaction.module == "audit" and redaction.entity_type == "person" and redaction.entity_id == person
    assert redaction.after == {"records_redacted": 3, "erasure_event": "identity.user.erased"}
    assert person not in str(redaction.after)
    erased_events = [
        r for r in _all(org.id) if r.module == "identity" and r.action == "user.erased"
    ]  # the erasure itself is recorded, ids only
    assert len(erased_events) == 1 and erased_events[0].after["user_id"] == person


def _all(organisation_id: str) -> list[AuditRecord]:
    with platform_scope(), SessionLocal() as db:
        return list(db.scalars(select(AuditRecord).where(AuditRecord.organisation_id == organisation_id)))


def test_replaying_the_erasure_redacts_and_records_nothing_more():
    org, _, person, ids = _org_with_records()
    _erase(org, org.member)
    e = _event("identity.user.erased", org.id, {"user_id": person})
    _deliver(e)
    after_first = {r.id: r.to_dict() for r in _all(org.id)}
    _deliver(e)
    _deliver(_event("identity.user.erased", org.id, {"user_id": person}))  # a second erasure event for the same user
    after_replay = {r.id: r.to_dict() for r in _all(org.id)}
    assert {k: v for k, v in after_replay.items() if k in after_first} == after_first
    counts = sorted(r.after["records_redacted"] for r in _redactions(org.id))
    assert counts == [0, 3]  # the second event found nothing left to redact


def test_another_organisation_cannot_redact_the_first_ones_trail():
    org, other, person, ids = _org_with_records()
    _erase(org, org.member)
    # The same id, delivered in the other organisation: not an erased person there
    _deliver(_event("identity.user.erased", other.id, {"user_id": person}))
    assert _get(ids["other_org"]).redacted is False
    assert _get(ids["entity"]).redacted is False  # nor does it touch the first organisation
    assert _redactions(other.id) == [] and _redactions(org.id) == []


def test_a_person_who_is_not_erased_is_never_redacted():
    org, _, person, ids = _org_with_records()
    _deliver(_event("identity.user.erased", org.id, {"user_id": person}))  # the user is still active
    assert not any(_get(v).redacted for v in ids.values())
    assert _redactions(org.id) == []
    with SessionLocal() as db, pytest.raises(AuditError) as refused:
        service.redact_person(db, org.id, person)
    assert refused.value.status == 409
    with SessionLocal() as db, pytest.raises(AuditError):
        service.redact_person(db, org.id, "")


@pytest.fixture
def person_table():
    """student-information's person table as a deployment has it (audit imports no module): id, organisation, erased_at."""
    with SessionLocal() as db:
        db.execute(
            text(
                "CREATE TABLE student_information_person "
                "(id TEXT PRIMARY KEY, organisation_id TEXT NOT NULL, erased_at TIMESTAMP)"
            )
        )
        db.commit()
    try:
        yield
    finally:
        with SessionLocal() as db:
            db.execute(text("DROP TABLE student_information_person"))
            db.commit()


def test_an_erased_learner_record_is_redacted_by_person_id_and_a_live_account_kept(person_table):
    with SessionLocal() as db:
        org = Org(db)
    person, live_account = str(uuid.uuid4()), org.member.id
    learner = _record(org.id, after={"person_id": person, "person_name": "Asha Rao"})
    account = _record(org.id, entity_id=live_account, after={"status": "active"})
    with SessionLocal() as db:
        db.execute(text("INSERT INTO student_information_person VALUES (:p, :o, NULL)"), {"p": person, "o": org.id})
        db.commit()
    e = _event(
        "student-information.person.erased",
        org.id,
        {"organisation_id": org.id, "person_id": person, "identity_user_id": live_account, "erased_at": "x"},
    )
    _deliver(e)
    assert _get(learner).redacted is False  # erased_at not set yet: not an erased person

    with SessionLocal() as db:
        db.execute(
            text("UPDATE student_information_person SET erased_at = CURRENT_TIMESTAMP WHERE id = :p"), {"p": person}
        )
        db.commit()
    _deliver(_event(e.name, e.organisation_id, e.payload))
    assert _get(learner).redacted is True and _get(learner).after is None
    assert _get(account).redacted is False  # the linked account is still live: its trail stays
    assert [r.entity_id for r in _redactions(org.id)] == [person]


def test_both_erasure_events_are_handled_and_declared():
    assert consumers.CONSUMERS["identity.user.erased"] is consumers.on_erased
    assert consumers.CONSUMERS["student-information.person.erased"] is consumers.on_erased
    assert "student-information.person.erased" in consumers.AUDITED
    assert "tenancy.person.exported" in consumers.AUDITED
