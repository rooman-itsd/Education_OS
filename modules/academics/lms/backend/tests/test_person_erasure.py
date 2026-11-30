"""Per-person erasure and export (DPDP D8/D9, ADR-0009): anonymised, idempotent, tenant-scoped, exported."""

from types import SimpleNamespace

import pytest
from conftest import NOW, Org
from eos_core.db import SessionLocal, new_id, utcnow
from eos_core.tenant import organisation_scope
from eos_lms import personal_data as pd
from eos_lms.application import consumers as cons
from eos_lms.infrastructure.models import (
    TABLES,
    AuditEntry,
    DiscussionPost,
    DiscussionThread,
    Grade,
    MemberRef,
    PersonAccount,
    ProcessedEvent,
    QuizAttempt,
    Submission,
)
from sqlalchemy import select


class Learner:
    """One learner's rows in one organisation, keyed partly by person id and partly by identity user id."""

    def __init__(self, org_id: str, name: str):
        self.org, self.person, self.user = org_id, new_id(), new_id()
        space, other = new_id(), new_id()
        with organisation_scope(org_id), SessionLocal() as db:
            db.info["organisation_id"] = org_id
            db.add(PersonAccount(organisation_id=org_id, person_id=self.person, identity_user_id=self.user))
            db.add(
                MemberRef(
                    organisation_id=org_id,
                    registration_id=new_id(),
                    course_offering_id=new_id(),
                    student_id=self.person,
                    student_name=name,
                    status="active",
                )
            )
            for sid in (self.person, self.user):
                db.add(
                    Submission(
                        organisation_id=org_id,
                        assignment_id=other,
                        course_space_id=space,
                        student_id=sid,
                        attempt=1,
                        document_ids=[new_id()],
                        text=f"essay by {name}",
                        submitted_at=NOW,
                        status="submitted",
                    )
                )
                db.add(
                    QuizAttempt(
                        organisation_id=org_id,
                        quiz_id=other,
                        course_space_id=space,
                        student_id=sid,
                        attempt_number=1,
                        started_at=NOW,
                        must_submit_by=NOW,
                        answers=[{"a": name}],
                        question_scores={"q": 1},
                        auto_score=3.0,
                        manual_grading_state="none",
                        status="submitted",
                    )
                )
                db.add(
                    Grade(
                        organisation_id=org_id,
                        item_type="assignment",
                        item_id=new_id(),
                        course_space_id=space,
                        student_id=sid,
                        points=7,
                        max_points=10,
                        feedback=f"well done {name}",
                        change_reason="re-marked",
                        status="released",
                        source="manual",
                    )
                )
            db.add(
                DiscussionThread(
                    organisation_id=org_id,
                    course_space_id=space,
                    title="t",
                    body=f"hi {name}",
                    created_by=self.user,
                    last_activity_at=NOW,
                )
            )
            db.add(
                DiscussionPost(
                    organisation_id=org_id,
                    thread_id=new_id(),
                    body=f"reply {name}",
                    created_by=self.user,
                    state="visible",
                )
            )
            db.add(
                AuditEntry(
                    organisation_id=org_id,
                    actor=new_id(),
                    action="grade.released",
                    entity="grade",
                    entity_id=self.person,
                )
            )
            db.commit()


def snapshot(org_id: str, ids: list[str]) -> dict:
    with organisation_scope(org_id), SessionLocal() as db:
        db.info["organisation_id"] = org_id
        return pd.export(db, org_id, ids)


def fire(name: str, org_id: str, payload: dict, event_id: str | None = None) -> str:
    event = SimpleNamespace(
        id=event_id or new_id(),
        name=name,
        organisation_id=org_id,
        payload=payload,
        occurred_at=utcnow(),
        version=1,
        actor=None,
    )
    with organisation_scope(org_id), SessionLocal() as db:
        db.info["organisation_id"] = org_id
        out = cons.CONSUMERS[name](db, event)
        db.commit()
    return out


def person_event(learner: Learner) -> dict:
    return {
        "organisation_id": learner.org,
        "person_id": learner.person,
        "identity_user_id": learner.user,
        "erased_at": NOW.isoformat(),
    }


