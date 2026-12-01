"""FR-5 and approved direction H: scheduled classes are generated from a published timetable's slots (when it is published, on
request, and by the reconciliation job), in the organisation's IANA time zone, idempotently. The clock is frozen at
Tuesday 2026-11-03 09:00 UTC (conftest.py); the term runs to 2026-11-30, so Mondays fall on the 9th, 16th, 23rd and 30th."""

import uuid
from datetime import UTC, date, datetime

import pytest

pytest.importorskip("eos_core", reason="needs eos_core on PYTHONPATH (see conftest.py)")

from conftest import (  # noqa: E402
    ADMIN,
    BASE,
    FACULTY,
    active_term,
    audit_entries,
    deliver,
    make_class,
    make_timetable,
    ok,
    outbox,
    set_zone,
    slot,
)
from eos_core.db import SessionLocal  # noqa: E402
from eos_timetable_attendance.application import generation  # noqa: E402
from eos_timetable_attendance.infrastructure.models import (  # noqa: E402
    AssignmentRef,
    ScheduledClassRow,
    TimetableSlotRow,
)

CREATED = "timetable-attendance.scheduled-class.created"
FINISHED = "timetable-attendance.job.finished"


def err(response, status: int) -> dict:
    assert response.status_code == status, (response.status_code, response.text)
    return response.json()["detail"]


def classes_of(timetable_id: str) -> list[ScheduledClassRow]:
    with SessionLocal() as db:
        rows = db.query(ScheduledClassRow).filter(ScheduledClassRow.timetable_id == timetable_id).all()
        return sorted(rows, key=lambda r: r.starts_at)


def setup(client, org, *, zone="Asia/Kolkata", slots=1, **slot_over):
    """A published-ready timetable of an active term with `slots` Monday 09:00-10:00 slots (distinct sections)."""
    h = org.user(ADMIN)[1]
    ids = org.academic()
    active_term(org.id, ids["period"], starts_on="2026-07-01", ends_on="2026-11-30")
    if zone:
        set_zone(org.id, zone)
    timetable = make_timetable(client, h, ids["period"], slots=[slot(ids, **slot_over)] * slots if slots else [])
    return timetable, ids, h


def publish(client, h, timetable_id):
    return client.post(f"{BASE}/timetables/{timetable_id}/publish", headers=h)


def generate(client, h, timetable_id, **body):
    return client.post(f"{BASE}/timetables/{timetable_id}/generate-classes", json=body or None, headers=h)


def test_publishing_generates_the_classes_in_the_organisations_zone_and_says_how_many(client, org):
    timetable, ids, h = setup(client, org)
    ok(publish(client, h, timetable["id"]))
    rows = classes_of(timetable["id"])
    assert [r.class_date for r in rows] == [
        date(2026, 11, 9),
        date(2026, 11, 16),
        date(2026, 11, 23),
        date(2026, 11, 30),
    ]
    first = rows[0]
    # 09:00-10:00 on the wall clock in Asia/Kolkata (UTC+05:30) is 03:30-04:30 UTC
    assert (first.starts_at.replace(tzinfo=UTC), first.ends_at.replace(tzinfo=UTC)) == (
        datetime(2026, 11, 9, 3, 30, tzinfo=UTC),
        datetime(2026, 11, 9, 4, 30, tzinfo=UTC),
    )
    assert (first.slot_id, first.section_id, first.instructor_id, first.status) == (
        timetable_slot_id(timetable),
        ids["section"],
        ids["instructor"],
        "scheduled",
    )
    [event] = outbox("timetable-attendance.timetable.published", org.id)
    assert event["scheduled_class_count"] == 4
    assert len(outbox(CREATED, org.id)) == 4
    assert [e.action for e in audit_entries(org.id, timetable["id"]) if e.action == "timetable.classes_generated"]


def timetable_slot_id(timetable: dict) -> str:
    with SessionLocal() as db:
        return db.query(TimetableSlotRow).filter(TimetableSlotRow.timetable_id == timetable["id"]).one().id


