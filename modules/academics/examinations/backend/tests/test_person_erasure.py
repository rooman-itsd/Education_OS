"""Per-person erasure and export (DPDP, ADR-0009): what is anonymised, what is kept (marks, results, grades, hall-ticket
facts), the other person of the same organisation left alone, replay, organisation isolation and the export."""

import pytest

pytest.importorskip("eos_core", reason="needs eos_core on PYTHONPATH (see conftest.py)")

from conftest import NOW, uid  # noqa: E402
from eos_core.db import SessionLocal, init_db  # noqa: E402
from eos_core.tenant import organisation_scope  # noqa: E402
from eos_examinations.application.consumers import CONSUMERS, IDENTITY_USER_ERASED, PERSON_ERASED  # noqa: E402
from eos_examinations.infrastructure.models import (  # noqa: E402
    TABLES,
    AuditEntry,
    CandidateRow,
    ExamDutyRow,
    HallTicketRow,
    MarkEntryRow,
    PersonAccount,
    PersonStatus,
    ProcessedEvent,
    RegistrationRef,
    ResultRow,
)
from eos_examinations.personal_data import PERSON_DATA, export  # noqa: E402
from sqlalchemy import select  # noqa: E402
from test_consumers import deliver  # noqa: E402


@pytest.fixture(scope="module", autouse=True)
def _tables():
    init_db()


class Subject:
    """One person's rows in one organisation, under a person id and a linked account id."""

    def __init__(self, org: str):
        self.org, self.person, self.user = org, uid(), uid()
        self.cycle, self.paper, self.offering = uid(), uid(), uid()
        self.candidate, self.mark, self.result, self.ticket, self.duty = uid(), uid(), uid(), uid(), uid()
        with organisation_scope(org), SessionLocal() as db:
            db.info["organisation_id"] = org
            db.add_all(
                [
                    PersonAccount(organisation_id=org, person_id=self.person, identity_user_id=self.user),
                    PersonStatus(organisation_id=org, person_id=self.person, status="active", status_as_of=NOW),
                    CandidateRow(
                        id=self.candidate,
                        organisation_id=org,
                        exam_cycle_id=self.cycle,
                        exam_paper_id=self.paper,
                        course_offering_id=self.offering,
                        student_id=self.person,
                        eligibility_status="eligible",
                        eligibility_reasons=[{"code": "manual_override", "detail": "medical leave of Asha"}],
                        overridden_by=uid(),
                        override_reason="medical leave of Asha",
                    ),
                    MarkEntryRow(
                        id=self.mark,
                        organisation_id=org,
                        candidate_id=self.candidate,
                        marks_obtained=72,
                        entered_by=uid(),
                        entered_at=NOW,
                        moderation_delta=2,
                        moderation_reason="Asha's answer re-read",
                        status="locked",
                    ),
                    ResultRow(
                        id=self.result,
                        organisation_id=org,
                        exam_cycle_id=self.cycle,
                        student_id=self.person,
                        course_offering_id=self.offering,
                        components=[{"code": "END", "marks": "74"}],
                        weighted_percent=74,
                        grade="P",
                        grade_point=6,
                        passed=True,
                        status="published",
                        revision_reason="Asha appealed",
                    ),
                    HallTicketRow(
                        id=self.ticket,
                        organisation_id=org,
                        exam_cycle_id=self.cycle,
                        student_id=self.person,
                        status="withheld",
                        exam_paper_ids=[self.paper],
                        reason="dues of Asha unpaid",
                    ),
                    ExamDutyRow(
                        id=self.duty,
                        organisation_id=org,
                        exam_cycle_id=self.cycle,
                        staff_id=self.user,
                        duty_type="evaluation",
                        exam_paper_id=self.paper,
                        status="cancelled",
                        cancel_reason="Asha is ill",
                    ),
                    RegistrationRef(
                        organisation_id=org,
                        registration_id=uid(),
                        person_id=self.person,
                        course_offering_id=self.offering,
                        status="confirmed",
                    ),
                    AuditEntry(
                        organisation_id=org,
                        client_token=uid(),
                        action="candidate.override",
                        entity_type="candidate",
                        entity_id=self.candidate,
                        summary="Override for Asha",
                        before={"status": "ineligible"},
                        after={"status": "eligible"},
                        reason="medical leave of Asha",
                        occurred_at=NOW,
                    ),
                ]
            )
            db.commit()

    def snapshot(self) -> dict:
        return export_of(self.org, [self.person, self.user])


def export_of(org: str, ids: list[str]) -> dict:
    with organisation_scope(org), SessionLocal() as db:
        db.info["organisation_id"] = org
        return export(db, org, ids)


def erase_person(org: str, subject: Subject, **envelope) -> str:
    payload = {"organisation_id": org, "person_id": subject.person, "identity_user_id": subject.user, "erased_at": "x"}
    return deliver(org, PERSON_ERASED, payload, **envelope)


@pytest.fixture
def org() -> str:
    return uid()


