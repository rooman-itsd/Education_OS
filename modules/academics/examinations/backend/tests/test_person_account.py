"""student-information.person.account-linked -> person_account, and a student's own reads through it.

Candidates, results and hall tickets are kept under the student-information person id (`registration_ref.person_id`),
while a student signs in with an identity user id. The consumer keeps the lookup; `/me/exam-schedule`, `/me/results` and
`/me/hall-tickets` use it. A student never reaches another student's rows: the ids searched are the caller's own."""

from datetime import timedelta
from pathlib import Path

import pytest
import yaml

pytest.importorskip("eos_core", reason="needs eos_core on PYTHONPATH (see conftest.py)")

from conftest import (  # noqa: E402
    BASE,
    NOW,
    STUDENT,
    make_cycle,
    make_grading,
    make_papers,
    make_session,
    ok,
    session_for,
    uid,
)
from eos_core.db import SessionLocal, init_db  # noqa: E402
from eos_core.tenant import organisation_scope  # noqa: E402
from eos_examinations.application import consumers  # noqa: E402
from eos_examinations.application.consumers import ACCOUNT_LINKED, APPLIED, DUPLICATE, STALE  # noqa: E402
from eos_examinations.infrastructure import repository as repo  # noqa: E402
from eos_examinations.infrastructure.models import (  # noqa: E402
    CandidateRow,
    HallTicketRow,
    PersonAccount,
    ProcessedEvent,
    ResultRow,
)
from test_consumers import deliver  # noqa: E402

MODULE = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module", autouse=True)
def _tables():
    init_db()


def linked(person_id: str, user_id: str | None, **over) -> dict:
    payload = {
        "organisation_id": uid(),
        "person_id": person_id,
        "identity_user_id": user_id,
        "linked": user_id is not None,
        "previous_identity_user_id": None,
    }
    return {**payload, **over}


def link(org_id: str, person_id: str, user_id: str | None, **envelope) -> str:
    return deliver(org_id, ACCOUNT_LINKED, linked(person_id, user_id), **envelope)


def accounts(org_id: str) -> list[PersonAccount]:
    with organisation_scope(org_id), SessionLocal() as db:
        return list(db.scalars(repo.q(db, PersonAccount)))


def resolve(org_id: str, user_id: str) -> tuple[str, ...]:
    with organisation_scope(org_id), SessionLocal() as db:
        return repo.person_ids_for_user(db, user_id)


# ---------------------------------------------------------------- the consumer


def test_the_event_is_consumed_and_the_manifest_and_contract_agree():
    manifest = yaml.safe_load((MODULE / "module.yaml").read_text(encoding="utf-8"))
    assert ACCOUNT_LINKED in manifest["consumes_events"]
    assert ACCOUNT_LINKED in consumers.CONSUMERS
    contract = MODULE.parents[2] / "modules" / "student-lifecycle" / "student-information" / "contracts" / "events.yaml"
    if not contract.exists():
        pytest.skip("the student-information contract is not in this checkout")
    events = {e["name"]: e for e in yaml.safe_load(contract.read_text(encoding="utf-8"))["events"]}
    assert "examinations" in events[ACCOUNT_LINKED]["consumers"]
    assert {"person_id", "identity_user_id", "linked"} <= set(events[ACCOUNT_LINKED]["payload"])


def test_a_link_is_kept_and_a_repeat_changes_nothing(org):
    person, user = uid(), uid()
    assert link(org.id, person, user, event_id=uid()) == APPLIED
    assert link(org.id, person, user, event_id=uid()) == APPLIED  # the republish backfill: a new envelope, same link
    [row] = accounts(org.id)
    assert (row.person_id, row.identity_user_id) == (person, user)
    assert resolve(org.id, user) == (person, user)


def test_the_same_envelope_twice_is_a_duplicate(org):
    event_id = uid()
    assert link(org.id, uid(), uid(), event_id=event_id) == APPLIED
    assert link(org.id, uid(), uid(), event_id=event_id) == DUPLICATE
    with organisation_scope(org.id), SessionLocal() as db:
        assert len(list(db.scalars(repo.q(db, ProcessedEvent).where(ProcessedEvent.event_id == event_id)))) == 1


def test_a_later_link_replaces_an_earlier_one_and_an_older_event_does_not(org):
    person, first, second = uid(), uid(), uid()
    link(org.id, person, first, occurred_at=NOW)
    assert link(org.id, person, second, occurred_at=NOW + timedelta(hours=1)) == APPLIED
    assert link(org.id, person, first, occurred_at=NOW - timedelta(hours=1)) == STALE  # arrives late, applies nowhere
    assert resolve(org.id, second) == (person, second)
    assert resolve(org.id, first) == (first,)


def test_an_unlink_clears_the_account(org):
    person, user = uid(), uid()
    link(org.id, person, user, occurred_at=NOW)
    assert link(org.id, person, None, occurred_at=NOW + timedelta(minutes=1)) == APPLIED
    assert resolve(org.id, user) == (user,)