def test_the_time_zone_decides_the_instants_and_a_zone_with_daylight_saving_follows_it(client, org):
    timetable, _, h = setup(client, org, zone="Europe/London")
    ok(publish(client, h, timetable["id"]))
    # Nov 9, 2026 is GMT (UTC+0), so 09:00 is 09:00 UTC; the same wall clock in summer would be 08:00 UTC
    assert classes_of(timetable["id"])[0].starts_at.replace(tzinfo=UTC) == datetime(2026, 11, 9, 9, 0, tzinfo=UTC)
    from datetime import time
    from zoneinfo import ZoneInfo

    from eos_timetable_attendance.domain import classes as cl
    from eos_timetable_attendance.domain import timetables as tt

    summer = tt.Slot(
        str(uuid.uuid4()), "monday", time(9), time(10), str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())
    )
    assert cl.occurrence_window(date(2026, 7, 6), summer, ZoneInfo("Europe/London"))[0] == datetime(
        2026, 7, 6, 8, 0, tzinfo=UTC
    )


def test_without_a_time_zone_publication_still_succeeds_and_no_class_is_guessed(client, org):
    timetable, _, h = setup(client, org, zone=None)
    published = ok(publish(client, h, timetable["id"]))
    assert published["status"] == "published" and classes_of(timetable["id"]) == []
    [event] = outbox("timetable-attendance.timetable.published", org.id)
    assert event["scheduled_class_count"] == 0
    body = err(generate(client, h, timetable["id"]), 409)
    assert body["code"] == "organisation_timezone_not_set" and "PATCH" in body["message"]
    assert classes_of(timetable["id"]) == []


def test_the_reconciliation_job_recovers_what_publication_missed_once_the_zone_is_set(client, org):
    timetable, _, h = setup(client, org, zone=None)
    ok(publish(client, h, timetable["id"]))
    assert run_job(org.id) == "applied"
    [finished] = outbox(FINISHED, org.id)
    assert finished["outcome"] == "failed" and "time zone" in finished["detail"]
    set_zone(org.id, "Asia/Kolkata")
    run_job(org.id)
    rows = classes_of(timetable["id"])
    # a bounded window: today (Nov 3) plus 14 days reaches the 9th and the 16th only
    assert [r.class_date for r in rows] == [date(2026, 11, 9), date(2026, 11, 16)]
    assert sorted(e["outcome"] for e in outbox(FINISHED, org.id)) == ["failed", "succeeded"]
    run_job(org.id)  # a second run creates nothing and changes nothing
    assert len(classes_of(timetable["id"])) == 2 and len(outbox(CREATED, org.id)) == 2


def run_job(org_id: str, **envelope) -> str:
    payload = {
        "run_id": str(uuid.uuid4()),
        "schedule_id": str(uuid.uuid4()),
        "job": generation.JOB_KEY,
        "scope": "organisation",
        "trigger": "schedule",
        "arguments": {},
        "missed_windows": 0,
    }
    return deliver(org_id, "scheduler.job.due", payload, **envelope)


def test_generation_is_idempotent_and_a_cancelled_class_does_not_come_back(client, org):
    timetable, _, h = setup(client, org)
    ok(publish(client, h, timetable["id"]))
    again = ok(generate(client, h, timetable["id"]))
    assert again == {"created": 0, "skipped_existing": 4, "skipped_unassignable": 0, "skipped_conflicting": 0}
    first = classes_of(timetable["id"])[0]
    ok(client.post(f"{BASE}/scheduled-classes/{first.id}/cancel", json={"reason": "holiday"}, headers=h))
    assert ok(generate(client, h, timetable["id"]))["created"] == 0
    assert len(classes_of(timetable["id"])) == 4 and len(outbox(CREATED, org.id)) == 4


