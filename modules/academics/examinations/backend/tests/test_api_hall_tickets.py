"""Hall tickets (FR-8): issueHallTickets, listHallTickets, withholdHallTicket, revokeHallTicket, listMyHallTickets and
getHallTicketReport, and the ticket status on `/me/exam-schedule`. Candidates are written through the model, as in the
other API tests; the clock is frozen at 2026-11-05 (conftest.py)."""

import pytest

pytest.importorskip("eos_core", reason="needs eos_core on PYTHONPATH (see conftest.py)")

from conftest import (  # noqa: E402
    BASE,
    FACULTY,
    HEAD,
    STUDENT,
    VIEWER,
    audit_entries,
    err,
    make_cycle,
    make_grading,
    make_papers,
    make_session,
    ok,
    outbox,
    session_for,
    set_row,
    uid,
)
from eos_examinations.infrastructure import repository as repo  # noqa: E402
from eos_examinations.infrastructure.models import CandidateRow, ExamCycleRow, HallTicketRow  # noqa: E402
from test_api_contract import SCHEMAS, check, operation  # noqa: E402


@pytest.fixture
def cycle(client, org, h) -> dict:
    scheme = make_grading(client, h)
    ok(client.post(f"{BASE}/grading-schemes/{scheme['id']}/set-default", headers=h))
    made = make_cycle(client, h)
    set_row(org.id, ExamCycleRow, made["id"], status="scheduled")
    return made


@pytest.fixture
def papers(client, h, cycle) -> list[dict]:
    """Two papers (INT, END) of one offering."""
    return make_papers(client, h, cycle["id"], None, ["INT", "END"])


def candidacy(org, paper: dict, student_id: str, status: str = "eligible") -> None:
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


def issue(client, h, cycle, student_ids=None, status=200):
    body = None if student_ids is None else {"student_ids": student_ids}
    return ok(client.post(f"{BASE}/exam-cycles/{cycle['id']}/hall-tickets", json=body, headers=h), status)


def tickets(client, h, **query) -> list[dict]:
    return ok(client.get(f"{BASE}/hall-tickets", params={"limit": 200, **query}, headers=h))["items"]


def one_ticket(client, h, student_id: str) -> dict:
    [ticket] = tickets(client, h, student_id=student_id)
    return ticket


# ---------------------------------------------------------------- issue


def test_issuing_gives_each_student_with_an_eligible_paper_a_ticket_listing_only_those_papers(
    client, org, h, cycle, papers
):
    both, one, none, pending = uid(), uid(), uid(), uid()
    int_paper, end_paper = papers
    candidacy(org, int_paper, both)
    candidacy(org, end_paper, both)
    candidacy(org, int_paper, one)
    candidacy(org, end_paper, one, "ineligible")
    candidacy(org, int_paper, none, "ineligible")
    candidacy(org, int_paper, pending, "pending")
    summary = issue(client, h, cycle)
    assert summary == {
        "exam_cycle_id": cycle["id"],
        "issued": 2,
        "skipped_no_eligible_paper": 1,
        "skipped_pending": 1,
    }
    first = one_ticket(client, h, both)
    assert (first["status"], sorted(first["exam_paper_ids"])) == ("issued", sorted([int_paper["id"], end_paper["id"]]))
    assert first["document_id"] is None and first["reason"] is None and first["issued_at"].startswith("2026-11-05")
    assert one_ticket(client, h, one)["exam_paper_ids"] == [int_paper["id"]]  # only the eligible paper
    assert tickets(client, h, student_id=none) == [] and tickets(client, h, student_id=pending) == []
    events = outbox("examinations.hall-ticket.issued", org.id)
    assert {e["student_id"] for e in events} == {both, one} and all("document_id" not in e for e in events)
    assert {e.action for e in audit_entries(org.id, first["id"])} == {"hall_ticket.issued"}


