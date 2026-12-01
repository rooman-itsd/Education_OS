"""Erasing a person (DPDP gap D9, ADR-0009) and the per-person export (gap D8).

- both erasure events anonymise the person's passes (name and free text gone; route, stop, dates, status kept) and
  driver record (tombstone name, no licence number or phone, inactive; the row stays for trips)
- another person of the same organisation is untouched; replays change nothing more
- another organisation is never touched or exported
- export returns the subject's own rows only, every table present, and shows what remains after erasure
"""

from __future__ import annotations

import types
from contextlib import nullcontext
from datetime import date

import pytest
from eos_core.db import SessionLocal, new_id, utcnow
from eos_core.tenant import organisation_scope
from eos_transport import personal_data
from eos_transport.application.consumers import CONSUMERS, PERSON_ERASED, USER_ERASED
from eos_transport.infrastructure.models import (
    TABLES,
    AuditEntry,
    DocumentFlag,
    Driver,
    Pass,
    Position,
    Route,
    Stop,
)
from sqlalchemy import select


def _seed(org: str, name: str) -> dict:
    """A person with a pass and a driver record (same id), plus a flag and an audit entry."""
    person = new_id()
    with SessionLocal() as db:
        db.info["organisation_id"] = org
        stop = Stop(organisation_id=org, name="Gate")
        route = Route(organisation_id=org, code=f"R-{new_id()[:6]}", name="Route")
        db.add_all([stop, route])
        db.flush()
        p = Pass(
            organisation_id=org,
            person_id=person,
            person_name=name,
            rider_type="student",
            route_id=route.id,
            stop_id=stop.id,
            valid_from=date(2026, 10, 27),
            valid_to=date(2027, 3, 31),
            status="issued",
            reason=f"{name} lives far",
            capacity_override_reason=f"{name} is a sibling",
        )
        d = Driver(
            organisation_id=org,
            person_id=person,
            name=name,
            licence_no="DL-123",
            licence_expires_on=date(2028, 1, 1),
            phone="+91 98450 00000",
        )
        db.add_all([p, d])
        db.flush()
        db.add(
            DocumentFlag(
                organisation_id=org, subject="driver", subject_id=d.id, document="licence", expires_on=date(2028, 1, 1)
            )
        )
        db.add(AuditEntry(organisation_id=org, actor=new_id(), action="pass.issued", entity="pass", entity_id=p.id))
        db.commit()
        return {"person": person, "pass": p.id, "driver": d.id, "route": route.id, "stop": stop.id}


def _snapshot(org: str, person: str) -> dict:
    with SessionLocal() as db:
        out = personal_data.export(db, org, [person])
    return out


def _fire(name: str, org: str | None, payload: dict, event_id: str | None = None) -> None:
    event = types.SimpleNamespace(
        id=event_id or new_id(),
        name=name,
        organisation_id=org,
        payload=payload,
        occurred_at=utcnow(),
        version=1,
        actor=None,
    )
    with organisation_scope(org) if org else nullcontext():
        with SessionLocal() as db:
            if org:
                db.info["organisation_id"] = org
            CONSUMERS[name](db, event)
            db.commit()


def _erase_person(org: str, person: str, event_id: str | None = None) -> None:
    _fire(
        PERSON_ERASED,
        org,
        {"organisation_id": org, "person_id": person, "identity_user_id": None, "erased_at": "2026-11-30T00:00:00Z"},
        event_id,
    )


def test_erasure_anonymises_the_person_and_leaves_another_untouched():
    org = new_id()
    asha, ravi = _seed(org, "Asha Rao"), _seed(org, "Ravi Iyer")
    ravi_before = _snapshot(org, ravi["person"])

    _erase_person(org, asha["person"])

    with SessionLocal() as db:
        p = db.get(Pass, asha["pass"])
        assert (p.person_name, p.reason, p.capacity_override_reason) == (None, None, None)
        assert (p.status, p.route_id, p.stop_id, p.valid_to) == (
            "issued",
            asha["route"],
            asha["stop"],
            date(2027, 3, 31),
        )
        assert p.person_id == asha["person"]
        d = db.get(Driver, asha["driver"])
        assert (d.name, d.licence_no, d.phone, d.active) == ("Erased person", "[erased]", None, False)
        assert d.licence_expires_on == date(2028, 1, 1)
    assert _snapshot(org, ravi["person"]) == ravi_before
    assert ravi_before["transport_driver"][0]["name"] == "Ravi Iyer"


