"""The Privacy Notice acknowledgement and the data request register (DPDP gap D16 of the November 2026 pass, #148).

A user acknowledges the notice version in force once (idempotent per version) and is asked again when the version
changes; a user files withdrawal-of-consent, nomination, access, correction or erasure requests, which only the
organisation's admins list and close. Everything is the caller's own organisation only."""

from __future__ import annotations

import uuid

import pytest
from eos_core.events import OutboxEvent
from eos_core.security import create_token
from eos_core.tenant import platform_scope
from eos_identity.application import service
from eos_identity.domain.models import DataRequest, NoticeAcknowledgement, User
from sqlalchemy import select

PREFIX = "/api/v1/identity"
VERSION = "2026-11-20"


def _org() -> str:
    return f"org-{uuid.uuid4().hex[:12]}"


def _person(db, org: str, roles=("student",)) -> User:
    tag = uuid.uuid4().hex[:8]
    with platform_scope():
        u = service.create_user(
            db,
            organisation_id=org,
            email=f"p-{tag}@privacy.example.com",
            name=f"Person {tag}",
            password="Passw0rd!x",
            roles=list(roles),
        )
        db.commit()
    return u


def _as(user: User) -> dict:
    token = create_token(user_id=user.id, organisation_id=user.organisation_id, roles=list(user.roles))
    return {"Authorization": f"Bearer {token}"}


def _events(db, name: str) -> list[OutboxEvent]:
    db.expire_all()
    with platform_scope():
        return list(db.scalars(select(OutboxEvent).where(OutboxEvent.name == name)))


@pytest.fixture
def notice(monkeypatch):
    """The notice version in force, as apps/backend wires it from tenancy; the test changes it through the list."""
    current = [VERSION]
    monkeypatch.setattr(service.hooks, "notice_version", lambda: current[0])
    return current


# ---- the Privacy Notice -----------------------------------------------------------------------------------------


def test_a_new_user_has_not_acknowledged_the_notice(client, db, notice):
    u = _person(db, _org())
    r = client.get(f"{PREFIX}/me/notice", headers=_as(u))
    assert r.status_code == 200, r.text
    assert r.json() == {"version": VERSION, "acknowledged": False, "acknowledged_at": None}


def test_acknowledging_records_version_time_and_user_once_per_version(client, db, notice):
    org = _org()
    u = _person(db, org, roles=("faculty",))
    first = client.post(f"{PREFIX}/me/notice/acknowledge", json={"version": VERSION}, headers=_as(u))
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["version"] == VERSION and body["acknowledged"] is True and body["acknowledged_at"]
    again = client.post(f"{PREFIX}/me/notice/acknowledge", json={"version": VERSION}, headers=_as(u))
    assert again.status_code == 200 and again.json() == body  # the first acknowledgement's time, unchanged
    assert client.get(f"{PREFIX}/me/notice", headers=_as(u)).json() == body
    db.expire_all()
    with platform_scope():
        rows = list(db.scalars(select(NoticeAcknowledgement).where(NoticeAcknowledgement.user_id == u.id)))
    assert [(r.organisation_id, r.user_id, r.version) for r in rows] == [(org, u.id, VERSION)]
    evs = [e for e in _events(db, "identity.notice.acknowledged") if e.payload.get("user_id") == u.id]
    assert len(evs) == 1  # published the first time only
    assert evs[0].payload == {"user_id": u.id, "version": VERSION} and evs[0].organisation_id == org


def test_a_new_notice_version_needs_acknowledging_again(client, db, notice):
    u = _person(db, _org())
    assert client.post(f"{PREFIX}/me/notice/acknowledge", json={"version": VERSION}, headers=_as(u)).status_code == 200
    notice[0] = "2027-01-15"
    r = client.get(f"{PREFIX}/me/notice", headers=_as(u)).json()
    assert r == {"version": "2027-01-15", "acknowledged": False, "acknowledged_at": None}
    # the page showed the old notice: refused, so nobody is recorded as having read a version they never saw
    stale = client.post(f"{PREFIX}/me/notice/acknowledge", json={"version": VERSION}, headers=_as(u))
    assert stale.status_code == 409 and stale.json()["code"] == "notice_version_changed"
    ok = client.post(f"{PREFIX}/me/notice/acknowledge", json={"version": "2027-01-15"}, headers=_as(u))
    assert ok.status_code == 200 and ok.json()["acknowledged"] is True
    db.expire_all()
    with platform_scope():
        versions = sorted(
            db.scalars(select(NoticeAcknowledgement.version).where(NoticeAcknowledgement.user_id == u.id))
        )
    assert versions == ["2026-11-20", "2027-01-15"]


