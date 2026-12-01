"""Erasing a person (DPDP gap D9, ADR-0009) and hostel's per-person export contribution (gap D8)."""

from __future__ import annotations

import types
from datetime import UTC, date, datetime

import pytest
from eos_core.db import SessionLocal, new_id, utcnow
from eos_core.tenant import organisation_scope
from eos_hostel import personal_data
from eos_hostel.application.consumers import CONSUMERS, PERSON_ERASED, USER_ERASED
from eos_hostel.infrastructure.models import (
    Allocation,
    AuditEntry,
    Hostel,
    Incident,
    LeaveRequest,
    Room,
    Visit,
)
from sqlalchemy import select

T0 = datetime(2026, 10, 1, 9, 0, tzinfo=UTC)
PERSON_TABLES = ("allocation", "leave_request", "visit", "incident")


def _seed(org: str, name: str = "Asha Rao") -> dict:
    """One hostel and room, and a resident with a row in every person table plus an audit entry."""
    person = new_id()
    with organisation_scope(org), SessionLocal() as db:
        db.info["organisation_id"] = org
        hostel = Hostel(organisation_id=org, name="North", occupancy_type="women")
        db.add(hostel)
        db.flush()
        room = Room(organisation_id=org, hostel_id=hostel.id, number="101", room_type="double", capacity=2)
        db.add(room)
        db.flush()
        alloc = Allocation(
            organisation_id=org, person_id=person, person_name=name, academic_year="2026-27", status="occupied",
            hostel_id=hostel.id, room_id=room.id, bed="1", from_date=date(2026, 10, 1), to_date=date(2027, 5, 31),
            notes=f"{name} is vegetarian", condition_notes="stain on wall", cancel_reason="n/a",
        )  # fmt: skip
        leave = LeaveRequest(
            organisation_id=org, person_id=person, person_name=name, hostel_id=hostel.id, from_at=T0, to_at=T0,
            destination="Grandmother, 4 Lake Rd", reason="family function", contact_phone="+91 98450 00000",
            status="approved", decision_reason="parent called",
        )  # fmt: skip
        visit = Visit(
            organisation_id=org, hostel_id=hostel.id, person_id=person, visitor_name="Mr Rao", relation="father",
            id_document_note="Aadhaar 1234", in_at=T0, recorded_by=new_id(),
        )  # fmt: skip
        incident = Incident(
            organisation_id=org, person_id=person, hostel_id=hostel.id, occurred_at=T0, category="curfew",
            description=f"{name} returned late", action_taken="warning to parent", recorded_by=new_id(),
        )  # fmt: skip
        db.add_all([alloc, leave, visit, incident])
        db.flush()
        audit = AuditEntry(organisation_id=org, actor=new_id(), action="allocation.created", entity="allocation",
                           entity_id=alloc.id)  # fmt: skip
        db.add(audit)
        db.commit()
        return {"person": person, "alloc": alloc.id, "leave": leave.id, "visit": visit.id, "incident": incident.id}


def _snapshot(org: str, person: str) -> dict:
    with SessionLocal() as db:
        out = {}
        for model in (Allocation, LeaveRequest, Visit, Incident):
            q = select(model).where(model.organisation_id == org, model.person_id == person).order_by(model.id)
            out[model.__tablename__] = [personal_data._row(r) for r in db.scalars(q)]
        return out


def _event(name: str, org: str | None, payload: dict, event_id: str | None = None):
    return types.SimpleNamespace(
        id=event_id or new_id(), name=name, organisation_id=org, payload=payload, occurred_at=utcnow(),
        version=1, actor=None,
    )  # fmt: skip


def _run(event) -> None:
    with organisation_scope(event.organisation_id), SessionLocal() as db:
        db.info["organisation_id"] = event.organisation_id
        CONSUMERS[event.name](db, event)
        db.commit()


def _erase_user(org: str, person: str, event_id: str | None = None) -> None:
    _run(_event(USER_ERASED, org, {"user_id": person, "erased_at": T0.isoformat()}, event_id))


