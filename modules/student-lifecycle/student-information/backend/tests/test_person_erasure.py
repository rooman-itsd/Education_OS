"""Erasing a person (DPDP s.12(3), gap D9; ADR-0009) and the per-person export contribution (gap D8).

- DELETE /people/{id} anonymises the person (names a tombstone, personal fields gone), deletes their documents and ID
  cards, blanks the free text of their history, leaves every other person untouched, hides them from every route and
  from search, and publishes student-information.person.erased with the linked account and no name
- erasing again answers 204 and publishes nothing; another organisation's person is a 404 and stays intact
- only student-information:person:erase may erase (org-admin), not the registrar
- personal_data.export returns the named person's rows only, by person id or by linked account; resolve maps one id to
  the other; another organisation's rows never appear
"""

from __future__ import annotations

from datetime import date

from conftest import REGISTRAR, make_auth_headers
from eos_core.db import SessionLocal, new_id
from eos_core.events import OutboxEvent
from eos_student_information import personal_data
from eos_student_information.infrastructure.models import (
    GuardianConsentEntry,
    IdentityCard,
    Person,
    PersonDocument,
    StatusHistoryEntry,
)
from eos_student_information.search import PROVIDER
from sqlalchemy import select

BASE = "/api/v1/student-information"
ERASED = "student-information.person.erased"
ADMIN = "org-admin"


def _org() -> str:
    return f"org-er-{new_id()[:8]}"


def _headers(org: str, role: str = ADMIN) -> dict[str, str]:
    return make_auth_headers(user_id=f"user-{role}", organisation_id=org, roles=[role])


def _person(client, headers, first: str, *, user_id: str | None = None) -> dict:
    body = {
        "first_name": first,
        "last_name": "Rao",
        "preferred_name": first[:3],
        "date_of_birth": date(2010, 5, 1).isoformat(),
        "gender": "female",
        "identity_number": f"ID-{new_id()[:10]}",
        "contact": {"email": f"{first.lower()}@example.com", "phone": "+91 98450 00000", "address": "1 MG Road"},
        "guardians": [{"name": f"{first} Parent", "relation": "mother", "phone": "+91 98450 11111"}],
    }
    if user_id:
        body["identity_user_id"] = user_id
    res = client.post(f"{BASE}/people", json=body, headers=headers)
    assert res.status_code == 201, res.text
    person = res.json()
    pid = person["id"]
    assert (
        client.put(
            f"{BASE}/people/{pid}/status", json={"status": "active", "reason": f"{first} enrolled"}, headers=headers
        ).status_code
        == 200
    )
    assert (
        client.put(
            f"{BASE}/people/{pid}/guardian-consent",
            json={"obtained": True, "note": f"{first}'s mother signed"},
            headers=headers,
        ).status_code
        == 200
    )
    doc = {"type": "photograph", "document_id": new_id(), "label": f"{first} photo"}
    assert client.post(f"{BASE}/people/{pid}/documents", json=doc, headers=headers).status_code == 201
    assert client.post(f"{BASE}/people/{pid}/id-cards", json={}, headers=headers).status_code == 201
    return person


def _erased_events(org: str) -> list[dict]:
    with SessionLocal() as db:
        rows = db.scalars(select(OutboxEvent).where(OutboxEvent.organisation_id == org, OutboxEvent.name == ERASED))
        return [r.payload for r in rows]


def _snapshot(person_id: str) -> dict:
    with SessionLocal() as db:
        p = db.get(Person, person_id)
        return {
            "person": {**p.to_dict(), "erased_at": p.erased_at},
            "documents": db.query(PersonDocument).filter(PersonDocument.person_id == person_id).count(),
            "cards": db.query(IdentityCard).filter(IdentityCard.person_id == person_id).count(),
            "reasons": sorted(r.reason for r in db.query(StatusHistoryEntry).filter_by(person_id=person_id)),
            "notes": [r.note for r in db.query(GuardianConsentEntry).filter_by(person_id=person_id)],
        }


