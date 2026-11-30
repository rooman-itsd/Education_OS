"""The faculty-assignment consumers (`created` and `ended`, kept as `assignment_ref`): the stored instructor, repeats,
an ending that arrives before its creation, a whole-offering assignment, organisation isolation and malformed events.
`faculty_id` is stored as `instructor_id`: the mapping of decision D15, not yet confirmed (docs/reviewer-decisions.md
section B)."""

from datetime import timedelta

import pytest

pytest.importorskip("eos_core", reason="needs eos_core on PYTHONPATH (see conftest.py)")

from conftest import NOW, deliver  # noqa: E402
from eos_core.db import SessionLocal, init_db, new_id  # noqa: E402
from eos_core.tenant import organisation_scope  # noqa: E402
from eos_timetable_attendance.application.consumers import (  # noqa: E402
    APPLIED,
    ASSIGNMENT_CREATED,
    ASSIGNMENT_ENDED,
    DUPLICATE,
    IGNORED,
)
from eos_timetable_attendance.infrastructure import repository as repo  # noqa: E402
from eos_timetable_attendance.infrastructure.models import AssignmentRef, ProcessedEvent  # noqa: E402


@pytest.fixture(scope="module", autouse=True)
def _tables():
    init_db()


def created(assignment_id=None, **over) -> dict:
    payload = {
        "instructor_assignment_id": assignment_id or new_id(),
        "course_offering_id": new_id(),
        "section_id": new_id(),
        "faculty_id": new_id(),
        "role": "lecturer",
        "contact_hours": 3,
    }
    return {**payload, **over}


def ended(of: dict, **over) -> dict:
    payload = {
        "instructor_assignment_id": of["instructor_assignment_id"],
        "course_offering_id": of["course_offering_id"],
        "section_id": of["section_id"],
        "faculty_id": of["faculty_id"],
        "ended_at": "2026-11-20T08:00:00+00:00",
    }
    return {**payload, **over}


def rows(org_id: str) -> list[AssignmentRef]:
    with organisation_scope(org_id), SessionLocal() as db:
        return list(db.scalars(repo.q(db, AssignmentRef)))


def row_of(org_id: str, assignment_id: str) -> AssignmentRef:
    [row] = [r for r in rows(org_id) if r.instructor_assignment_id == assignment_id]
    return row


def test_a_creation_keeps_the_assignment_with_the_faculty_id_as_the_instructor(org):
    p = created()
    assert deliver(org.id, ASSIGNMENT_CREATED, p) == APPLIED
    row = row_of(org.id, p["instructor_assignment_id"])
    assert (row.course_offering_id, row.section_id, row.instructor_id, row.status) == (
        p["course_offering_id"],
        p["section_id"],
        p["faculty_id"],
        "active",
    )


def test_an_assignment_to_a_whole_offering_has_no_section(org):
    p = created(section_id=None)
    assert deliver(org.id, ASSIGNMENT_CREATED, p) == APPLIED
    assert row_of(org.id, p["instructor_assignment_id"]).section_id is None


def test_the_same_envelope_twice_applies_once_and_a_second_creation_changes_nothing(org):
    p = created()
    envelope = new_id()
    assert deliver(org.id, ASSIGNMENT_CREATED, p, event_id=envelope) == APPLIED
    assert deliver(org.id, ASSIGNMENT_CREATED, p, event_id=envelope) == DUPLICATE
    assert deliver(org.id, ASSIGNMENT_CREATED, p) == IGNORED  # a republish under a new envelope id
    assert len(rows(org.id)) == 1


def test_an_ending_is_kept_and_is_final(org):
    p = created()
    deliver(org.id, ASSIGNMENT_CREATED, p)
    assert deliver(org.id, ASSIGNMENT_ENDED, ended(p)) == APPLIED
    assert row_of(org.id, p["instructor_assignment_id"]).status == "ended"
    assert deliver(org.id, ASSIGNMENT_ENDED, ended(p)) == IGNORED
    assert deliver(org.id, ASSIGNMENT_CREATED, p, occurred_at=NOW + timedelta(days=1)) == IGNORED
    assert row_of(org.id, p["instructor_assignment_id"]).status == "ended"  # delivery is unordered: never reactivated


def test_an_ending_that_arrives_first_creates_the_row_and_the_creation_does_not_undo_it(org):
    p = created()
    assert deliver(org.id, ASSIGNMENT_ENDED, ended(p)) == APPLIED
    row = row_of(org.id, p["instructor_assignment_id"])
    assert (row.status, row.instructor_id) == ("ended", p["faculty_id"])
    assert deliver(org.id, ASSIGNMENT_CREATED, p, occurred_at=NOW - timedelta(days=1)) == IGNORED
    assert row_of(org.id, p["instructor_assignment_id"]).status == "ended"


def test_each_assignment_and_each_organisation_has_its_own_row(org, other_org):
    a, b = created(), created()
    deliver(org.id, ASSIGNMENT_CREATED, a)
    deliver(org.id, ASSIGNMENT_CREATED, b)
    deliver(other_org.id, ASSIGNMENT_CREATED, a)  # the same assignment id in another organisation
    assert len(rows(org.id)) == 2 and len(rows(other_org.id)) == 1
    deliver(org.id, ASSIGNMENT_ENDED, ended(a))
    assert row_of(other_org.id, a["instructor_assignment_id"]).status == "active"


def test_an_event_naming_another_offering_or_instructor_than_the_row_is_refused(org):
    p = created()
    deliver(org.id, ASSIGNMENT_CREATED, p)
    for change in ({"course_offering_id": new_id()}, {"faculty_id": new_id()}, {"section_id": new_id()}):
        with pytest.raises(ValueError, match="names one offering"):
            deliver(org.id, ASSIGNMENT_ENDED, ended(p, **change))
    assert row_of(org.id, p["instructor_assignment_id"]).status == "active"


@pytest.mark.parametrize(
    "change",
    [
        {"instructor_assignment_id": None},
        {"course_offering_id": "not-a-uuid"},
        {"faculty_id": None},
        {"section_id": "x"},
    ],
)
def test_a_malformed_creation_is_refused_and_writes_nothing(org, change):
    p = {k: v for k, v in {**created(), **change}.items() if v is not None}
    with pytest.raises(ValueError):
        deliver(org.id, ASSIGNMENT_CREATED, p)
    assert rows(org.id) == []
    with organisation_scope(org.id), SessionLocal() as db:  # the marker rolled back with the row
        assert list(db.scalars(repo.q(db, ProcessedEvent))) == []


def test_a_malformed_ending_is_refused_and_writes_nothing(org):
    p = created()
    with pytest.raises(ValueError):
        deliver(org.id, ASSIGNMENT_ENDED, ended(p, ended_at="yesterday"))
    assert rows(org.id) == []
