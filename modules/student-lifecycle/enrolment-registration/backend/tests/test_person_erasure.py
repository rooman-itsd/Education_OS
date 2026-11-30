"""Erasing a person (DPDP D9, ADR-0009): enrolments and registrations stay, names and free text go; another person
and another organisation are untouched; replays change nothing; the export shows the person's rows only."""

from __future__ import annotations

import types

import pytest
from conftest import add_enrolment, add_offering, add_section, add_term
from eos_core.db import SessionLocal, new_id, utcnow
from eos_core.tenant import organisation_scope
from eos_enrolment_registration import personal_data
from eos_enrolment_registration.application.consumers import APPLIED, CONSUMERS, DUPLICATE, IGNORED
from eos_enrolment_registration.infrastructure.models import (
    TABLES,
    AuditEntry,
    CourseRegistration,
    ProcessedEvent,
    ProgrammeEnrolment,
)
from sqlalchemy import select

USER_ERASED = "identity.user.erased"
PERSON_ERASED = "student-information.person.erased"


def _org() -> str:
    return new_id()


def _seed(org: str, name: str) -> dict:
    """An enrolment with an end reason, a withdrawn registration and audit rows, committed."""
    person = new_id()
    with SessionLocal() as db, organisation_scope(org):
        db.info["organisation_id"] = org
        enrolment = add_enrolment(db, org, person_id=person, student_name=name, end_reason=f"{name} left")
        term = add_term(db, org)
        offering = add_offering(db, org, term.academic_period_id)
        section = add_section(db, offering)
        reg = CourseRegistration(
            organisation_id=org,
            programme_enrolment_id=enrolment.id,
            person_id=person,
            course_offering_id=offering.course_offering_id,
            section_id=section.section_id,
            academic_period_id=term.academic_period_id,
            section_since=utcnow().date(),
            confirmed_by="staff-1",
            status="withdrawn",
            withdrawal_reason=f"{name} was ill",
        )
        db.add(reg)
        db.flush()
        for entity, entity_id in (("programme_enrolment", enrolment.id), ("course_registration", reg.id)):
            db.add(
                AuditEntry(
                    organisation_id=org,
                    actor="staff-1",
                    action="x",
                    entity=entity,
                    entity_id=entity_id,
                    detail={"name": name},
                )
            )
        db.commit()
        return {"person": person, "enrolment": enrolment.id, "registration": reg.id}


def _snapshot(org: str, ids: dict) -> dict:
    with SessionLocal() as db, organisation_scope(org):
        db.info["organisation_id"] = org
        return {t: rows for t, rows in personal_data.export(db, org, [ids["person"]]).items()}


def _event(org: str | None, name: str, payload: dict, event_id: str | None = None):
    return types.SimpleNamespace(
        id=event_id or new_id(),
        name=name,
        organisation_id=org,
        payload=payload,
        occurred_at=utcnow(),
        version=1,
        actor=None,
    )


def _run(org: str | None, name: str, payload: dict, event_id: str | None = None) -> str:
    event = _event(org, name, payload, event_id)
    with SessionLocal() as db:
        if org is None:
            outcome = CONSUMERS[name](db, event)
        else:
            with organisation_scope(org):
                db.info["organisation_id"] = org
                outcome = CONSUMERS[name](db, event)
        db.commit()
    return outcome


def _erase_person(org: str, ids: dict, event_id: str | None = None) -> str:
    return _run(
        org,
        PERSON_ERASED,
        {
            "organisation_id": org,
            "person_id": ids["person"],
            "identity_user_id": None,
            "erased_at": "2026-11-30T00:00:00+00:00",
        },
        event_id,
    )


def test_both_events_are_consumed():
    assert set(CONSUMERS) == {USER_ERASED, PERSON_ERASED}


