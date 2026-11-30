"""The organisation's IANA time zone (decision D1): stored by tenancy, set by its administrator through PATCH /organisation,
and read by other modules through eos_core.organisation (the `eos.organisation_timezone` entry point). There is no default
zone: an organisation that has not set one has none. Runs with the module alone on SQLite."""

import tomllib
import uuid
from importlib import metadata
from pathlib import Path

import pytest
from conftest import organisation
from eos_core import organisation as core_organisation
from eos_core.db import SessionLocal
from eos_core.organisation import InvalidTimezoneError, validate_timezone
from eos_core.security import create_token
from eos_core.tenant import organisation_scope
from eos_identity.application import service as identity
from eos_tenancy.application import service as tenancy
from eos_tenancy.application.service import organisation_timezone
from eos_testing.tenancy import auth

URL = "/api/v1/tenancy/organisation"


@pytest.fixture
def org(client):
    return organisation(client, f"tz-{uuid.uuid4().hex[:8]}")


def test_a_new_organisation_has_no_time_zone_and_no_default_is_assumed(client, org):
    body = client.get(URL, headers=auth(org["token"])).json()
    assert body["timezone"] is None
    with SessionLocal() as db:
        assert organisation_timezone(db, org["org"]["id"]) is None


def test_the_administrator_sets_it_and_it_is_read_back(client, org):
    r = client.patch(URL, json={"timezone": "Asia/Kolkata"}, headers=auth(org["token"]))
    assert r.status_code == 200, r.text
    assert r.json()["timezone"] == "Asia/Kolkata"
    assert client.get(URL, headers=auth(org["token"])).json()["timezone"] == "Asia/Kolkata"
    with SessionLocal() as db:
        assert organisation_timezone(db, org["org"]["id"]) == "Asia/Kolkata"


def test_it_can_be_changed_and_cleared(client, org):
    client.patch(URL, json={"timezone": "Asia/Dubai"}, headers=auth(org["token"]))
    changed = client.patch(URL, json={"timezone": "Europe/London"}, headers=auth(org["token"]))
    assert changed.json()["timezone"] == "Europe/London"
    cleared = client.patch(URL, json={"timezone": None}, headers=auth(org["token"]))
    assert cleared.status_code == 200 and cleared.json()["timezone"] is None


@pytest.mark.parametrize("name", ["IST", "Mars/Olympus", "", " Asia/Kolkata", "../etc/passwd", "asia/kolkata ", 5])
def test_a_name_that_is_not_an_iana_zone_is_refused_and_nothing_changes(client, org, name):
    client.patch(URL, json={"timezone": "Asia/Kolkata"}, headers=auth(org["token"]))
    r = client.patch(URL, json={"timezone": name}, headers=auth(org["token"]))
    assert r.status_code in (400, 422), r.text
    assert client.get(URL, headers=auth(org["token"])).json()["timezone"] == "Asia/Kolkata"


def test_a_field_that_is_not_built_yet_is_refused_not_ignored(client, org):
    for body in ({"name": "New name"}, {"settings": {"a": 1}}, {"logo_document_id": "x"}, {}):
        r = client.patch(URL, json=body, headers=auth(org["token"]))
        assert r.status_code in (400, 422), (body, r.text)


def test_only_someone_who_manages_the_organisation_may_set_it(client, org):
    with organisation_scope(org["org"]["id"]), SessionLocal() as db:
        faculty = identity.create_user(
            db,
            organisation_id=org["org"]["id"],
            email=f"faculty-{uuid.uuid4().hex[:6]}@tz.example.com",
            name="Faculty",
            password="Passw0rd!x",
            roles=["faculty"],
        )
        db.commit()
        faculty_id = faculty.id
    token = create_token(user_id=faculty_id, organisation_id=org["org"]["id"], roles=["faculty"])
    assert client.patch(URL, json={"timezone": "Asia/Kolkata"}, headers=auth(token)).status_code == 403
    assert client.patch(URL, json={"timezone": "Asia/Kolkata"}).status_code == 401


def test_one_organisations_zone_never_reaches_another(client, org):
    other = organisation(client, f"tz-{uuid.uuid4().hex[:8]}")
    client.patch(URL, json={"timezone": "Asia/Tokyo"}, headers=auth(org["token"]))
    assert client.get(URL, headers=auth(other["token"])).json()["timezone"] is None
    with SessionLocal() as db:
        assert organisation_timezone(db, other["org"]["id"]) is None
        assert organisation_timezone(db, str(uuid.uuid4())) is None  # an unknown organisation has none either


def test_it_is_declared_on_the_entry_point_other_modules_read_it_through():
    declared = tomllib.loads((Path(__file__).resolve().parents[1] / "pyproject.toml").read_text(encoding="utf-8"))
    points = declared["project"]["entry-points"][core_organisation.GROUP]
    assert points == {"tenancy": "eos_tenancy.application.service:organisation_timezone"}
    installed = {p.name: p for p in metadata.entry_points(group=core_organisation.GROUP)}
    if installed:  # an install made before this declaration has none; a fresh install (CI) has it
        assert installed["tenancy"].load() is tenancy.organisation_timezone


def test_eos_core_reads_it_through_the_provider_without_importing_tenancy(client, org, monkeypatch):
    class Point:
        def load(self):
            return tenancy.organisation_timezone

    monkeypatch.setattr(core_organisation.metadata, "entry_points", lambda group: [Point()])
    core_organisation.reset_cache()
    try:
        client.patch(URL, json={"timezone": "America/New_York"}, headers=auth(org["token"]))
        with SessionLocal() as db:
            assert core_organisation.organisation_timezone(db, org["org"]["id"]) == "America/New_York"
            assert str(core_organisation.organisation_zone(db, org["org"]["id"])) == "America/New_York"
            assert core_organisation.organisation_zone(db, str(uuid.uuid4())) is None
    finally:
        core_organisation.reset_cache()


@pytest.mark.parametrize("name", ["Asia/Kolkata", "UTC", "Europe/London", "America/Argentina/Buenos_Aires"])
def test_validate_accepts_real_iana_names(name):
    assert validate_timezone(name) == name


@pytest.mark.parametrize("name", ["", "IST", "EST5EDT ", "../x", None, 3, "Asia/Kolkata\n"])
def test_validate_refuses_everything_else(name):
    with pytest.raises(InvalidTimezoneError):
        validate_timezone(name)


def test_the_active_organisations_are_listed_for_the_scheduler_and_only_the_active_ones(client, org):
    from eos_core.tenant import platform_scope
    from eos_tenancy.application.service import active_organisation_ids
    from eos_tenancy.domain.models import Organisation

    suspended = organisation(client, f"tz-{uuid.uuid4().hex[:8]}")
    with platform_scope(), SessionLocal() as db:
        db.get(Organisation, suspended["org"]["id"]).status = "suspended"
        db.commit()
    with SessionLocal() as db:
        ids = active_organisation_ids(db)
    assert org["org"]["id"] in ids and suspended["org"]["id"] not in ids
    declared = tomllib.loads((Path(__file__).resolve().parents[1] / "pyproject.toml").read_text(encoding="utf-8"))
    assert declared["project"]["entry-points"]["eos.active_organisations"] == {
        "tenancy": "eos_tenancy.application.service:active_organisation_ids"
    }
