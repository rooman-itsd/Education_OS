"""Approved direction I: a class that overlaps another class of its section, its instructor or its room is refused with 409
`class_conflict`; classes that merely share a day, are back to back, are cancelled, or belong to other sections, instructors and
rooms are never refused for it. Tested as a domain rule and through the API (creating and rescheduling)."""

import uuid
from datetime import UTC, datetime

import pytest

pytest.importorskip("eos_core", reason="needs eos_core on PYTHONPATH (see conftest.py)")

from conftest import ADMIN, BASE, active_term, make_class, ok  # noqa: E402
from eos_timetable_attendance.domain import class_conflicts as cc  # noqa: E402


def at(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 11, 9, hour, minute, tzinfo=UTC)


def occupant(**over) -> cc.Occupant:
    base = {
        "id": str(uuid.uuid4()),
        "section_id": "sec-1",
        "instructor_id": "ins-1",
        "location_label": "Room 1",
        "starts_at": at(9),
        "ends_at": at(10),
        "status": "scheduled",
    }
    return cc.Occupant(**{**base, **over})


def window(**over) -> cc.Window:
    base = {
        "section_id": "sec-1",
        "instructor_id": "ins-1",
        "location_label": "Room 1",
        "starts_at": at(9, 30),
        "ends_at": at(10, 30),
    }
    return cc.Window(**{**base, **over})


def test_an_overlap_that_shares_a_section_an_instructor_or_a_room_clashes_once_per_thing_shared():
    other = occupant()
    assert [c.kind for c in cc.find(window(), [other])] == ["section", "instructor", "room"]
    assert [c.kind for c in cc.find(window(location_label=None), [other])] == ["section", "instructor"]
    assert [c.kind for c in cc.find(window(section_id="x", instructor_id="y"), [other])] == ["room"]


def test_two_spellings_of_one_room_are_the_same_room_and_other_rooms_are_not():
    assert cc.find(window(section_id="x", instructor_id="y", location_label="  room   1 "), [occupant()])
    assert not cc.find(window(section_id="x", instructor_id="y", location_label="Room 2"), [occupant()])


def test_back_to_back_cancelled_and_unrelated_classes_do_not_clash():
    assert not cc.find(window(starts_at=at(10), ends_at=at(11)), [occupant()])  # the next one starts as this ends
    assert not cc.find(window(starts_at=at(8), ends_at=at(9)), [occupant()])
    assert not cc.find(window(), [occupant(status="cancelled")])
    assert not cc.find(window(section_id="x", instructor_id="y", location_label="Hall"), [occupant()])
    assert cc.find(window(), [occupant(status="completed")])  # a class already held still occupied its time


def test_the_answer_is_ordered_and_stable():
    early, late = occupant(starts_at=at(8), ends_at=at(9, 45)), occupant()
    found = cc.find(window(starts_at=at(9, 15)), [late, early])
    assert [c.scheduled_class_id for c in found][:3] == [early.id] * 3  # earliest class first, then by kind


def classroom(org):
    ids = org.academic()
    active_term(org.id, ids["period"], starts_on="2026-07-01", ends_on="2026-11-30")
    return ids, org.user(ADMIN)[1]


def conflict(response) -> dict:
    assert response.status_code == 409, (response.status_code, response.text)
    detail = response.json()["detail"]
    assert detail["code"] == "class_conflict"
    return detail


def post(client, h, ids, starts, ends, **over):
    return client.post(
        f"{BASE}/scheduled-classes",
        json={
            "course_offering_id": ids["offering"],
            "section_id": ids["section"],
            "instructor_assignment_id": ids["assignment"],
            "starts_at": starts,
            "ends_at": ends,
            **over,
        },
        headers=h,
    )