def test_issuing_again_issues_nothing_and_a_change_of_papers_is_announced_again(client, org, h, cycle, papers):
    student = uid()
    int_paper, end_paper = papers
    candidacy(org, int_paper, student)
    issue(client, h, cycle)
    assert issue(client, h, cycle)["issued"] == 0  # a repeat
    assert len(outbox("examinations.hall-ticket.issued", org.id)) == 1
    candidacy(org, end_paper, student)  # the student becomes eligible for a second paper
    assert issue(client, h, cycle)["issued"] == 1
    ticket = one_ticket(client, h, student)
    assert sorted(ticket["exam_paper_ids"]) == sorted([int_paper["id"], end_paper["id"]])
    assert len(tickets(client, h, student_id=student)) == 1  # the same ticket, updated
    assert len(outbox("examinations.hall-ticket.issued", org.id)) == 2


def test_named_students_are_issued_and_the_others_are_left(client, org, h, cycle, papers):
    a, b, stranger = uid(), uid(), uid()
    candidacy(org, papers[0], a)
    candidacy(org, papers[0], b)
    summary = issue(client, h, cycle, [a, stranger])
    assert (summary["issued"], summary["skipped_no_eligible_paper"]) == (1, 1)
    assert [t["student_id"] for t in tickets(client, h)] == [a]


def test_a_malformed_request_and_an_unknown_cycle(client, org, h, cycle):
    url = f"{BASE}/exam-cycles/{cycle['id']}/hall-tickets"
    err(client.post(url, json={"student_ids": "x"}, headers=h), 400, "invalid_student_ids")
    err(client.post(url, json={"student_ids": ["nope"]}, headers=h), 400, "invalid_id")
    err(client.post(url, json={"other": 1}, headers=h), 400, "unknown_field")
    err(client.post(f"{BASE}/exam-cycles/{uid()}/hall-tickets", headers=h), 404, "exam_cycle_not_found")
    err(client.post(f"{BASE}/exam-cycles/x/hall-tickets", headers=h), 400, "invalid_id")


def test_a_cycle_whose_results_are_published_issues_no_tickets(client, org, h, cycle, papers):
    candidacy(org, papers[0], uid())
    set_row(org.id, ExamCycleRow, cycle["id"], status="results_published")
    err(client.post(f"{BASE}/exam-cycles/{cycle['id']}/hall-tickets", headers=h), 409, "cycle_results_published")
    assert tickets(client, h) == []


# ---------------------------------------------------------------- withhold, revoke and issue again


def issued_ticket(client, org, h, cycle, papers) -> tuple[str, dict]:
    student = uid()
    candidacy(org, papers[0], student)
    issue(client, h, cycle)
    return student, one_ticket(client, h, student)


def test_withholding_needs_a_reason_keeps_the_ticket_and_issuing_again_releases_it(client, org, h, cycle, papers):
    student, ticket = issued_ticket(client, org, h, cycle, papers)
    url = f"{BASE}/hall-tickets/{ticket['id']}/withhold"
    for body in ({}, {"reason": ""}, {"reason": "x" * 501}, {"reason": "x", "other": 1}):
        assert client.post(url, json=body, headers=h).status_code == 400, body
    withheld = ok(client.post(url, json={"reason": "pending dues"}, headers=h))
    assert (withheld["id"], withheld["status"], withheld["reason"]) == (ticket["id"], "withheld", "pending dues")
    [event] = outbox("examinations.hall-ticket.withheld", org.id)
    assert (event["student_id"], event["reason"], event["withheld_at"][:10]) == (student, "pending dues", "2026-11-05")
    again = ok(client.post(url, json={"reason": "something else"}, headers=h))
    assert (
        again["reason"] == "pending dues" and len(outbox("examinations.hall-ticket.withheld", org.id)) == 1
    )  # a repeat
    assert issue(client, h, cycle)["issued"] == 1  # issuing again re-issues the withheld ticket
    released = one_ticket(client, h, student)
    assert (released["id"], released["status"], released["reason"]) == (ticket["id"], "issued", None)
    assert [a.action for a in audit_entries(org.id, ticket["id"]) if a.reason] == ["hall_ticket.withheld"]