def test_erasure_clears_personal_fields_and_spares_another_resident():
    org = new_id()
    mine, other = _seed(org, "Asha Rao"), _seed(org, "Bina Das")
    before_other = _snapshot(org, other["person"])
    _erase_user(org, mine["person"])
    s = _snapshot(org, mine["person"])
    (alloc,), (leave,), (incident,) = s["hostel_allocation"], s["hostel_leave_request"], s["hostel_incident"]
    assert alloc["person_name"] is None and alloc["notes"] is None and alloc["condition_notes"] is None
    assert alloc["cancel_reason"] is None
    assert alloc["room_id"] and alloc["bed"] == "1" and alloc["from_date"] == "2026-10-01"
    assert leave["person_name"] is None and leave["contact_phone"] is None and leave["decision_reason"] is None
    assert leave["destination"] == leave["reason"] == "[erased]" and leave["status"] == "approved"
    assert incident["description"] == "[erased]" and incident["action_taken"] is None
    assert incident["category"] == "curfew" and incident["status"] == "open"
    assert s["hostel_visit"] == []
    assert _snapshot(org, other["person"]) == before_other


def test_replay_and_second_event_change_nothing_more():
    org = new_id()
    mine = _seed(org)
    eid = new_id()
    _erase_user(org, mine["person"], eid)
    after_first = _snapshot(org, mine["person"])
    _erase_user(org, mine["person"], eid)
    assert _snapshot(org, mine["person"]) == after_first
    _run(_event(PERSON_ERASED, org, {"organisation_id": org, "person_id": mine["person"], "identity_user_id": None,
                                     "erased_at": T0.isoformat()}))  # fmt: skip
    assert _snapshot(org, mine["person"]) == after_first
    with SessionLocal() as db:
        assert personal_data.erase(db, org, [mine["person"]]) == {
            "hostel_allocation": 0, "hostel_leave_request": 0, "hostel_incident": 0, "hostel_visit": 0,
        }  # fmt: skip


def test_other_organisation_is_untouched_and_export_does_not_leak():
    org_a, org_b = new_id(), new_id()
    a = _seed(org_a)
    before = _snapshot(org_a, a["person"])
    _erase_user(org_b, a["person"])  # same id, other organisation
    assert _snapshot(org_a, a["person"]) == before
    with SessionLocal() as db:
        exported = personal_data.export(db, org_b, [a["person"]])
    assert all(rows == [] for rows in exported.values())


def test_export_has_the_persons_rows_only_and_shows_what_remains_after_erasure():
    org = new_id()
    mine, other = _seed(org, "Asha Rao"), _seed(org, "Bina Das")
    with SessionLocal() as db:
        out = personal_data.export(db, org, [mine["person"]])
    assert set(out) == set(personal_data.PERSON_DATA["tables"])
    for table in ("hostel_allocation", "hostel_leave_request", "hostel_visit", "hostel_incident"):
        assert len(out[table]) == 1 and out[table][0]["person_id"] == mine["person"]
    assert out["hostel_allocation"][0]["person_name"] == "Asha Rao"
    assert [e["entity_id"] for e in out["hostel_audit_entry"]] == [mine["alloc"]]
    for table in ("hostel_hostel", "hostel_room", "hostel_mess_menu", "hostel_notice"):
        assert out[table] == []
    assert other["alloc"] not in str(out)
    _erase_user(org, mine["person"])
    with SessionLocal() as db:
        after = personal_data.export(db, org, [mine["person"]])
    assert "Asha" not in str(after) and "Rao" not in str(after) and "Aadhaar" not in str(after)
    assert after["hostel_visit"] == [] and len(after["hostel_allocation"]) == 1


@pytest.mark.parametrize("name", [USER_ERASED, PERSON_ERASED])
def test_both_events_are_consumed(name):
    org = new_id()
    mine = _seed(org)
    linked = new_id()
    payload = (
        {"user_id": mine["person"], "erased_at": T0.isoformat()}
        if name == USER_ERASED
        else {
            "organisation_id": org,
            "person_id": mine["person"],
            "identity_user_id": linked,
            "erased_at": T0.isoformat(),
        }  # fmt: skip
    )
    _run(_event(name, org, payload))
    assert _snapshot(org, mine["person"])["hostel_visit"] == []


def test_linked_account_id_is_erased_too():
    org = new_id()
    user = _seed(org)  # rows keyed by the sign-in account id
    _run(_event(PERSON_ERASED, org, {"organisation_id": org, "person_id": new_id(), "identity_user_id": user["person"],
                                     "erased_at": T0.isoformat()}))  # fmt: skip
    assert _snapshot(org, user["person"])["hostel_visit"] == []


def test_no_organisation_is_ignored_and_malformed_ids_raise():
    _run(_event(USER_ERASED, None, {"user_id": new_id()}))
    org = new_id()
    with pytest.raises(ValueError):
        _run(_event(USER_ERASED, org, {"user_id": "not-a-uuid"}))
    with pytest.raises(ValueError):
        _run(_event(PERSON_ERASED, org, {"person_id": new_id(), "identity_user_id": "x"}))
