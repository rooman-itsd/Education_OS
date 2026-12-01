"""Per-person erasure and export (DPDP D8/D9, ADR-0009)."""

import types

import pytest
from conftest import NOW
from eos_core.db import SessionLocal, new_id, utcnow
from eos_core.tenant import organisation_scope
from eos_library import personal_data
from eos_library.application.consumers import CONSUMERS
from eos_library.infrastructure.models import TABLES, Copy, Fine, Loan, Member, Reservation
from sqlalchemy import select

TOMB = personal_data.TOMBSTONE


def snapshot(org_id, person_id):
    with SessionLocal() as db, organisation_scope(org_id):
        db.info["organisation_id"] = org_id
        return personal_data.export(db, org_id, [person_id])


def run(name, org_id, payload, event_id=None):
    event = types.SimpleNamespace(
        id=event_id or new_id(), name=name, organisation_id=org_id, payload=payload,
        occurred_at=utcnow(), version=1, actor=None,
    )  # fmt: skip
    with SessionLocal() as db, organisation_scope(org_id):
        db.info["organisation_id"] = org_id
        CONSUMERS[name](db, event)
        db.commit()


def user_event(org_id, uid, event_id=None):
    run("identity.user.erased", org_id, {"user_id": uid, "erased_at": NOW.isoformat()}, event_id)


def setup_person(lib, name="Asha"):
    """A member with a returned-damaged loan, a fine, a waived fine and a waiting reservation."""
    t, codes = lib.title(f"{name} book", copies=2)
    pid, _ = lib.student()
    assert lib.issue(codes[0], pid).status_code == 201, codes
    lib.give_back(codes[0], damaged=True, damage_note=f"{name} spilled tea")
    with SessionLocal() as db, organisation_scope(lib.org.id):
        m = db.scalars(select(Member).where(Member.organisation_id == lib.org.id, Member.person_id == pid)).one()
        m.person_name, m.block_reason, m.blocked = name, f"{name} kept books", True
        db.commit()
    with SessionLocal() as db, organisation_scope(lib.org.id):
        loan = db.scalars(select(Loan).where(Loan.organisation_id == lib.org.id, Loan.person_id == pid)).first()
        loan.damage_note = f"{name} spilled tea"
        db.add(Fine(organisation_id=lib.org.id, person_id=pid, loan_id=loan.id, reason="damaged", amount="5.00",
                    status="waived", waive_reason=f"{name} is poor", raised_at=NOW))  # fmt: skip
        db.add(Fine(organisation_id=lib.org.id, person_id=pid, loan_id=loan.id, reason="late", amount="2.00",
                    status="paid", receipt_ref="R-1", raised_at=NOW))  # fmt: skip
        db.commit()
    return pid, t, codes


def test_erase_anonymises_and_leaves_others(lib):
    pid, _, _ = setup_person(lib, "Asha")
    other, _, _ = setup_person(lib, "Bina")
    before = snapshot(lib.org.id, other)
    user_event(lib.org.id, pid)
    after = snapshot(lib.org.id, pid)
    (member,) = after["library_member"]
    assert member["person_name"] == TOMB and member["block_reason"] is None and member["blocked"] is True
    assert all(loan["damage_note"] is None for loan in after["library_loan"]) and after["library_loan"]
    fines = {f["amount"]: f for f in after["library_fine"]}
    assert fines["5.00"]["waive_reason"] is None and fines["5.00"]["status"] == "waived"
    assert fines["2.00"]["receipt_ref"] == "R-1"
    assert after["library_reservation"] == []
    assert snapshot(lib.org.id, other) == before


def test_replay_changes_nothing(lib):
    pid, _, _ = setup_person(lib)
    eid = new_id()
    user_event(lib.org.id, pid, eid)
    once = snapshot(lib.org.id, pid)
    user_event(lib.org.id, pid, eid)
    run("student-information.person.erased", lib.org.id,
        {"organisation_id": lib.org.id, "person_id": pid, "identity_user_id": None, "erased_at": NOW.isoformat()})  # fmt: skip
    assert snapshot(lib.org.id, pid) == once
    with SessionLocal() as db, organisation_scope(lib.org.id):
        assert personal_data.erase(db, lib.org.id, [pid]) == {}


def test_cross_tenant(lib, client, other_org):
    pid, _, _ = setup_person(lib)
    before = snapshot(lib.org.id, pid)
    user_event(other_org.id, pid)
    assert snapshot(lib.org.id, pid) == before
    assert all(rows == [] for rows in snapshot(other_org.id, pid).values())


def test_export_is_the_person_only(lib):
    pid, _, _ = setup_person(lib, "Asha")
    other, _, _ = setup_person(lib, "Bina")
    data = snapshot(lib.org.id, pid)
    assert set(data) == {t.name for t in TABLES} == set(personal_data.PERSON_DATA["tables"])
    for table in ("library_member", "library_loan", "library_reservation", "library_fine"):
        assert all(r["person_id"] == pid for r in data[table])
    assert data["library_member"][0]["person_name"] == "Asha"
    assert data["library_audit_entry"]
    assert not any(other in str(rows) for rows in data.values())
    user_event(lib.org.id, pid)
    assert "Asha" not in str(snapshot(lib.org.id, pid))


def test_ready_hold_goes_to_the_next_member(lib):
    t, codes = lib.title("Scarce", copies=1)
    first, _ = lib.student()
    second, h2 = lib.student()
    third, h3 = lib.student()
    assert lib.issue(codes[0], first).status_code == 201
    for headers in (h2, h3):
        assert lib.post("/me/reservations", {"title_id": t["id"]}, headers).status_code == 201
    assert lib.give_back(codes[0]).status_code == 200  # held for `second`
    with SessionLocal() as db, organisation_scope(lib.org.id):
        assert db.scalars(select(Copy).where(Copy.organisation_id == lib.org.id)).one().status == "on-hold"
    user_event(lib.org.id, second)
    with SessionLocal() as db, organisation_scope(lib.org.id):
        assert db.scalars(select(Copy).where(Copy.organisation_id == lib.org.id)).one().status == "on-hold"
        r = db.scalars(
            select(Reservation).where(Reservation.organisation_id == lib.org.id, Reservation.status == "ready")
        ).one()
        assert (
            r.person_id == third
            and r.held_copy_id == db.scalars(select(Copy).where(Copy.organisation_id == lib.org.id)).one().id
        )
    user_event(lib.org.id, third)
    with SessionLocal() as db, organisation_scope(lib.org.id):
        assert db.scalars(select(Copy).where(Copy.organisation_id == lib.org.id)).one().status == "available"
        assert db.scalars(select(Reservation).where(Reservation.organisation_id == lib.org.id)).all() == []


def test_person_event_erases_both_ids(lib):
    pid, _, _ = setup_person(lib)
    run("student-information.person.erased", lib.org.id,
        {"organisation_id": lib.org.id, "person_id": pid, "identity_user_id": new_id(), "erased_at": NOW.isoformat()})  # fmt: skip
    assert snapshot(lib.org.id, pid)["library_member"][0]["person_name"] == TOMB


def test_malformed_ids_raise(lib):
    with pytest.raises(ValueError):
        user_event(lib.org.id, "not-a-uuid")