def test_revoking_is_final_and_issuing_again_makes_a_new_ticket(client, org, h, cycle, papers):
    student, ticket = issued_ticket(client, org, h, cycle, papers)
    url = f"{BASE}/hall-tickets/{ticket['id']}/revoke"
    err(client.post(url, json={}, headers=h), 400, "invalid_text")
    revoked = ok(client.post(url, json={"reason": "impersonation"}, headers=h))
    assert (revoked["status"], revoked["reason"]) == ("revoked", "impersonation")
    assert ok(client.post(url, json={"reason": "again"}, headers=h))["reason"] == "impersonation"  # a repeat
    assert len(outbox("examinations.hall-ticket.revoked", org.id)) == 1
    err(
        client.post(f"{BASE}/hall-tickets/{ticket['id']}/withhold", json={"reason": "x"}, headers=h),
        409,
        "invalid_status_transition",
    )
    assert issue(client, h, cycle)["issued"] == 1
    all_of_them = tickets(client, h, student_id=student)
    assert sorted(t["status"] for t in all_of_them) == ["issued", "revoked"]
    assert len({t["id"] for t in all_of_them}) == 2 and ticket["id"] in {t["id"] for t in all_of_them}


def test_a_withheld_ticket_can_be_revoked(client, org, h, cycle, papers):
    _, ticket = issued_ticket(client, org, h, cycle, papers)
    ok(client.post(f"{BASE}/hall-tickets/{ticket['id']}/withhold", json={"reason": "dues"}, headers=h))
    assert (
        ok(client.post(f"{BASE}/hall-tickets/{ticket['id']}/revoke", json={"reason": "fraud"}, headers=h))["status"]
        == "revoked"
    )


def test_a_published_cycle_changes_no_ticket_and_an_unknown_ticket_is_404(client, org, h, cycle, papers):
    _, ticket = issued_ticket(client, org, h, cycle, papers)
    set_row(org.id, ExamCycleRow, cycle["id"], status="results_published")
    for action in ("withhold", "revoke"):
        err(
            client.post(f"{BASE}/hall-tickets/{ticket['id']}/{action}", json={"reason": "x"}, headers=h),
            409,
            "cycle_results_published",
        )
        err(
            client.post(f"{BASE}/hall-tickets/{uid()}/{action}", json={"reason": "x"}, headers=h),
            404,
            "hall_ticket_not_found",
        )
        err(client.post(f"{BASE}/hall-tickets/x/{action}", json={"reason": "x"}, headers=h), 400, "invalid_id")
    assert one_ticket(client, h, ticket["student_id"])["status"] == "issued"


# ---------------------------------------------------------------- reads


def test_listing_filters_pages_and_is_for_the_staff_only(client, org, other_org, h, cycle, papers):
    a, b = uid(), uid()
    candidacy(org, papers[0], a)
    candidacy(org, papers[0], b)
    issue(client, h, cycle)
    ticket = one_ticket(client, h, a)
    ok(client.post(f"{BASE}/hall-tickets/{ticket['id']}/withhold", json={"reason": "dues"}, headers=h))
    assert len(tickets(client, h)) == 2
    assert [t["student_id"] for t in tickets(client, h, status="withheld")] == [a]
    assert len(tickets(client, h, exam_cycle_id=cycle["id"])) == 2 and tickets(client, h, exam_cycle_id=uid()) == []
    page = ok(client.get(f"{BASE}/hall-tickets", params={"limit": 1, "offset": 1}, headers=h))
    assert len(page["items"]) == 1 and page["total"] == 2
    for query in ({"status": "lost"}, {"student_id": "x"}, {"exam_cycle_id": "x"}):
        assert client.get(f"{BASE}/hall-tickets", params=query, headers=h).status_code == 400, query
    assert client.get(f"{BASE}/hall-tickets").status_code == 401
    for role in (HEAD, FACULTY, STUDENT, VIEWER):
        _, headers = org.user(role)
        assert client.get(f"{BASE}/hall-tickets", headers=headers).status_code == 403, role
    assert tickets(client, other_org.controller()) == []


