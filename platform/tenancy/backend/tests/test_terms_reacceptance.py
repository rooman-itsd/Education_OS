"""A new terms version (DPDP, gap D17): the organisation read says whether the accepted version is the one in
force, an organisation administrator accepts the new one with POST /organisation/terms/accept (version, time and
user recorded, an event published), and sign-in is never blocked on it. Runs with the module alone on SQLite."""

from datetime import UTC, datetime

from conftest import organisation
from eos_core.db import SessionLocal
from eos_core.security import create_token
from eos_core.tenant import platform_scope
from eos_tenancy.application import service as tenancy
from eos_tenancy.domain.models import Organisation
from eos_testing.tenancy import auth
from sqlalchemy import update

MINE = "/api/v1/tenancy/organisation"
ACCEPT = "/api/v1/tenancy/organisation/terms/accept"
NEW = "2027-02-01"


def me(client, headers) -> dict:
    return client.get("/api/v1/identity/auth/me", headers=headers).json()


def teacher(client, org: dict) -> dict:
    email = f"teacher@{org['org']['slug']}.example.com"
    r = client.post(
        "/api/v1/identity/users",
        json={"email": email, "name": "Teacher", "password": "Passw0rd!x", "roles": ["teacher"]},
        headers=org["headers"],
    )
    assert r.status_code == 201, r.text
    r = client.post(
        "/api/v1/identity/auth/login",
        json={"email": email, "password": "Passw0rd!x", "organisation_slug": org["org"]["slug"]},
    )
    assert r.status_code == 200, r.text
    return auth(r.json()["token"])


def test_an_organisation_on_the_version_in_force_is_current(client):
    a = organisation(client, "terms-now")
    body = client.get(MINE, headers=a["headers"]).json()
    assert body["terms_version"] == tenancy.DEFAULT_TERMS_VERSION
    assert body["terms_version_current"] == tenancy.DEFAULT_TERMS_VERSION and body["terms_current"] is True


def test_a_new_version_makes_it_out_of_date_and_sign_in_still_works(client, super_admin, monkeypatch):
    a = organisation(client, "terms-old")
    monkeypatch.setenv("EOS_TERMS_VERSION", NEW)
    r = client.post(
        "/api/v1/identity/auth/login",
        json={"email": a["email"], "password": a["password"], "organisation_slug": a["org"]["slug"]},
    )
    assert r.status_code == 200, r.text  # never blocked on the server
    body = client.get(MINE, headers=auth(r.json()["token"])).json()
    assert body["terms_current"] is False and body["terms_version_current"] == NEW
    assert body["terms_version"] == tenancy.DEFAULT_TERMS_VERSION
    # the super admin sees the same on the organisation
    detail = client.get(f"/api/v1/tenancy/admin/organisations/{a['org']['id']}", headers=super_admin).json()
    assert detail["terms_current"] is False and detail["terms_version_current"] == NEW


def test_an_organisation_registered_before_versions_were_kept_is_not_current(client):
    a = organisation(client, "terms-null")
    with SessionLocal() as db, platform_scope():
        db.execute(
            update(Organisation)
            .where(Organisation.id == a["org"]["id"])
            .values(terms_version=None, terms_accepted_at=None, terms_accepted_by=None)
        )
        db.commit()
    assert client.get(MINE, headers=a["headers"]).json()["terms_current"] is False


def test_the_admin_accepts_the_new_version(client, monkeypatch, fake_events):
    a = organisation(client, "terms-accept")
    admin_id = me(client, a["headers"])["id"]
    monkeypatch.setenv("EOS_TERMS_VERSION", NEW)
    moment = datetime(2027, 2, 3, 10, 0, tzinfo=UTC)
    monkeypatch.setattr(tenancy, "clock", lambda: moment)

    r = client.post(ACCEPT, json={"terms_version": NEW}, headers=a["headers"])
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["terms_version"] == NEW and body["terms_current"] is True
    assert body["terms_accepted_at"].startswith("2027-02-03T10:00") and body["terms_accepted_by"] == admin_id
    assert client.get(MINE, headers=a["headers"]).json()["terms_current"] is True

    ev = fake_events.assert_published("tenancy.organisation.terms_accepted", organisation_id=a["org"]["id"])
    assert ev["actor"] == admin_id
    assert ev["payload"] == {
        "organisation_id": a["org"]["id"],
        "terms_version": NEW,
        "previous_version": tenancy.DEFAULT_TERMS_VERSION,
        "accepted_by": admin_id,
        "accepted_at": body["terms_accepted_at"],
    }

    # accepting again changes nothing and publishes nothing
    monkeypatch.setattr(tenancy, "clock", lambda: datetime(2027, 3, 1, tzinfo=UTC))
    again = client.post(ACCEPT, headers=a["headers"])
    assert again.status_code == 200 and again.json()["terms_accepted_at"].startswith("2027-02-03T10:00")  # unchanged
    assert len(fake_events.find("tenancy.organisation.terms_accepted", organisation_id=a["org"]["id"])) == 1


def test_a_version_other_than_the_one_in_force_is_refused(client, monkeypatch):
    a = organisation(client, "terms-stale")
    monkeypatch.setenv("EOS_TERMS_VERSION", NEW)
    r = client.post(ACCEPT, json={"terms_version": tenancy.DEFAULT_TERMS_VERSION}, headers=a["headers"])
    assert r.status_code == 409 and "terms_version_mismatch" in r.json()["detail"]
    assert client.get(MINE, headers=a["headers"]).json()["terms_current"] is False


def test_only_an_organisation_administrator_may_accept(client, super_admin, monkeypatch):
    a = organisation(client, "terms-perm")
    t = teacher(client, a)
    monkeypatch.setenv("EOS_TERMS_VERSION", NEW)
    r = client.post(ACCEPT, headers=t)
    assert r.status_code == 403 and "tenancy:organisation:manage" in r.json()["detail"]
    assert client.get(MINE, headers=t).json()["terms_current"] is False  # a member may see it
    assert client.post(ACCEPT, headers=super_admin).status_code == 403  # no organisation
    assert client.post(ACCEPT).status_code == 401
    # a super admin impersonating the administrator cannot consent for the organisation
    admin = me(client, a["headers"])
    sa = me(client, super_admin)
    imp = auth(
        create_token(user_id=admin["id"], organisation_id=a["org"]["id"], roles=["org-admin"], impersonated_by=sa["id"])
    )
    r = client.post(ACCEPT, headers=imp)
    assert r.status_code == 403 and "impersonation" in r.json()["detail"]
    assert client.get(MINE, headers=a["headers"]).json()["terms_current"] is False


def test_accepting_changes_only_the_callers_organisation(client, monkeypatch):
    a = organisation(client, "terms-x1")
    b = organisation(client, "terms-x2", academy_type="law-college")
    monkeypatch.setenv("EOS_TERMS_VERSION", NEW)
    assert client.post(ACCEPT, params={"organisation_id": b["org"]["id"]}, headers=a["headers"]).status_code == 200
    assert client.get(MINE, headers=a["headers"]).json()["terms_current"] is True
    assert client.get(MINE, headers=b["headers"]).json()["terms_current"] is False