def test_a_class_of_the_same_section_at_an_overlapping_time_is_refused_and_lists_the_clash(client, org):
    ids, h = classroom(org)
    first = make_class(client, h, ids, "2026-11-09T09:00:00+00:00")
    detail = conflict(post(client, h, ids, "2026-11-09T09:30:00+00:00", "2026-11-09T10:30:00+00:00"))
    items = (detail.get("details") or detail)["conflicts"]
    assert {i["scheduled_class_id"] for i in items} == {first["id"]}  # one class, named once per thing shared
    assert {i["kind"] for i in items} == {"section", "instructor"}


def test_back_to_back_classes_of_one_section_are_fine(client, org):
    ids, h = classroom(org)
    make_class(client, h, ids, "2026-11-09T09:00:00+00:00")
    ok(post(client, h, ids, "2026-11-09T10:00:00+00:00", "2026-11-09T11:00:00+00:00"), 201)


def test_another_section_with_another_instructor_and_room_at_the_same_time_is_not_refused(client, org):
    ids, h = classroom(org)
    other = org.academic(period_id=ids["period"])
    make_class(client, h, ids, "2026-11-09T09:00:00+00:00", location_label="Room 1")
    ok(post(client, h, other, "2026-11-09T09:00:00+00:00", "2026-11-09T10:00:00+00:00", location_label="Room 2"), 201)


def test_the_same_instructor_in_two_places_at_once_is_refused(client, org):
    ids, h = classroom(org)
    same_teacher = org.academic(period_id=ids["period"], instructor_id=ids["instructor"])
    make_class(client, h, ids, "2026-11-09T09:00:00+00:00")
    detail = conflict(post(client, h, same_teacher, "2026-11-09T09:15:00+00:00", "2026-11-09T09:45:00+00:00"))
    kinds = {c["kind"] for c in (detail.get("details") or detail)["conflicts"]}
    assert kinds == {"instructor"}


def test_two_classes_in_one_room_at_once_are_refused_whatever_the_spacing_of_the_label(client, org):
    ids, h = classroom(org)
    other = org.academic(period_id=ids["period"])
    make_class(client, h, ids, "2026-11-09T09:00:00+00:00", location_label="Lab 3")
    detail = conflict(
        post(client, h, other, "2026-11-09T09:00:00+00:00", "2026-11-09T10:00:00+00:00", location_label=" lab  3")
    )
    assert {c["kind"] for c in (detail.get("details") or detail)["conflicts"]} == {"room"}


def test_a_cancelled_class_frees_its_time(client, org):
    ids, h = classroom(org)
    first = make_class(client, h, ids, "2026-11-09T09:00:00+00:00")
    ok(client.post(f"{BASE}/scheduled-classes/{first['id']}/cancel", json={"reason": "holiday"}, headers=h))
    ok(post(client, h, ids, "2026-11-09T09:00:00+00:00", "2026-11-09T10:00:00+00:00"), 201)


def test_rescheduling_into_a_clash_is_refused_and_changes_nothing_and_a_harmless_move_is_not(client, org):
    ids, h = classroom(org)
    make_class(client, h, ids, "2026-11-09T09:00:00+00:00")
    later = make_class(client, h, ids, "2026-11-09T11:00:00+00:00")
    blocked = client.patch(
        f"{BASE}/scheduled-classes/{later['id']}",
        json={"starts_at": "2026-11-09T09:30:00+00:00", "ends_at": "2026-11-09T10:30:00+00:00"},
        headers=h,
    )
    conflict(blocked)
    assert ok(client.get(f"{BASE}/scheduled-classes/{later['id']}", headers=h))["starts_at"].startswith(
        "2026-11-09T11:00"
    )
    moved = client.patch(
        f"{BASE}/scheduled-classes/{later['id']}",
        json={"starts_at": "2026-11-09T12:00:00+00:00", "ends_at": "2026-11-09T13:00:00+00:00"},
        headers=h,
    )
    assert moved.status_code == 200, moved.text
    # a change that moves nothing in time or room is never checked against itself
    same = client.patch(f"{BASE}/scheduled-classes/{later['id']}", json={"reason": "no change"}, headers=h)
    assert same.status_code == 200, same.text
