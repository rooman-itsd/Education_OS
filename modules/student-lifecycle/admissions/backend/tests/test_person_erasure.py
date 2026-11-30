"""Erasing a person's applications (DPDP D9, ADR-0009) and the per-person export (D8).

- both erasure events are consumed; the applicant's personal fields go, the admission decision record stays
- another applicant of the same organisation is untouched; another organisation is untouched
- replaying an event, or a second event for the same person, changes nothing more
- export holds the person's rows only, in every table, and shows what remains after an erasure
"""

from __future__ import annotations

import types
from datetime import date

import pytest
from conftest import add_application, add_document, add_offer
from eos_admissions import personal_data
from eos_admissions.application.consumers import CONSUMERS, PERSON_ERASED, USER_ERASED
from eos_admissions.infrastructure.models import (
    TABLES,
    Application,
    ApplicationDocument,
    AuditEntry,
    MeritList,
    MeritListEntry,
    Offer,
)
from eos_core.db import SessionLocal, new_id, utcnow
from eos_core.tenant import organisation_scope
from sqlalchemy import select


def _build(db, org, user_id):
    app = add_application(
        db,
        org,
        applicant_first_name="Ana",
        applicant_last_name="Silva",
        applicant_email=f"{user_id[:6]}@example.com",
        applicant_phone="+91 98450 00000",
        applicant_date_of_birth=date(2008, 3, 4),
        applicant_user_id=user_id,
        status="eligible",
    )
    doc = add_document(db, app, label="Marksheet of Ana", verification_note="blurry")
    offer = add_offer(db, app, note="Welcome Ana", decline_reason="moving abroad")
    merit = MeritList(organisation_id=org, programme_id=app.programme_id, academic_year="2026-27", created_by="s")
    db.add(merit)
    db.flush()
    entry = MeritListEntry(organisation_id=org, merit_list_id=merit.id, application_id=app.id, rank=1, score=91.5)
    db.add(entry)
    for entity, entity_id in (("application", app.id), ("application_document", doc.id), ("offer", offer.id)):
        db.add(
            AuditEntry(
                organisation_id=org,
                actor="staff",
                action="x",
                entity=entity,
                entity_id=entity_id,
                detail={"reason": "Ana is unwell"},
            )
        )
    db.flush()
    return app, doc, offer, entry


def _snapshot(db, org, app):
    out = {}
    for model, col in (
        (Application, Application.id),
        (ApplicationDocument, ApplicationDocument.application_id),
        (Offer, Offer.application_id),
        (MeritListEntry, MeritListEntry.application_id),
    ):
        rows = db.scalars(select(model).where(model.organisation_id == org, col == app.id).order_by(model.id))
        out[model.__tablename__] = [{c.name: getattr(r, c.name) for c in model.__table__.columns} for r in rows]
    return out


def _event(org, name, payload):
    return types.SimpleNamespace(
        id=new_id(), name=name, organisation_id=org, payload=payload, occurred_at=utcnow(), version=1, actor=None
    )


def _run(org, event):
    with organisation_scope(org), SessionLocal() as session:
        session.info["organisation_id"] = org
        CONSUMERS[event.name](session, event)
        session.commit()


@pytest.fixture
def committed(org):
    """Two applicants of the same organisation, committed so the handler's own session sees them."""
    ids = {"person": new_id(), "user": new_id(), "other": new_id()}
    with organisation_scope(org), SessionLocal() as session:
        session.info["organisation_id"] = org
        a = _build(session, org, ids["user"])
        b = _build(session, org, ids["other"])
        session.commit()
        ids["app"], ids["other_app"] = a[0].id, b[0].id
    return ids


def _state(org, app_id):
    with organisation_scope(org), SessionLocal() as session:
        session.info["organisation_id"] = org
        app = session.get(Application, app_id)
        return _snapshot(session, org, app)


def _audit_details(org, ids):
    with organisation_scope(org), SessionLocal() as session:
        rows = session.scalars(select(AuditEntry).where(AuditEntry.organisation_id == org)).all()
        return [r.detail for r in rows if r.entity_id in ids]


