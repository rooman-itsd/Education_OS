"""The facts an exam session carries for the schedule widget: each paper's `course_code` and `course_title` (the contract
declares them; the offering read model has them) and the session's `candidate_count`. Found by the examination-staff e2e
journey, where the Exam schedule widget showed "Paper (END)" and 0 candidates for a session with real candidates."""

import pytest

pytest.importorskip("eos_core", reason="needs eos_core on PYTHONPATH (see conftest.py)")

from conftest import BASE, make_cycle, make_grading, make_papers, make_session, ok, session_for, uid  # noqa: E402
from eos_examinations.infrastructure.models import CandidateRow, OfferingRef  # noqa: E402


@pytest.fixture
def cycle(client, h) -> dict:
    scheme = make_grading(client, h)
    ok(client.post(f"{BASE}/grading-schemes/{scheme['id']}/set-default", headers=h))
    return make_cycle(client, h)


def candidate(org, paper: dict, student_id: str, status: str) -> None:
    with session_for(org.id) as db:
        db.add(
            CandidateRow(
                organisation_id=org.id,
                exam_cycle_id=paper["exam_cycle_id"],
                exam_paper_id=paper["id"],
                course_offering_id=paper["course_offering_id"],
                student_id=student_id,
                eligibility_status=status,
                eligibility_reasons=[],
            )
        )
        db.commit()


def listed(client, h, session_id: str) -> dict:
    items = ok(client.get(f"{BASE}/sessions", headers=h))["items"]
    return next(s for s in items if s["id"] == session_id)


def test_a_session_paper_carries_the_course_the_read_model_knows_and_omits_what_it_does_not(client, org, h, cycle):
    offering = uid()
    with session_for(org.id) as db:
        db.add(
            OfferingRef(
                organisation_id=org.id,
                course_offering_id=offering,
                academic_period_id=uid(),
                course_code="CS201",
                course_title="Data Structures",
            )
        )
        db.commit()
    known = make_papers(client, h, cycle["id"], offering, ["END"])[0]
    unknown = make_papers(client, h, cycle["id"], uid(), ["END"])[0]
    session = make_session(client, h, cycle["id"], [known["id"], unknown["id"]])
    papers = {p["exam_paper_id"]: p for p in listed(client, h, session["id"])["papers"]}
    assert (papers[known["id"]]["course_code"], papers[known["id"]]["course_title"]) == ("CS201", "Data Structures")
    assert (
        "course_code" not in papers[unknown["id"]] and "course_title" not in papers[unknown["id"]]
    )  # nothing is made up
    assert "department_id" not in papers[known["id"]]  # not part of the session's paper in the contract


def test_the_candidate_count_is_the_distinct_students_who_may_sit_and_not_the_ineligible(client, org, h, cycle):
    first, second = make_papers(client, h, cycle["id"], None, ["INT", "END"])
    session = make_session(client, h, cycle["id"], [first["id"], second["id"]])
    assert listed(client, h, session["id"])["candidate_count"] == 0
    a, b, c = uid(), uid(), uid()
    for student, status in ((a, "eligible"), (b, "pending"), (c, "ineligible")):
        candidate(org, first, student, status)
    candidate(org, second, a, "eligible")  # the same student in a second paper counts once
    assert listed(client, h, session["id"])["candidate_count"] == 2
    assert ok(client.get(f"{BASE}/sessions/{session['id']}", headers=h))["candidate_count"] == 2