def test_a_student_reads_only_their_own_tickets(client, org, other_org, h, cycle, papers):
    mine, other = uid(), uid()
    candidacy(org, papers[0], mine)
    candidacy(org, papers[0], other)
    issue(client, h, cycle)
    _, student = org.user(STUDENT, user_id=mine)
    items = ok(client.get(f"{BASE}/me/hall-tickets", headers=student))["items"]
    assert [(t["student_id"], t["status"]) for t in items] == [(mine, "issued")]
    assert ok(client.get(f"{BASE}/me/hall-tickets", params={"exam_cycle_id": uid()}, headers=student)) == {"items": []}
    assert client.get(f"{BASE}/me/hall-tickets", params={"exam_cycle_id": "x"}, headers=student).status_code == 400
    _, elsewhere = other_org.user(STUDENT, user_id=mine)  # the same user id in another organisation
    assert ok(client.get(f"{BASE}/me/hall-tickets", headers=elsewhere)) == {"items": []}
    ticket = one_ticket(client, h, mine)
    ok(client.post(f"{BASE}/hall-tickets/{ticket['id']}/revoke", json={"reason": "x"}, headers=h))
    assert [t["status"] for t in ok(client.get(f"{BASE}/me/hall-tickets", headers=student))["items"]] == ["revoked"]
    for role in (FACULTY, HEAD):
        _, headers = org.user(role)
        assert client.get(f"{BASE}/me/hall-tickets", headers=headers).status_code == 403
    assert client.get(f"{BASE}/me/hall-tickets").status_code == 401


def test_the_report_counts_eligible_issued_withheld_revoked_and_not_issued(client, org, h, cycle, papers):
    students = [uid() for _ in range(5)]
    for s in students:
        candidacy(org, papers[0], s)
    candidacy(org, papers[1], uid(), "ineligible")  # not counted: no eligible paper
    issue(client, h, cycle, students[:4])  # the fifth is not issued
    by = {s: one_ticket(client, h, s) for s in students[:4]}
    ok(client.post(f"{BASE}/hall-tickets/{by[students[1]]['id']}/withhold", json={"reason": "pending dues"}, headers=h))
    ok(client.post(f"{BASE}/hall-tickets/{by[students[2]]['id']}/withhold", json={"reason": "pending dues"}, headers=h))
    ok(client.post(f"{BASE}/hall-tickets/{by[students[3]]['id']}/revoke", json={"reason": "fraud"}, headers=h))
    report = ok(client.get(f"{BASE}/reports/hall-tickets", headers=h))
    check(report, SCHEMAS["HallTicketReport"])
    [item] = [i for i in report["items"] if i["exam_cycle_id"] == cycle["id"]]
    assert item["exam_cycle_name"] == cycle["name"]
    assert (item["eligible_students"], item["issued"], item["withheld"], item["revoked"], item["not_issued"]) == (
        5,
        1,
        2,
        1,
        2,
    )
    assert item["withheld_reasons"] == [{"reason": "pending dues", "count": 2}]


def test_the_report_defaults_to_active_cycles_and_takes_a_named_one(client, org, h, cycle):
    set_row(org.id, ExamCycleRow, cycle["id"], status="in_progress")
    assert cycle["id"] in {
        i["exam_cycle_id"] for i in ok(client.get(f"{BASE}/reports/hall-tickets", headers=h))["items"]
    }
    set_row(org.id, ExamCycleRow, cycle["id"], status="evaluation")
    assert ok(client.get(f"{BASE}/reports/hall-tickets", headers=h)) == {"items": []}
    named = ok(client.get(f"{BASE}/reports/hall-tickets", params={"exam_cycle_id": cycle["id"]}, headers=h))
    assert [i["exam_cycle_id"] for i in named["items"]] == [cycle["id"]]
    assert named["items"][0]["eligible_students"] == 0
    assert client.get(f"{BASE}/reports/hall-tickets", params={"exam_cycle_id": "x"}, headers=h).status_code == 400
    assert client.get(f"{BASE}/reports/hall-tickets").status_code == 401
    for role in (HEAD, FACULTY, STUDENT):
        _, headers = org.user(role)
        assert client.get(f"{BASE}/reports/hall-tickets", headers=headers).status_code == 403, role