def test_no_notice_configured_means_nothing_to_acknowledge(client, db):
    # identity alone: the default hook knows no notice version
    u = _person(db, _org())
    assert client.get(f"{PREFIX}/me/notice", headers=_as(u)).json() == {
        "version": None,
        "acknowledged": False,
        "acknowledged_at": None,
    }
    r = client.post(f"{PREFIX}/me/notice/acknowledge", json={"version": VERSION}, headers=_as(u))
    assert r.status_code == 409 and r.json()["code"] == "notice_version_changed"


def test_acknowledgement_is_per_user_and_per_organisation(client, db, notice):
    org_a, org_b = _org(), _org()
    a, a2, b = _person(db, org_a), _person(db, org_a), _person(db, org_b)
    client.post(f"{PREFIX}/me/notice/acknowledge", json={"version": VERSION}, headers=_as(a))
    assert client.get(f"{PREFIX}/me/notice", headers=_as(a)).json()["acknowledged"] is True
    assert client.get(f"{PREFIX}/me/notice", headers=_as(a2)).json()["acknowledged"] is False
    assert client.get(f"{PREFIX}/me/notice", headers=_as(b)).json()["acknowledged"] is False


def test_the_super_admin_has_no_notice_route(client, db, notice):
    token = create_token(user_id=_super_admin(db).id, organisation_id=None, roles=["super-admin"], super_admin=True)
    r = client.get(f"{PREFIX}/me/notice", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 403


def _super_admin(db) -> User:
    with platform_scope():
        u = service.create_user(
            db,
            organisation_id=None,
            email=f"sa-{uuid.uuid4().hex[:8]}@privacy.example.com",
            name="Operator",
            password="Passw0rd!x",
            roles=["super-admin"],
            is_super_admin=True,
        )
        db.commit()
    return u


# ---- data requests ----------------------------------------------------------------------------------------------


def test_a_request_is_recorded_open_and_listed_for_the_filer_and_admins(client, db):
    org = _org()
    admin, student = _person(db, org, roles=("org-admin",)), _person(db, org)
    r = client.post(
        f"{PREFIX}/me/data-requests",
        json={"type": "withdraw_consent", "details": "Stop using my photo on the website."},
        headers=_as(student),
    )
    assert r.status_code == 201, r.text
    req = r.json()
    assert (req["organisation_id"], req["user_id"], req["type"], req["status"]) == (
        org,
        student.id,
        "withdraw_consent",
        "open",
    )
    assert req["details"] == "Stop using my photo on the website." and req["closed_at"] is None
    assert [x["id"] for x in client.get(f"{PREFIX}/me/data-requests", headers=_as(student)).json()] == [req["id"]]
    listed = client.get(f"{PREFIX}/data-requests", headers=_as(admin))
    assert listed.status_code == 200
    (row,) = listed.json()
    assert row["id"] == req["id"]
    assert row["requester"] == {"id": student.id, "name": student.name, "email": student.email}
    (ev,) = [e for e in _events(db, "identity.data_request.submitted") if e.payload.get("request_id") == req["id"]]
    # ids and the type only: the details may hold personal data and the audit record is permanent
    assert ev.payload == {"request_id": req["id"], "user_id": student.id, "type": "withdraw_consent"}
    assert ev.actor == student.id and ev.organisation_id == org


def test_only_admins_list_and_close_requests(client, db):
    org = _org()
    student, faculty = _person(db, org), _person(db, org, roles=("faculty",))
    req = client.post(f"{PREFIX}/me/data-requests", json={"type": "access"}, headers=_as(student)).json()
    for who in (student, faculty):
        assert client.get(f"{PREFIX}/data-requests", headers=_as(who)).status_code == 403
        close = client.post(f"{PREFIX}/data-requests/{req['id']}/close", json={"note": "x"}, headers=_as(who))
        assert close.status_code == 403
    # a user sees their own requests only
    assert client.get(f"{PREFIX}/me/data-requests", headers=_as(faculty)).json() == []


def test_an_admin_closes_a_request_with_a_note_once(client, db):
    org = _org()
    admin, student = _person(db, org, roles=("org-admin",)), _person(db, org)
    req = client.post(
        f"{PREFIX}/me/data-requests",
        json={"type": "nominate", "details": "My mother, Asha, asha@example.com"},
        headers=_as(student),
    ).json()
    r = client.post(
        f"{PREFIX}/data-requests/{req['id']}/close", json={"note": "Nominee recorded on file."}, headers=_as(admin)
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "closed" and body["closed_by"] == admin.id and body["closed_at"]
    assert body["resolution_note"] == "Nominee recorded on file."
    again = client.post(f"{PREFIX}/data-requests/{req['id']}/close", json={"note": "again"}, headers=_as(admin))
    assert again.status_code == 409 and again.json()["code"] == "already_closed"
    assert [x["id"] for x in client.get(f"{PREFIX}/data-requests?status=open", headers=_as(admin)).json()] == []
    assert [x["id"] for x in client.get(f"{PREFIX}/data-requests?status=closed", headers=_as(admin)).json()] == [
        req["id"]
    ]
    assert client.get(f"{PREFIX}/me/data-requests", headers=_as(student)).json()[0]["status"] == "closed"
    (ev,) = [e for e in _events(db, "identity.data_request.closed") if e.payload.get("request_id") == req["id"]]
    assert ev.payload == {"request_id": req["id"], "user_id": student.id, "type": "nominate"}
    assert ev.actor == admin.id


@pytest.mark.parametrize(
    "body",
    [
        {"type": "delete_everything"},
        {"type": "nominate"},
        {"type": "nominate", "details": "   "},
        {"type": "access", "details": "x" * 2001},
        {"type": "access", "user_id": "someone-else"},
    ],
)
def test_invalid_requests_are_refused(client, db, body):
    u = _person(db, _org())
    assert client.post(f"{PREFIX}/me/data-requests", json=body, headers=_as(u)).status_code == 422


def test_requests_never_cross_organisations(client, db):
    org_a, org_b = _org(), _org()
    admin_a, admin_b = _person(db, org_a, roles=("org-admin",)), _person(db, org_b, roles=("org-admin",))
    student_a = _person(db, org_a)
    req = client.post(f"{PREFIX}/me/data-requests", json={"type": "erasure"}, headers=_as(student_a)).json()
    assert req["id"] in {x["id"] for x in client.get(f"{PREFIX}/data-requests", headers=_as(admin_a)).json()}
    assert client.get(f"{PREFIX}/data-requests", headers=_as(admin_b)).json() == []
    close = client.post(f"{PREFIX}/data-requests/{req['id']}/close", json={"note": "done"}, headers=_as(admin_b))
    assert close.status_code == 404
    db.expire_all()
    with platform_scope():
        assert db.get(DataRequest, req["id"]).status == "open"
    # and the service, called for organisation B, finds nothing of A's even when asked by id
    with pytest.raises(service.DataRequestNotFoundError):
        service.close_data_request(db, organisation_id=org_b, request_id=req["id"], actor=admin_b.id, note="x")
    assert service.list_own_data_requests(db, organisation_id=org_b, user_id=student_a.id) == []


def test_erasing_a_user_clears_the_details_of_their_requests_and_keeps_the_register(client, db):
    org = _org()
    admin, student = _person(db, org, roles=("org-admin",)), _person(db, org)
    req = client.post(
        f"{PREFIX}/me/data-requests",
        json={"type": "erasure", "details": "Call me on 98450 00000"},
        headers=_as(student),
    ).json()
    assert client.delete(f"{PREFIX}/users/{student.id}", headers=_as(admin)).status_code == 204
    (row,) = [x for x in client.get(f"{PREFIX}/data-requests", headers=_as(admin)).json() if x["id"] == req["id"]]
    assert (row["type"], row["status"], row["details"]) == ("erasure", "open", "")
    assert row["requester"]["name"] == service.ERASED_NAME
    close = client.post(f"{PREFIX}/data-requests/{req['id']}/close", json={"note": "Erased."}, headers=_as(admin))
    assert close.status_code == 200
