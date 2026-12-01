"""Per-person export (DPDP s.11, gap D8; ADR-0009). Runs with the module alone on SQLite.

- the organisation admin's export holds the person's account (secrets redacted), each contributor's section, and the
  rows of other tables whose subject column holds one of the person's ids, and nothing of another person
- a contributor's `resolve` lets either id find the person; its tables are skipped by the generic scan
- another organisation's admin, naming the same ids, gets nothing of the first organisation
- a failing contributor is named in `incomplete`; no id is a 422; only the export keys may export
- the super admin's route does the same for any organisation and leaves tenancy.person.exported (ids and counts)
"""

from __future__ import annotations

import pytest
from conftest import organisation, token_for
from eos_core.db import SessionLocal, new_id
from eos_core.tenant import platform_scope
from eos_identity.domain.models import User
from eos_tenancy.application import people
from sqlalchemy import select, text

ORG = "/api/v1/tenancy/organisation/people/export"
ADMIN = "/api/v1/tenancy/admin/organisations"
PERSON_ROWS = "person_rows_extra"  # a table no model knows: the generic scan finds it by reflection
CLAIMED = "claimed_rows_extra"  # a table a contributor claims: the generic scan must skip it


class Contributor:
    """A module's PERSON_DATA: links one person id to one account, exports the rows it holds for them."""

    def __init__(self):
        self.links: dict[str, str] = {}  # person id -> user id
        self.calls: list[tuple[str, frozenset]] = []
        self.fail = False

    def resolve(self, db, organisation_id, ids):
        out = set(ids)
        for person, user in self.links.items():
            if person in ids or user in ids:
                out |= {person, user}
        return out

    def export(self, db, organisation_id, ids):
        self.calls.append((organisation_id, ids))
        if self.fail:
            raise RuntimeError("module down")
        rows = db.execute(
            text(f"SELECT id, organisation_id, person_id, note FROM {CLAIMED} WHERE organisation_id = :o"),  # noqa: S608
            {"o": organisation_id},
        ).mappings()
        return {CLAIMED: [dict(r) for r in rows if r["person_id"] in ids]}

    def data(self) -> dict:
        return {"tables": [CLAIMED], "export": self.export, "resolve": self.resolve}


@pytest.fixture
def contributor():
    c = Contributor()
    people.registry = {"fake-module": c.data()}
    with SessionLocal() as db:
        for table in (PERSON_ROWS, CLAIMED):
            db.execute(
                text(
                    f"CREATE TABLE {table} (id TEXT PRIMARY KEY, organisation_id TEXT NOT NULL, person_id TEXT, note TEXT)"
                )
            )
        db.commit()
    try:
        yield c
    finally:
        people.registry = None
        with SessionLocal() as db:
            for table in (PERSON_ROWS, CLAIMED):
                db.execute(text(f"DROP TABLE {table}"))
            db.commit()


def _rows(table: str, *rows: tuple[str, str, str]) -> None:
    with SessionLocal() as db:
        for organisation_id, person_id, note in rows:
            db.execute(
                text(f"INSERT INTO {table} VALUES (:i, :o, :p, :n)"),  # noqa: S608
                {"i": new_id(), "o": organisation_id, "p": person_id, "n": note},
            )
        db.commit()