def test_the_exam_schedule_shows_the_status_of_the_ticket_that_lists_the_paper(client, org, h, cycle, papers):
    student = uid()
    candidacy(org, papers[0], student)
    candidacy(org, papers[1], student, "pending")
    make_session(client, h, cycle["id"], [papers[0]["id"]])
    make_session(
        client,
        h,
        cycle["id"],
        [papers[1]["id"]],
        starts_at="2026-11-27T09:00:00+00:00",
        ends_at="2026-11-27T12:00:00+00:00",
    )
    _, mine = org.user(STUDENT, user_id=student)
    assert [i["hall_ticket_status"] for i in ok(client.get(f"{BASE}/me/exam-schedule", headers=mine))["items"]] == [
        None,
        None,
    ]
    issue(client, h, cycle)  # the ticket lists the eligible paper only
    by_paper = {
        i["exam_paper_id"]: i["hall_ticket_status"]
        for i in ok(client.get(f"{BASE}/me/exam-schedule", headers=mine))["items"]
    }
    assert by_paper == {papers[0]["id"]: "issued", papers[1]["id"]: None}
    ticket = one_ticket(client, h, student)
    ok(client.post(f"{BASE}/hall-tickets/{ticket['id']}/withhold", json={"reason": "dues"}, headers=h))
    assert ok(client.get(f"{BASE}/me/exam-schedule", headers=mine))["items"][0]["hall_ticket_status"] == "withheld"
    ok(client.post(f"{BASE}/hall-tickets/{ticket['id']}/revoke", json={"reason": "x"}, headers=h))
    assert ok(client.get(f"{BASE}/me/exam-schedule", headers=mine))["items"][0]["hall_ticket_status"] == "revoked"
    issue(client, h, cycle)  # a new ticket: the current one wins over the revoked one
    assert ok(client.get(f"{BASE}/me/exam-schedule", headers=mine))["items"][0]["hall_ticket_status"] == "issued"


def test_only_one_current_ticket_per_student_and_cycle_exists(client, org, h, cycle, papers):
    from sqlalchemy.exc import IntegrityError

    student, ticket = issued_ticket(client, org, h, cycle, papers)
    with session_for(org.id) as db, pytest.raises(IntegrityError):
        db.add(
            HallTicketRow(
                organisation_id=org.id,
                exam_cycle_id=cycle["id"],
                student_id=student,
                status="issued",
                exam_paper_ids=[],
            )
        )
        db.commit()
    with session_for(org.id) as db:  # a revoked ticket does not count
        db.add(
            HallTicketRow(
                organisation_id=org.id,
                exam_cycle_id=cycle["id"],
                student_id=student,
                status="revoked",
                exam_paper_ids=[],
            )
        )
        db.commit()
        assert len(list(db.scalars(repo.q(db, HallTicketRow).where(HallTicketRow.student_id == student)))) == 2


def test_the_bodies_match_the_contract(client, org, h, cycle, papers):
    student, ticket = issued_ticket(client, org, h, cycle, papers)
    check(ticket, SCHEMAS["HallTicket"])
    check(issue(client, h, cycle), SCHEMAS["IssueHallTicketsResult"])
    withheld = client.post(f"{BASE}/hall-tickets/{ticket['id']}/withhold", json={"reason": "dues"}, headers=h)
    check(withheld.json(), SCHEMAS["HallTicket"])
    for call, status, operation_id in (
        (client.post(f"{BASE}/hall-tickets/{uid()}/revoke", json={"reason": "x"}, headers=h), 404, "revokeHallTicket"),
        (client.post(f"{BASE}/hall-tickets/{ticket['id']}/revoke", json={}, headers=h), 400, "revokeHallTicket"),
        (client.post(f"{BASE}/hall-tickets/{ticket['id']}/withhold", json={}, headers=h), 400, "withholdHallTicket"),
        (client.post(f"{BASE}/exam-cycles/{uid()}/hall-tickets", headers=h), 404, "issueHallTickets"),
    ):
        assert call.status_code == status, (operation_id, call.text)
        check(call.json()["detail"], SCHEMAS["ErrorResponse"])
        assert str(status) in operation(operation_id)["responses"], (operation_id, status)
    revoked = client.post(f"{BASE}/hall-tickets/{ticket['id']}/revoke", json={"reason": "x"}, headers=h)
    conflict = client.post(f"{BASE}/hall-tickets/{ticket['id']}/withhold", json={"reason": "x"}, headers=h)
    assert revoked.status_code == 200 and conflict.status_code == 409
    check(conflict.json()["detail"], SCHEMAS["ErrorResponse"])