def test_erasure_anonymises_the_application_and_keeps_the_decision_record(org, committed):
    before = _state(org, committed["app"])
    _run(org, _event(org, USER_ERASED, {"user_id": committed["user"], "erased_at": "2026-12-01T00:00:00Z"}))
    after = _state(org, committed["app"])
    app = after["admissions_application"][0]
    assert (app["applicant_first_name"], app["applicant_last_name"]) == ("Erased", "person")
    assert app["applicant_email"] == f"erased-{committed['app']}@erased.invalid"
    assert app["applicant_phone"] is None and app["applicant_date_of_birth"] is None
    kept = before["admissions_application"][0]
    for column in ("status", "programme_id", "academic_year", "submitted_at", "applicant_user_id", "reference_number"):
        assert app[column] == kept[column]
    assert after["admissions_application_document"] == []
    offer = after["admissions_offer"][0]
    assert offer["note"] is None and offer["decline_reason"] is None
    assert offer["status"] == before["admissions_offer"][0]["status"]
    assert after["admissions_merit_list_entry"] == before["admissions_merit_list_entry"]
    with organisation_scope(org), SessionLocal() as session:
        entities = [
            committed["app"],
            *session.scalars(select(Offer.id).where(Offer.application_id == committed["app"])),
        ]
    assert all(d is None for d in _audit_details(org, entities))


def test_another_applicant_of_the_same_organisation_is_untouched(org, committed):
    before = _state(org, committed["other_app"])
    _run(org, _event(org, USER_ERASED, {"user_id": committed["user"], "erased_at": "x"}))
    assert _state(org, committed["other_app"]) == before


def test_replay_and_second_event_change_nothing_more(org, committed):
    event = _event(org, PERSON_ERASED, {"person_id": committed["person"], "identity_user_id": committed["user"]})
    _run(org, event)
    once = _state(org, committed["app"])
    _run(org, event)
    _run(org, _event(org, USER_ERASED, {"user_id": committed["user"], "erased_at": "x"}))
    assert _state(org, committed["app"]) == once
    with organisation_scope(org), SessionLocal() as session:
        assert personal_data.erase(session, org, [committed["user"]]) == {
            t.name: 0
            for t in TABLES
            if t.name
            in {
                "admissions_application",
                "admissions_application_document",
                "admissions_offer",
                "admissions_audit_entry",
            }
        }


def test_other_organisation_is_untouched_and_not_exported(org, other_org, committed):
    before = _state(org, committed["app"])
    _run(other_org, _event(other_org, USER_ERASED, {"user_id": committed["user"], "erased_at": "x"}))
    assert _state(org, committed["app"]) == before
    with organisation_scope(other_org), SessionLocal() as session:
        out = personal_data.export(session, other_org, [committed["user"]])
    assert all(rows == [] for rows in out.values())


@pytest.mark.parametrize("name", [USER_ERASED, PERSON_ERASED])
def test_both_events_run(org, committed, name):
    assert name in CONSUMERS
    payload = (
        {"user_id": committed["user"]}
        if name == USER_ERASED
        else {
            "person_id": committed["person"],
            "identity_user_id": None,
        }
    )
    if name == PERSON_ERASED:
        # no account linked: only the person id is matched, which names no application here
        before = _state(org, committed["app"])
        _run(org, _event(org, name, payload))
        assert _state(org, committed["app"]) == before
        payload["person_id"] = committed["user"]
    _run(org, _event(org, name, payload))
    assert _state(org, committed["app"])["admissions_application"][0]["applicant_first_name"] == "Erased"


def test_malformed_ids_raise_and_missing_organisation_is_ignored(org, committed):
    with pytest.raises(ValueError):
        _run(org, _event(org, USER_ERASED, {"user_id": "not-a-uuid"}))
    with pytest.raises(ValueError):
        _run(org, _event(org, PERSON_ERASED, {"person_id": committed["person"], "identity_user_id": "nope"}))
    with SessionLocal() as session:
        CONSUMERS[USER_ERASED](session, _event(None, USER_ERASED, {"user_id": committed["user"]}))
    assert _state(org, committed["app"])["admissions_application"][0]["applicant_first_name"] == "Ana"


def test_export_holds_the_persons_rows_only_and_shows_what_remains(org, committed):
    def export():
        with organisation_scope(org), SessionLocal() as session:
            return personal_data.export(session, org, [committed["user"]])

    out = export()
    assert set(out) == {t.name for t in TABLES} == set(personal_data.PERSON_DATA["tables"])
    assert [a["id"] for a in out["admissions_application"]] == [committed["app"]]
    assert out["admissions_application"][0]["applicant_user_id"] == committed["user"]
    assert out["admissions_application"][0]["applicant"]["first_name"] == "Ana"
    assert len(out["admissions_application_document"]) == 1 and len(out["admissions_offer"]) == 1
    assert [r["application_id"] for r in out["admissions_merit_list_entry"]] == [committed["app"]]
    assert len(out["admissions_audit_entry"]) == 3 and out["admissions_merit_list"] == []
    other = {r["id"] for rows in out.values() for r in rows if "id" in r}
    assert committed["other_app"] not in other
    _run(org, _event(org, USER_ERASED, {"user_id": committed["user"]}))
    after = export()
    assert after["admissions_application"][0]["applicant"]["first_name"] == "Erased"
    assert after["admissions_application_document"] == []
    assert "Ana" not in str(after)
