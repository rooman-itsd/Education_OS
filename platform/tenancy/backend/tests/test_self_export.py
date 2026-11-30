"""The organisation administrator's own export (DPDP, gap D12): `GET /organisation/export` gives the same document
as the super admin's export, for the caller's organisation only, at most once an hour, and leaves the
tenancy.organisation.exported event with the administrator as actor. Runs with the module alone on SQLite."""

import json
from datetime import UTC, datetime, timedelta

from conftest import organisation
from eos_tenancy.application import service as tenancy
from eos_testing.tenancy import auth

OWN = "/api/v1/tenancy/organisation/export"
ADMIN = "/api/v1/tenancy/admin/organisations"


def later(monkeypatch, minutes: float) -> None:
    """Move tenancy's clock `minutes` past now."""
    moment = datetime.now(UTC) + timedelta(minutes=minutes)
    monkeypatch.setattr(tenancy, "clock", lambda: moment)


def member(client, org: dict, email: str, roles: list[str]) -> dict:
    """A second user of `org`, signed in: their auth headers."""
    r = client.post(
        "/api/v1/identity/users",
        json={"email": email, "name": "Member", "password": "Passw0rd!x", "roles": roles},
        headers=org["headers"],
    )
    assert r.status_code == 201, r.text
    r = client.post(
        "/api/v1/identity/auth/login",
        json={"email": email, "password": "Passw0rd!x", "organisation_slug": org["org"]["slug"]},
    )
    assert r.status_code == 200, r.text
    return auth(r.json()["token"])


def test_an_organisation_admin_downloads_their_own_organisation(client, fake_events):
    a = organisation(client, "self-export-a")
    b = organisation(client, "self-export-b", academy_type="law-college")
    member(client, a, "teacher@self-export-a.example.com", ["teacher"])

    r = client.get(OWN, headers=a["headers"])
    assert r.status_code == 200, r.text
    assert r.headers["content-disposition"].startswith('attachment; filename="self-export-a-export-')
    doc = r.json()
    assert doc["schema_version"] == tenancy.EXPORT_SCHEMA_VERSION and doc["organisation"]["id"] == a["org"]["id"]
    assert doc["tables"]["tenancy_organisation"][0]["id"] == a["org"]["id"]
    users = doc["tables"]["identity_user"]
    assert {u["email"] for u in users} == {"admin@self-export-a.example.com", "teacher@self-export-a.example.com"}
    assert all(u["password_hash"] == "[redacted]" for u in users)
    assert all(
        row["organisation_id"] == a["org"]["id"]
        for name, rows in doc["tables"].items()
        if name != "tenancy_organisation"
        for row in rows
    )
    # files stay references, as in the super admin's export
    assert "references only" in doc["files"]["note"] and isinstance(doc["files"]["references"], list)
    text = json.dumps(doc)
    assert b["org"]["id"] not in text and "self-export-b" not in text


def test_the_export_is_audited_with_the_administrator_as_actor(client, fake_events):
    a = organisation(client, "self-export-audit")
    me = client.get("/api/v1/identity/auth/me", headers=a["headers"]).json()
    assert client.get(OWN, headers=a["headers"]).status_code == 200
    ev = fake_events.find("tenancy.organisation.exported", organisation_id=a["org"]["id"])[-1]
    assert ev["actor"] == me["id"] and ev["payload"]["actor"] == me["id"]
    assert ev["payload"]["self_service"] is True
    assert ev["payload"]["organisation_id"] == a["org"]["id"]
    assert ev["payload"]["tables"] >= 1 and ev["payload"]["rows"] >= 2


def test_a_super_admin_export_is_marked_as_not_self_service(client, super_admin, fake_events):
    a = organisation(client, "self-export-sa")
    assert client.get(f"{ADMIN}/{a['org']['id']}/export", headers=super_admin).status_code == 200
    ev = fake_events.find("tenancy.organisation.exported", organisation_id=a["org"]["id"])[-1]
    assert ev["payload"]["self_service"] is False


def test_a_user_who_is_not_an_administrator_gets_403(client, super_admin):
    a = organisation(client, "self-export-perm")
    teacher = member(client, a, "teacher@self-export-perm.example.com", ["teacher"])
    r = client.get(OWN, headers=teacher)
    assert r.status_code == 403 and "tenancy:organisation:export" in r.json()["detail"]
    # a super admin belongs to no organisation: their export is the admin route
    assert client.get(OWN, headers=super_admin).status_code == 403
    assert client.get(OWN).status_code == 401


def test_another_organisation_cannot_be_exported(client, fake_events):
    a = organisation(client, "self-export-x1")
    b = organisation(client, "self-export-x2", academy_type="law-college")
    # the organisation comes from the token only: a query parameter naming another one is ignored
    r = client.get(OWN, params={"organisation_id": b["org"]["id"]}, headers=a["headers"])
    assert r.status_code == 200, r.text
    assert r.json()["organisation"]["id"] == a["org"]["id"] and b["org"]["id"] not in r.text
    # and the super admin's route stays closed to an organisation admin
    assert client.get(f"{ADMIN}/{b['org']['id']}/export", headers=a["headers"]).status_code == 403
    assert not fake_events.find("tenancy.organisation.exported", organisation_id=b["org"]["id"])


def test_one_export_per_organisation_per_hour(client, super_admin, monkeypatch, fake_events):
    a = organisation(client, "self-export-limit")
    b = organisation(client, "self-export-other", academy_type="law-college")
    second_admin = member(client, a, "deputy@self-export-limit.example.com", ["org-admin"])
    assert client.get(OWN, headers=a["headers"]).status_code == 200

    later(monkeypatch, 10)
    r = client.get(OWN, headers=second_admin)  # the limit is the organisation's, not the user's
    assert r.status_code == 429, r.text
    body = r.json()
    assert body["code"] == "export_rate_limited" and "60 minutes" in body["detail"]
    assert 49 * 60 <= body["retry_after"] <= 50 * 60 and r.headers["retry-after"] == str(body["retry_after"])
    assert len(fake_events.find("tenancy.organisation.exported", organisation_id=a["org"]["id"])) == 1
    # another organisation and the super admin are not held back by it
    assert client.get(OWN, headers=b["headers"]).status_code == 200
    assert client.get(f"{ADMIN}/{a['org']['id']}/export", headers=super_admin).status_code == 200

    later(monkeypatch, 61)
    assert client.get(OWN, headers=second_admin).status_code == 200
    later(monkeypatch, 62)
    assert client.get(OWN, headers=a["headers"]).status_code == 429


def test_the_interval_is_configurable(client, monkeypatch):
    monkeypatch.setenv("TENANCY_SELF_EXPORT_INTERVAL_MINUTES", "5")
    a = organisation(client, "self-export-five")
    assert client.get(OWN, headers=a["headers"]).status_code == 200
    later(monkeypatch, 4)
    assert client.get(OWN, headers=a["headers"]).status_code == 429
    later(monkeypatch, 6)
    assert client.get(OWN, headers=a["headers"]).status_code == 200


def test_a_failed_export_does_not_use_up_the_hour(client, monkeypatch):
    a = organisation(client, "self-export-fail")
    real = tenancy.export_organisation

    def broken(*args, **kwargs):
        raise tenancy.TenancyError("export failed", 500)

    monkeypatch.setattr(tenancy, "export_organisation", broken)
    assert client.get(OWN, headers=a["headers"]).status_code == 500
    monkeypatch.setattr(tenancy, "export_organisation", real)
    assert client.get(OWN, headers=a["headers"]).status_code == 200