def test_erasure_clears_the_person_and_leaves_a_neighbour_alone():
    org = Org().id
    a, b = Learner(org, "Asha"), Learner(org, "Bala")
    before_b = snapshot(org, [b.person])
    assert fire(pd.PERSON_ERASED, org, person_event(a)) == "applied"
    after = snapshot(org, [a.person, a.user])
    assert len(after["lms_submission"]) == 2
    for s in after["lms_submission"]:
        assert s["text"] is None and s["document_ids"] == []
    for q in after["lms_quiz_attempt"]:
        assert q["answers"] == [] and q["auto_score"] == 3.0 and q["question_scores"] == {"q": 1}
    for g in after["lms_grade"]:
        assert g["feedback"] is None and g["change_reason"] is None and g["points"] == 7
    assert all(p["body"] == "[erased]" for p in after["lms_discussion_post"] + after["lms_discussion_thread"])
    assert after["lms_member_ref"][0]["student_name"] is None
    assert after["lms_person_account"] == []
    assert "Asha" not in str(after)
    assert snapshot(org, [b.person]) == before_b
    assert "Bala" in str(before_b)


def test_replay_and_a_second_event_change_nothing_more():
    org = Org().id
    a = Learner(org, "Asha")
    event_id = new_id()
    fire(pd.PERSON_ERASED, org, person_event(a), event_id)
    once = snapshot(org, [a.person, a.user])
    assert fire(pd.PERSON_ERASED, org, person_event(a), event_id) == "duplicate"
    assert fire(pd.USER_ERASED, org, {"user_id": a.user, "erased_at": NOW.isoformat()}) == "applied"
    assert snapshot(org, [a.person, a.user]) == once
    with organisation_scope(org), SessionLocal() as db:
        assert pd.erase(db, org, [a.person, a.user]) == {}
        names = sorted(db.scalars(select(ProcessedEvent.name).where(ProcessedEvent.organisation_id == org)))
    assert names == sorted([pd.PERSON_ERASED, pd.USER_ERASED])


def test_user_event_widens_through_person_account():
    org = Org().id
    a = Learner(org, "Asha")
    fire(pd.USER_ERASED, org, {"user_id": a.user, "erased_at": NOW.isoformat()})
    after = snapshot(org, [a.person, a.user])
    assert all(s["text"] is None for s in after["lms_submission"])
    assert after["lms_member_ref"][0]["student_name"] is None
    assert after["lms_person_account"] == []


def test_another_organisation_is_untouched():
    org_a, org_b = Org().id, Org().id
    a = Learner(org_a, "Asha")
    before = snapshot(org_a, [a.person, a.user])
    fire(pd.PERSON_ERASED, org_b, person_event(a))
    assert snapshot(org_a, [a.person, a.user]) == before
    assert all(rows == [] for rows in snapshot(org_b, [a.person, a.user]).values())


def test_export_is_the_persons_rows_only_and_names_every_table():
    org = Org().id
    a, b = Learner(org, "Asha"), Learner(org, "Bala")
    out = snapshot(org, [a.person])
    assert set(out) == {t.name for t in TABLES} == set(pd.PERSON_DATA["tables"])
    ids = {a.person, a.user}
    subject = {
        "lms_submission": "student_id",
        "lms_quiz_attempt": "student_id",
        "lms_grade": "student_id",
        "lms_member_ref": "student_id",
        "lms_discussion_thread": "created_by",
        "lms_discussion_post": "created_by",
    }
    for table, column in subject.items():
        assert out[table], table
        assert {r[column] for r in out[table]} <= ids
    assert [r["person_id"] for r in out["lms_person_account"]] == [a.person]
    assert "Bala" not in str(out) and b.person not in str(out)
    assert out["lms_audit_entry"] == [] and out["lms_course_space"] == []
    assert pd.PERSON_DATA["export"] is pd.export


@pytest.mark.parametrize("name", [pd.USER_ERASED, pd.PERSON_ERASED])
def test_both_events_are_consumed(name):
    assert name in cons.CONSUMERS
    org = Org().id
    a = Learner(org, "Asha")
    payload = {"user_id": a.user, "erased_at": NOW.isoformat()} if name == pd.USER_ERASED else person_event(a)
    assert fire(name, org, payload) == "applied"
    assert snapshot(org, [a.person])["lms_member_ref"][0]["student_name"] is None


def test_malformed_ids_raise_and_no_organisation_is_ignored():
    org = Org().id
    with pytest.raises(ValueError):
        fire(pd.USER_ERASED, org, {"user_id": "nope"})
    with pytest.raises(ValueError):
        fire(pd.PERSON_ERASED, org, {"person_id": new_id(), "identity_user_id": "x"})
    event = SimpleNamespace(
        id=new_id(),
        name=pd.USER_ERASED,
        organisation_id=None,
        payload={"user_id": new_id()},
        occurred_at=NOW,
        version=1,
        actor=None,
    )
    with SessionLocal() as db:
        assert pd.on_user_erased(db, event) == "ignored"