@pytest.mark.parametrize("name", [USER_ERASED, PERSON_ERASED])
def test_erasure_anonymises_the_person_and_leaves_another_person_untouched(name):
    org = _org()
    asha, ravi = _seed(org, "Asha Rao"), _seed(org, "Ravi Nair")
    ravi_before = _snapshot(org, ravi)
    payload = (
        {"user_id": asha["person"], "erased_at": "2026-11-30T00:00:00+00:00"}
        if name == USER_ERASED
        else {
            "organisation_id": org,
            "person_id": new_id(),
            "identity_user_id": asha["person"],
            "erased_at": "2026-11-30T00:00:00+00:00",
        }
    )
    assert _run(org, name, payload) == APPLIED

    with SessionLocal() as db:
        e = db.get(ProgrammeEnrolment, asha["enrolment"])
        assert (e.student_name, e.end_reason) == ("Erased person", None)
        assert e.person_id == asha["person"] and e.roll_number and e.status == "active"
        r = db.get(CourseRegistration, asha["registration"])
        assert r.withdrawal_reason is None and r.status == "withdrawn" and r.person_id == asha["person"]
        audit = db.scalars(
            select(AuditEntry).where(AuditEntry.entity_id.in_([asha["enrolment"], asha["registration"]]))
        ).all()
        assert len(audit) == 2 and all(a.detail is None and a.action == "x" for a in audit)
    assert _snapshot(org, ravi) == ravi_before
    assert ravi_before["enrolment_registration_programme_enrolment"][0]["student_name"] == "Ravi Nair"


def test_replays_change_nothing_more():
    org = _org()
    asha = _seed(org, "Asha Rao")
    event_id = new_id()
    assert _erase_person(org, asha, event_id) == APPLIED
    after = _snapshot(org, asha)
    assert _erase_person(org, asha, event_id) == DUPLICATE
    assert _erase_person(org, asha) == APPLIED  # a second event: nothing left to change
    assert _snapshot(org, asha) == after
    with SessionLocal() as db:
        assert db.query(ProcessedEvent).filter_by(organisation_id=org, event_id=event_id).count() == 1
        assert db.query(ProcessedEvent).filter_by(organisation_id=org).count() == 2


def test_another_organisation_cannot_erase_this_ones_rows():
    org_a, org_b = _org(), _org()
    asha = _seed(org_a, "Asha Rao")
    before = _snapshot(org_a, asha)
    _erase_person(org_b, asha)
    assert _snapshot(org_a, asha) == before
    with SessionLocal() as db, organisation_scope(org_b):
        db.info["organisation_id"] = org_b
        assert all(rows == [] for rows in personal_data.export(db, org_b, [asha["person"]]).values())


def test_malformed_ids_raise_and_a_missing_organisation_is_ignored():
    org = _org()
    with pytest.raises(ValueError):
        _run(org, USER_ERASED, {"user_id": "not-a-uuid"})
    with pytest.raises(ValueError):
        _run(org, PERSON_ERASED, {"person_id": new_id(), "identity_user_id": "nope"})
    assert _run(None, USER_ERASED, {"user_id": new_id()}) == IGNORED


def test_export_holds_the_persons_rows_only_and_shows_what_remains_after_erasure():
    org = _org()
    asha, ravi = _seed(org, "Asha Rao"), _seed(org, "Ravi Nair")
    with SessionLocal() as db, organisation_scope(org):
        db.info["organisation_id"] = org
        out = personal_data.export(db, org, [asha["person"]])
    assert set(out) == {t.name for t in TABLES} == set(personal_data.PERSON_DATA["tables"])
    (enrolment,) = out["enrolment_registration_programme_enrolment"]
    (reg,) = out["enrolment_registration_course_registration"]
    assert enrolment["person_id"] == reg["person_id"] == asha["person"] and enrolment["student_name"] == "Asha Rao"
    assert {a["entity_id"] for a in out["enrolment_registration_audit_entry"]} == {
        asha["enrolment"],
        asha["registration"],
    }
    assert ravi["person"] not in str(out) and "Ravi" not in str(out)

    _erase_person(org, asha)
    with SessionLocal() as db, organisation_scope(org):
        db.info["organisation_id"] = org
        out = personal_data.export(db, org, [asha["person"]])
    assert "Asha" not in str(out)
    assert out["enrolment_registration_programme_enrolment"][0]["student_name"] == "Erased person"