def test_erasure_clears_personal_text_and_keeps_marks_and_results(org):
    a, b = Subject(org), Subject(org)
    before_b = b.snapshot()
    erase_person(org, a)
    after = a.snapshot()
    cand = after["examinations_candidate"][0]
    assert cand["override_reason"] is None
    assert cand["eligibility_status"] == "eligible" and cand["student_id"] == a.person
    assert cand["eligibility_reasons"] == [{"code": "manual_override"}]
    mark = after["examinations_mark_entry"][0]
    assert (
        mark["moderation_reason"] is None and mark["marks_obtained"] == "72.00" and mark["moderation_delta"] == "2.00"
    )
    res = after["examinations_result"][0]
    assert res["revision_reason"] is None and res["grade"] == "P" and res["weighted_percent"] == "74.00"
    ticket = after["examinations_hall_ticket"][0]
    assert ticket["reason"] is None and ticket["status"] == "withheld" and ticket["student_id"] == a.person
    assert after["examinations_exam_duty"][0]["cancel_reason"] is None
    assert after["examinations_person_account"] == []
    assert after["examinations_person_status"] == []  # the copy of student-information's status goes too
    audit = after["examinations_audit_entry"][0]
    assert audit["before"] is None and audit["after"] is None and audit["reason"] is None
    assert "Asha" not in audit["summary"] and audit["action"] == "candidate.override"
    assert "Asha" not in str(after)
    assert b.snapshot() == before_b


def test_user_erased_event_erases_the_same_person_through_the_account_link(org):
    a, b = Subject(org), Subject(org)
    before_b = b.snapshot()
    deliver(org, IDENTITY_USER_ERASED, {"user_id": a.user, "erased_at": "x"})
    after = a.snapshot()
    assert after["examinations_candidate"][0]["override_reason"] is None
    assert after["examinations_person_account"] == []
    assert after["examinations_person_status"] == []  # the copy of student-information's status goes too
    assert after["examinations_result"][0]["revision_reason"] is None
    assert b.snapshot() == before_b


def test_replay_and_a_second_event_change_nothing_more(org):
    a = Subject(org)
    event_id = uid()
    assert erase_person(org, a, event_id=event_id) == "applied"
    once = a.snapshot()
    assert erase_person(org, a, event_id=event_id) == "duplicate"
    assert erase_person(org, a) == "applied"
    deliver(org, IDENTITY_USER_ERASED, {"user_id": a.user, "erased_at": "x"})
    assert a.snapshot() == once
    with organisation_scope(org), SessionLocal() as db:
        db.info["organisation_id"] = org
        seen = db.scalars(select(ProcessedEvent).where(ProcessedEvent.event_id == event_id)).all()
        assert len(seen) == 1 and seen[0].name == PERSON_ERASED


def test_another_organisation_is_untouched_and_not_exported(org):
    other = uid()
    a, twin = Subject(org), Subject(other)
    twin_ids = [a.person, a.user]
    # the same ids, in another organisation, as a hostile or mistaken event would name them
    with organisation_scope(other), SessionLocal() as db:
        db.info["organisation_id"] = other
        db.add(
            CandidateRow(
                organisation_id=other,
                exam_cycle_id=uid(),
                exam_paper_id=uid(),
                course_offering_id=uid(),
                student_id=a.person,
                eligibility_status="eligible",
                eligibility_reasons=[],
                override_reason="other org text",
            )
        )
        db.commit()
    before_a, before_twin = a.snapshot(), twin.snapshot()
    deliver(
        other,
        PERSON_ERASED,
        {"organisation_id": other, "person_id": a.person, "identity_user_id": a.user, "erased_at": "x"},
    )
    assert a.snapshot() == before_a
    assert twin.snapshot() == before_twin
    mine = export_of(org, twin_ids)
    assert all(row["organisation_id"] == org for rows in mine.values() for row in rows)
    theirs = export_of(other, twin_ids)
    assert all(row["organisation_id"] == other for rows in theirs.values() for row in rows)
    assert [r["override_reason"] for r in theirs["examinations_candidate"]] == [None]


def test_export_holds_the_persons_rows_only(org):
    a, b = Subject(org), Subject(org)
    data = a.snapshot()
    assert set(data) == {t.name for t in TABLES} == set(PERSON_DATA["tables"])
    ids = {a.person, a.user}
    for table, column in {
        "examinations_candidate": "student_id",
        "examinations_result": "student_id",
        "examinations_hall_ticket": "student_id",
        "examinations_exam_duty": "staff_id",
        "examinations_registration_ref": "person_id",
        "examinations_person_account": "person_id",
        "examinations_person_status": "person_id",
    }.items():
        assert len(data[table]) == 1 and data[table][0][column] in ids, table
    assert data["examinations_mark_entry"][0]["candidate_id"] == a.candidate
    assert data["examinations_audit_entry"][0]["entity_id"] == a.candidate
    assert data["examinations_candidate"][0]["override_reason"] == "medical leave of Asha"
    assert data["examinations_grading_scheme"] == []
    assert b.person not in str(data) and b.candidate not in str(data)
    assert export_of(org, [uid()]) == {t.name: [] for t in TABLES}


@pytest.mark.parametrize("name", [IDENTITY_USER_ERASED, PERSON_ERASED])
def test_both_events_are_registered_and_reject_bad_ids(name, org):
    assert name in CONSUMERS
    with pytest.raises(ValueError):
        deliver(org, name, {"user_id": "nope", "person_id": "nope", "erased_at": "x"})
    assert deliver(None, name, {}) == "ignored"