def test_erasure_removes_the_persons_personal_fields_and_leaves_others_untouched(client):
    org = _org()
    h = _headers(org)
    user = new_id()
    asha = _person(client, h, "Asha", user_id=user)
    ravi = _person(client, h, "Ravi")
    ravi_before = _snapshot(ravi["id"])

    res = client.delete(f"{BASE}/people/{asha['id']}", headers=h)
    assert res.status_code == 204, res.text

    after = _snapshot(asha["id"])
    p = after["person"]
    assert (p["first_name"], p["last_name"]) == ("Erased", "person")
    for field in ("preferred_name", "date_of_birth", "gender", "identity_number", "contact", "identity_user_id"):
        assert p[field] is None, field
    assert p["guardians"] == [] and p["source"] is None and p["guardian_consent"]["note"] is None
    assert p["erased_at"] is not None
    assert p["status"] == "active"  # what happened stays: status and dates
    assert after["documents"] == 0 and after["cards"] == 0
    assert after["reasons"] == ["[erased]", "[erased]"]
    assert after["notes"] == [None]

    assert _snapshot(ravi["id"]) == ravi_before  # another person of the same organisation: untouched

    # No route returns the person again; search drops them
    assert client.get(f"{BASE}/people/{asha['id']}", headers=h).status_code == 404
    assert client.patch(f"{BASE}/people/{asha['id']}", json={"first_name": "Back"}, headers=h).status_code == 404
    assert client.get(f"{BASE}/people/{asha['id']}/status", headers=h).status_code == 404
    listed = client.get(f"{BASE}/people", headers=h).json()
    assert [i["id"] for i in listed["items"]] == [ravi["id"]]
    assert client.get(f"{BASE}/people", params={"identity_user_id": user}, headers=h).json()["total"] == 0
    assert PROVIDER.get_document(org, "person", asha["id"]) is None
    assert [d["record_id"] for d in PROVIDER.iter_documents(org, "person", None, 50)] == [ravi["id"]]

    (event,) = _erased_events(org)
    assert event["person_id"] == asha["id"] and event["identity_user_id"] == user and event["erased_at"]
    assert "Asha" not in str(event) and "asha@example.com" not in str(event)


def test_erasing_again_answers_204_and_publishes_nothing(client):
    org = _org()
    h = _headers(org)
    person = _person(client, h, "Meera")
    assert client.delete(f"{BASE}/people/{person['id']}", headers=h).status_code == 204
    first = _snapshot(person["id"])
    assert client.delete(f"{BASE}/people/{person['id']}", headers=h).status_code == 204
    assert _snapshot(person["id"]) == first
    assert len(_erased_events(org)) == 1


def test_another_organisation_cannot_erase_and_its_people_are_untouched(client):
    org_a, org_b = _org(), _org()
    person = _person(client, _headers(org_a), "Kiran")
    before = _snapshot(person["id"])
    res = client.delete(f"{BASE}/people/{person['id']}", headers=_headers(org_b))
    assert res.status_code == 404
    assert _snapshot(person["id"]) == before
    assert _erased_events(org_a) == [] and _erased_events(org_b) == []
    assert client.delete(f"{BASE}/people/{new_id()}", headers=_headers(org_a)).status_code == 404


def test_only_the_erase_permission_may_erase(client):
    org = _org()
    person = _person(client, _headers(org), "Neha")
    assert client.delete(f"{BASE}/people/{person['id']}", headers=_headers(org, REGISTRAR)).status_code == 403
    assert client.delete(f"{BASE}/people/{person['id']}", headers=_headers(org, "management")).status_code == 403
    assert client.get(f"{BASE}/people/{person['id']}", headers=_headers(org)).status_code == 200


def test_export_holds_the_persons_rows_only_by_either_id(client):
    org, other = _org(), _org()
    user = new_id()
    asha = _person(client, _headers(org), "Asha", user_id=user)
    ravi = _person(client, _headers(org), "Ravi")
    _person(client, _headers(other), "Asha", user_id=user)  # the same account id in another organisation

    with SessionLocal() as db:
        by_person = personal_data.export(db, org, {asha["id"]})
        by_account = personal_data.export(db, org, {user})
        assert personal_data.resolve(db, org, {asha["id"]}) == {asha["id"], user}
        assert personal_data.resolve(db, org, {user}) == {asha["id"], user}
        assert personal_data.resolve(db, org, {new_id()}) == set()
        nobody = personal_data.export(db, org, set())

    assert by_person == by_account
    assert set(by_person) == set(personal_data.PERSON_DATA["tables"])
    people = by_person["student_information_person"]
    assert [p["id"] for p in people] == [asha["id"]] and people[0]["organisation_id"] == org
    for table, rows in by_person.items():
        assert rows, table  # every table holds something of Asha's
        for row in rows:
            assert row["organisation_id"] == org
            assert row.get("person_id", row["id"]) == asha["id"]
            assert ravi["id"] not in str(row)
    assert all(rows == [] for rows in nobody.values())


def test_export_after_erasure_shows_what_remains(client):
    org = _org()
    h = _headers(org)
    person = _person(client, h, "Tara")
    assert client.delete(f"{BASE}/people/{person['id']}", headers=h).status_code == 204
    with SessionLocal() as db:
        doc = personal_data.export(db, org, {person["id"]})
    (row,) = doc["student_information_person"]
    assert row["first_name"] == "Erased" and row["erased_at"] and row["contact"] is None
    assert doc["student_information_document"] == [] and doc["student_information_id_card"] == []
    assert "Tara" not in str(doc)