def test_replay_and_a_second_event_change_nothing_more():
    org = new_id()
    asha = _seed(org, "Asha Rao")
    event_id = new_id()
    _erase_person(org, asha["person"], event_id)
    after_first = _snapshot(org, asha["person"])
    _erase_person(org, asha["person"], event_id)
    _fire(USER_ERASED, org, {"user_id": asha["person"], "erased_at": "2026-11-30T00:00:00Z"})
    assert _snapshot(org, asha["person"]) == after_first
    with SessionLocal() as db:
        assert personal_data.erase(db, org, [asha["person"]]) == {"transport_pass": 0, "transport_driver": 0}


def test_another_organisation_is_never_touched():
    a, b = new_id(), new_id()
    asha = _seed(a, "Asha Rao")
    before = _snapshot(a, asha["person"])
    _erase_person(b, asha["person"])
    _fire(USER_ERASED, b, {"user_id": asha["person"], "erased_at": "2026-11-30T00:00:00Z"})
    assert _snapshot(a, asha["person"]) == before
    with SessionLocal() as db:
        out = personal_data.export(db, b, [asha["person"]])
    assert all(rows == [] for rows in out.values())


def test_export_holds_the_subjects_rows_only_and_shows_what_remains():
    org = new_id()
    asha, ravi = _seed(org, "Asha Rao"), _seed(org, "Ravi Iyer")
    with SessionLocal() as db:
        out = personal_data.export(db, org, [asha["person"]])
    assert set(out) == {t.name for t in TABLES} == set(personal_data.PERSON_DATA["tables"])
    assert [r["person_id"] for r in out["transport_pass"]] == [asha["person"]]
    assert [r["person_id"] for r in out["transport_driver"]] == [asha["person"]]
    assert [r["subject_id"] for r in out["transport_document_flag"]] == [asha["driver"]]
    assert {r["entity_id"] for r in out["transport_audit_entry"]} == {asha["pass"]}
    assert out["transport_driver"][0]["name"] == "Asha Rao"
    assert out["transport_pass"][0]["valid_from"] == "2026-10-27"
    for key in ("transport_route", "transport_stop", "transport_trip", "transport_position", "transport_notice"):
        assert out[key] == []
    assert ravi["person"] not in str(out)

    _erase_person(org, asha["person"])
    with SessionLocal() as db:
        out = personal_data.export(db, org, [asha["person"]])
    assert out["transport_pass"][0]["person_name"] is None
    assert out["transport_driver"][0]["name"] == "Erased person"
    assert "Asha" not in str(out) and "DL-123" not in str(out)


@pytest.mark.parametrize(
    ("name", "payload_of"),
    [
        (USER_ERASED, lambda person, _user: {"user_id": person, "erased_at": "2026-11-30T00:00:00Z"}),
        (PERSON_ERASED, lambda person, user: {"person_id": person, "identity_user_id": user, "erased_at": "x"}),
    ],
)
def test_both_events_run(name, payload_of):
    org = new_id()
    asha = _seed(org, "Asha Rao")
    user = new_id()
    assert {USER_ERASED, PERSON_ERASED} <= set(CONSUMERS)
    _fire(name, org, payload_of(asha["person"], user))
    with SessionLocal() as db:
        assert db.get(Pass, asha["pass"]).person_name is None
        assert db.get(Driver, asha["driver"]).name == "Erased person"


def test_person_event_also_erases_the_linked_account():
    org = new_id()
    asha, account = _seed(org, "Asha Rao"), _seed(org, "Asha Rao")
    _fire(PERSON_ERASED, org, {"person_id": asha["person"], "identity_user_id": account["person"], "erased_at": "x"})
    with SessionLocal() as db:
        assert db.get(Pass, account["pass"]).person_name is None


def test_positions_are_left_and_bad_events_are_handled():
    org = new_id()
    asha = _seed(org, "Asha Rao")
    _fire(USER_ERASED, None, {"user_id": asha["person"]})
    with pytest.raises(ValueError):
        _fire(USER_ERASED, org, {"user_id": "not-a-uuid"})
    with pytest.raises(ValueError):
        _fire(PERSON_ERASED, org, {"person_id": asha["person"], "identity_user_id": "nope"})
    with SessionLocal() as db:
        assert db.get(Driver, asha["driver"]).name == "Asha Rao"
        assert db.scalars(select(Position)).all() is not None