def _teacher(client, org: dict, email: str) -> str:
    r = client.post(
        "/api/v1/identity/users",
        json={"email": email, "name": "Asha Rao", "password": "Passw0rd!x", "roles": ["teacher"]},
        headers=org["headers"],
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _admin_id(organisation_id: str) -> str:
    with SessionLocal() as db, platform_scope():
        return db.scalar(select(User.id).where(User.organisation_id == organisation_id))


def test_export_holds_the_persons_account_contributions_and_rows_only(client, contributor, fake_events):
    a = organisation(client, "person-a")
    org = a["org"]["id"]
    user = _teacher(client, a, "asha@person-a.example.com")
    person, other = new_id(), new_id()
    contributor.links[person] = user
    _rows(PERSON_ROWS, (org, person, "asha's row"), (org, user, "asha's account row"), (org, other, "ravi's row"))
    _rows(CLAIMED, (org, person, "asha claimed"), (org, other, "ravi claimed"))

    r = client.get(ORG, params={"user_id": user}, headers=a["headers"])
    assert r.status_code == 200, r.text
    assert r.headers["content-disposition"].startswith(f'attachment; filename="person-{user}-export-')
    doc = r.json()
    assert doc["schema_version"] == 1 and doc["organisation_id"] == org and doc["exported_by"] == _admin_id(org)
    assert doc["person"] == {"person_id": None, "user_id": user, "ids": sorted({person, user})}

    (account,) = doc["account"]
    assert account["id"] == user and account["email"] == "asha@person-a.example.com"
    assert account["password_hash"] == "[redacted]"

    assert doc["modules"] == {
        "fake-module": {
            CLAIMED: [
                {
                    "id": doc["modules"]["fake-module"][CLAIMED][0]["id"],
                    "organisation_id": org,
                    "person_id": person,
                    "note": "asha claimed",
                }
            ]
        }
    }
    assert contributor.calls == [(org, frozenset({person, user}))]

    generic = doc["tables"][PERSON_ROWS]
    assert sorted(x["note"] for x in generic) == ["asha's account row", "asha's row"]
    assert CLAIMED not in doc["tables"] and "identity_user" not in doc["tables"]
    assert "ravi" not in r.text and other not in r.text
    assert doc["incomplete"] == []
    assert doc["row_counts"] == {CLAIMED: 1, PERSON_ROWS: 2, "identity_user": 1}

    (event,) = fake_events.find("tenancy.person.exported")
    assert event["organisation_id"] == org and event["actor"] == _admin_id(org)
    assert event["payload"] == {
        "organisation_id": org,
        "actor": _admin_id(org),
        "person_id": None,
        "user_id": user,
        "tables": 3,
        "rows": 4,
    }


def test_either_id_finds_the_person_through_resolve(client, contributor):
    a = organisation(client, "person-resolve")
    org = a["org"]["id"]
    user = _teacher(client, a, "kiran@person-resolve.example.com")
    person = new_id()
    contributor.links[person] = user
    _rows(PERSON_ROWS, (org, person, "kiran's row"))

    by_person = client.get(ORG, params={"person_id": person}, headers=a["headers"]).json()
    by_user = client.get(ORG, params={"user_id": user}, headers=a["headers"]).json()
    both = client.get(ORG, params={"person_id": person, "user_id": user}, headers=a["headers"]).json()
    for doc in (by_person, by_user, both):
        assert doc["person"]["ids"] == sorted({person, user})
        assert [x["id"] for x in doc["account"]] == [user]
        assert [x["note"] for x in doc["tables"][PERSON_ROWS]] == ["kiran's row"]


def test_another_organisation_gets_nothing_of_the_first(client, contributor):
    a = organisation(client, "person-iso-a")
    b = organisation(client, "person-iso-b", academy_type="law-college")
    user = _teacher(client, a, "meera@person-iso-a.example.com")
    person = new_id()
    contributor.links[person] = user
    _rows(PERSON_ROWS, (a["org"]["id"], person, "meera in a"), (b["org"]["id"], person, "same id in b"))
    _rows(CLAIMED, (a["org"]["id"], person, "meera claimed in a"))

    r = client.get(ORG, params={"person_id": person, "user_id": user}, headers=b["headers"])
    assert r.status_code == 200, r.text
    doc = r.json()
    assert doc["organisation_id"] == b["org"]["id"]
    assert doc["account"] == []  # a's user is not b's
    assert doc["modules"]["fake-module"][CLAIMED] == []
    assert [x["note"] for x in doc["tables"][PERSON_ROWS]] == ["same id in b"]
    assert "meera" not in r.text and a["org"]["id"] not in r.text
    assert {call[0] for call in contributor.calls} == {b["org"]["id"]}


def test_a_failing_contributor_is_named_and_the_rest_is_exported(client, contributor):
    a = organisation(client, "person-fail")
    user = _teacher(client, a, "neha@person-fail.example.com")
    contributor.fail = True
    doc = client.get(ORG, params={"user_id": user}, headers=a["headers"]).json()
    assert doc["incomplete"] == ["fake-module"] and doc["modules"] == {}
    assert [x["id"] for x in doc["account"]] == [user]


def test_no_id_is_refused_and_only_the_export_keys_may_export(client, super_admin, contributor):
    a = organisation(client, "person-perm")
    org = a["org"]["id"]
    user = _teacher(client, a, "tara@person-perm.example.com")
    assert client.get(ORG, headers=a["headers"]).status_code == 422
    assert client.get(ORG, params={"user_id": "  "}, headers=a["headers"]).status_code == 422
    teacher = token_for(user, org, ["teacher"])
    assert client.get(ORG, params={"user_id": user}, headers=teacher).status_code == 403
    assert client.get(f"{ADMIN}/{org}/people/export", params={"user_id": user}, headers=a["headers"]).status_code == 403
    assert client.get(ORG, params={"user_id": user}, headers=super_admin).status_code == 403  # not an organisation user


def test_the_super_admin_exports_a_person_of_any_organisation(client, super_admin, contributor, fake_events):
    a = organisation(client, "person-sa")
    org = a["org"]["id"]
    user = _teacher(client, a, "uma@person-sa.example.com")
    _rows(PERSON_ROWS, (org, user, "uma's row"))
    r = client.get(f"{ADMIN}/{org}/people/export", params={"user_id": user}, headers=super_admin)
    assert r.status_code == 200, r.text
    doc = r.json()
    assert [x["id"] for x in doc["account"]] == [user]
    assert [x["note"] for x in doc["tables"][PERSON_ROWS]] == ["uma's row"]
    (event,) = fake_events.find("tenancy.person.exported", organisation_id=org)
    assert event["payload"]["user_id"] == user and event["payload"]["rows"] == 2
    missing = client.get(f"{ADMIN}/{new_id()}/people/export", params={"user_id": user}, headers=super_admin)
    assert missing.status_code == 404


def test_contributors_are_discovered_from_the_entry_point_group(monkeypatch):
    """With no registry set, the installed packages' eos.person_data entry points are loaded; a malformed one fails."""

    class Point:
        def __init__(self, name, value):
            self.name, self.value, self._value = name, "pkg:PERSON_DATA", value

        def load(self):
            return self._value

    good = {"tables": [], "export": lambda db, o, ids: {}}
    monkeypatch.setattr(
        people.metadata, "entry_points", lambda group: [Point("good", good)] if group == people.GROUP else []
    )
    assert people.contributors() == {"good": good}
    monkeypatch.setattr(people.metadata, "entry_points", lambda group: [Point("bad", {"tables": []})])
    with pytest.raises(TypeError):
        people.contributors()