def test_the_range_narrows_generation_and_a_bad_one_is_refused(client, org):
    timetable, _, h = setup(client, org)
    ok(publish(client, h, timetable["id"]))
    with SessionLocal() as db:  # start again from an empty set so the range is what decides
        for row in db.query(ScheduledClassRow).filter(ScheduledClassRow.timetable_id == timetable["id"]):
            db.delete(row)
        db.commit()
    assert ok(generate(client, h, timetable["id"], **{"from": "2026-11-16", "to": "2026-11-23"}))["created"] == 2
    assert [r.class_date for r in classes_of(timetable["id"])] == [date(2026, 11, 16), date(2026, 11, 23)]
    # outside the term nothing is made; a range that ends before it starts is a 400
    assert ok(generate(client, h, timetable["id"], **{"from": "2027-01-04", "to": "2027-01-18"}))["created"] == 0
    assert (
        err(generate(client, h, timetable["id"], **{"from": "2026-11-23", "to": "2026-11-16"}), 400)["code"]
        == "invalid_range"
    )
    assert err(generate(client, h, timetable["id"], **{"from": "yesterday"}), 400)["code"] == "invalid_date"
    assert err(generate(client, h, timetable["id"], extra=1), 400)


def test_only_a_published_timetable_generates_and_only_a_writer_may_ask(client, org):
    timetable, _, h = setup(client, org)
    assert err(generate(client, h, timetable["id"]), 409)["code"] == "timetable_not_published"
    ok(publish(client, h, timetable["id"]))
    faculty = org.user(FACULTY)[1]
    assert generate(client, faculty, timetable["id"]).status_code == 403
    assert generate(client, {}, timetable["id"]).status_code == 401
    assert generate(client, h, str(uuid.uuid4())).status_code == 404


def test_an_ended_assignment_is_skipped_and_counted_not_generated(client, org):
    timetable, ids, h = setup(client, org)
    ok(publish(client, h, timetable["id"]))
    with SessionLocal() as db:
        for row in db.query(ScheduledClassRow).filter(ScheduledClassRow.timetable_id == timetable["id"]):
            db.delete(row)
        ref = db.query(AssignmentRef).filter(AssignmentRef.instructor_assignment_id == ids["assignment"]).one()
        ref.status = "ended"
        db.commit()
    assert ok(generate(client, h, timetable["id"])) == {
        "created": 0,
        "skipped_existing": 0,
        "skipped_unassignable": 4,
        "skipped_conflicting": 0,
    }


def test_an_existing_class_that_clashes_is_skipped_and_the_rest_are_created(client, org):
    timetable, ids, h = setup(client, org)
    # a make-up class of the same section on Monday Nov 16, 09:30-10:30 IST (04:00-05:00 UTC), made before publication
    make_class(client, h, ids, "2026-11-16T04:00:00+00:00")
    summary = ok(publish(client, h, timetable["id"]))
    assert summary["status"] == "published"
    assert [r.class_date for r in classes_of(timetable["id"])] == [
        date(2026, 11, 9),
        date(2026, 11, 23),
        date(2026, 11, 30),
    ]
    result = ok(generate(client, h, timetable["id"]))
    assert (
        result["created"] == 0 and result["skipped_conflicting"] == 1
    )  # still clashing: reported again, retried later
    ok(client.post(f"{BASE}/scheduled-classes/{adhoc_id(org)}/cancel", json={"reason": "moved"}, headers=h))
    assert ok(generate(client, h, timetable["id"]))["created"] == 1  # the clash is gone: the slot's class is made


def adhoc_id(org) -> str:
    with SessionLocal() as db:
        return (
            db.query(ScheduledClassRow)
            .filter(ScheduledClassRow.organisation_id == org.id, ScheduledClassRow.slot_id.is_(None))
            .one()
            .id
        )


def test_one_organisations_generation_never_touches_another(client, org, other_org):
    timetable, _, h = setup(client, org)
    other, _, other_h = setup(client, other_org, zone="Asia/Dubai")
    ok(publish(client, h, timetable["id"]))
    assert classes_of(other["id"]) == []
    assert generate(client, other_h, timetable["id"]).status_code == 404  # not found in the other organisation
    ok(publish(client, other_h, other["id"]))
    # Dubai is UTC+4: 09:00 local is 05:00 UTC, not Kolkata's 03:30
    assert classes_of(other["id"])[0].starts_at.replace(tzinfo=UTC).hour == 5
    assert classes_of(timetable["id"])[0].starts_at.replace(tzinfo=UTC).hour == 3