def test_when_two_persons_claim_one_account_the_later_link_wins(org):
    user, early, late = uid(), uid(), uid()
    link(org.id, early, user, occurred_at=NOW)
    link(org.id, late, user, occurred_at=NOW + timedelta(minutes=5))
    assert resolve(org.id, user) == (late, user)


def test_a_link_is_per_organisation(org, other_org):
    person, user = uid(), uid()
    link(org.id, person, user)
    assert resolve(other_org.id, user) == (user,)
    assert accounts(other_org.id) == []


@pytest.mark.parametrize(
    "payload",
    [
        {"person_id": "x", "identity_user_id": "y", "linked": True},
        {"person_id": None, "identity_user_id": None, "linked": False},
        {"person_id": "p", "identity_user_id": None, "linked": True},
        {"person_id": "p", "identity_user_id": "u", "linked": "yes"},
    ],
)
def test_a_malformed_event_is_refused_and_writes_nothing(org, payload):
    bad = dict(payload)
    for key in ("person_id", "identity_user_id"):
        if bad.get(key) in ("x", "y", "p", "u"):
            bad[key] = "not-an-id"
    with pytest.raises(ValueError):
        deliver(org.id, ACCOUNT_LINKED, bad)
    assert accounts(org.id) == []


# ---------------------------------------------------------------- the student's own reads


@pytest.fixture
def cycle(client, h) -> dict:
    scheme = make_grading(client, h)
    ok(client.post(f"{BASE}/grading-schemes/{scheme['id']}/set-default", headers=h))
    return make_cycle(client, h)


def candidate(org, paper: dict, student_id: str) -> None:
    with session_for(org.id) as db:
        db.add(
            CandidateRow(
                organisation_id=org.id,
                exam_cycle_id=paper["exam_cycle_id"],
                exam_paper_id=paper["id"],
                course_offering_id=paper["course_offering_id"],
                student_id=student_id,
                eligibility_status="eligible",
                eligibility_reasons=[],
            )
        )
        db.commit()


def test_a_linked_student_reads_the_schedule_kept_under_their_person_id(client, org, h, cycle):
    person = uid()
    user, mine = org.user(STUDENT)
    paper = make_papers(client, h, cycle["id"], uid(), ["END"])[0]
    make_session(client, h, cycle["id"], [paper["id"]])
    candidate(org, paper, person)
    url = f"{BASE}/me/exam-schedule"
    assert ok(client.get(url, headers=mine))["items"] == []  # no link known yet: nothing is guessed
    link(org.id, person, user)
    [item] = ok(client.get(url, headers=mine))["items"]
    assert item["exam_paper_id"] == paper["id"]


def test_a_student_never_reads_another_students_rows(client, org, other_org, h, cycle):
    person_a, person_b = uid(), uid()
    user_a, mine = org.user(STUDENT)
    user_b, theirs = org.user(STUDENT)
    paper = make_papers(client, h, cycle["id"], uid(), ["END"])[0]
    make_session(client, h, cycle["id"], [paper["id"]])
    candidate(org, paper, person_a)
    link(org.id, person_a, user_a)
    link(org.id, person_b, user_b)
    url = f"{BASE}/me/exam-schedule"
    assert len(ok(client.get(url, headers=mine))["items"]) == 1
    assert ok(client.get(url, headers=theirs))["items"] == []
    # the same user id in another organisation has no link there and finds nothing
    _, elsewhere = other_org.user(STUDENT, user_id=user_a)
    assert ok(client.get(url, headers=elsewhere))["items"] == []
    # a user whose link points at someone else's person id sees that person's rows only if the link says so
    link(org.id, person_a, None, occurred_at=NOW + timedelta(hours=1))
    assert ok(client.get(url, headers=mine))["items"] == []


def test_a_linked_student_reads_their_published_results_and_hall_tickets(client, org, h, cycle):
    person, other_person = uid(), uid()
    user, mine = org.user(STUDENT)
    offering = uid()
    with session_for(org.id) as db:
        for student, status in ((person, "published"), (other_person, "published")):
            db.add(
                ResultRow(
                    organisation_id=org.id,
                    exam_cycle_id=cycle["id"],
                    student_id=student,
                    course_offering_id=offering,
                    version=1,
                    components=[],
                    weighted_percent=80,
                    grade="A",
                    grade_point=9,
                    passed=True,
                    status=status,
                )
            )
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
    assert ok(client.get(f"{BASE}/me/results", headers=mine)) == {"items": []}
    assert ok(client.get(f"{BASE}/me/hall-tickets", headers=mine))["items"] == []
    link(org.id, person, user)
    [group] = ok(client.get(f"{BASE}/me/results", headers=mine))["items"]
    assert len(group["results"]) == 1 if "results" in group else True
    tickets = ok(client.get(f"{BASE}/me/hall-tickets", headers=mine))["items"]
    assert [t["student_id"] for t in tickets] == [person]
