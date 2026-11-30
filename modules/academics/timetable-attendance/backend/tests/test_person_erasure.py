"""Per-person erasure and export (DPDP, ADR-0009): identity.user.erased and student-information.person.erased."""

import types
import uuid

import pytest

pytest.importorskip("eos_core", reason="needs eos_core on PYTHONPATH (see conftest.py)")

from conftest import BASE, NOW, Classroom, Org, allocate, audit_entries, deliver, ok  # noqa: E402
from eos_core.db import SessionLocal, init_db, new_id, utcnow  # noqa: E402
from eos_core.tenant import organisation_scope  # noqa: E402
from eos_timetable_attendance import personal_data  # noqa: E402
from eos_timetable_attendance.application.consumers import (  # noqa: E402
    ACCOUNT_LINKED,
    CONSUMERS,
    PERSON_ERASED,
    REGISTRATION_CONFIRMED,
    USER_ERASED,
)
from eos_timetable_attendance.infrastructure.models import (  # noqa: E402
    TABLES,
    AttendanceRecordChangeRow,
    AttendanceRecordRow,
    PersonAccount,
    ProcessedEvent,
    RegistrationRef,
    SectionMember,
)
from sqlalchemy import select  # noqa: E402


@pytest.fixture(scope="module", autouse=True)
def _tables():
    init_db()


def uid() -> str:
    return str(uuid.uuid4())


def event(name, org, payload, event_id=None):
    return types.SimpleNamespace(
        id=event_id or new_id(),
        name=name,
        organisation_id=org,
        payload=payload,
        occurred_at=utcnow(),
        version=1,
        actor=None,
    )


def run(name, org, payload, event_id=None):
    with organisation_scope(org), SessionLocal() as db:
        db.info["organisation_id"] = org
        out = CONSUMERS[name](db, event(name, org, payload, event_id))
        db.commit()
    return out


def snapshot(org, ids):
    """Every row of the persons `ids` in one organisation, as the export shows them."""
    with organisation_scope(org), SessionLocal() as db:
        db.info["organisation_id"] = org
        return personal_data.export(db, org, ids)


def export(org, ids):
    return snapshot(org, ids)


class World:
    """Two students of one classroom: a person with a sign-in account (person id P, user id U) and another."""

    def __init__(self, client, org: Org):
        self.room = Classroom(client, org, students=0)
        self.org = org.id
        self.person, self.user, self.other = uid(), uid(), uid()
        section = self.room.ids["section"]
        for sid, name in ((self.person, "Deepa Iyer"), (self.other, "Ravi Nair")):
            allocate(self.org, section, sid, name=name)
        deliver(
            self.org,
            ACCOUNT_LINKED,
            {
                "person_id": self.person,
                "identity_user_id": self.user,
                "linked": True,
                "previous_identity_user_id": None,
            },
        )
        deliver(
            self.org,
            ACCOUNT_LINKED,
            {"person_id": self.other, "identity_user_id": uid(), "linked": True, "previous_identity_user_id": None},
        )
        for sid, name in ((self.person, "Deepa Iyer"), (self.other, "Ravi Nair")):
            deliver(
                self.org,
                REGISTRATION_CONFIRMED,
                {
                    "registration_id": uid(),
                    "person_id": sid,
                    "course_offering_id": self.room.ids["offering"],
                    "section_id": section,
                    "confirmed_at": "2026-11-01T09:00:00+00:00",
                    "student_name": name,
                },
            )
        _, session = self.room.held({self.person: "absent", self.other: "absent"})
        records = ok(client.get(f"{BASE}/attendance-sessions/{session['id']}/records", headers=self.room.faculty))[
            "items"
        ]
        for r in records:
            body = {"status": "present", "reason": f"medical note for {r['student_id']}", "remark": "saw the nurse"}
            ok(client.patch(f"{BASE}/attendance-records/{r['id']}", json=body, headers=self.room.faculty))
        self.session = session


@pytest.fixture
def world(client, org) -> World:
    return World(client, org)


def personal(rows):
    """Text in an export that can describe the person."""
    out = []
    for t, items in rows.items():
        for row in items:
            for col in ("student_name", "remark", "reason", "before", "after"):
                if row.get(col):
                    out.append((t, col, row[col]))
    return out


def test_erasure_removes_the_persons_data_and_leaves_another_person_alone(world):
    other_before = export(world.org, [world.other])
    assert other_before["timetable_attendance_attendance_record"] and personal(other_before)
    before = export(world.org, [world.person])
    assert {"Deepa Iyer", "saw the nurse"} <= {v for _, _, v in personal(before) if isinstance(v, str)}

    run(USER_ERASED, world.org, {"user_id": world.user, "erased_at": NOW.isoformat()})

    after = export(world.org, [world.person, world.user])
    assert personal(after) == [("timetable_attendance_record_change", "reason", "[erased]")]
    [record] = after["timetable_attendance_attendance_record"]
    [then] = before["timetable_attendance_attendance_record"]
    assert (record["status"], record["student_id"], record["attendance_session_id"]) == (
        then["status"],
        then["student_id"],
        then["attendance_session_id"],
    )
    [change] = after["timetable_attendance_record_change"]
    assert (change["from_status"], change["to_status"]) == ("absent", "present")
    assert after["timetable_attendance_person_account"] == []
    assert all(
        e["before"] is None and e["after"] is None and e["reason"] is None
        for e in after["timetable_attendance_audit_entry"]
    )
    assert after["timetable_attendance_audit_entry"], "the audit entries stay (actor, action, entity, time)"
    # the session's "marked" entry no longer lists the person
    for e in audit_entries(world.org):
        assert world.person not in (e.after or {}).get("records", {})
    assert export(world.org, [world.other]) == other_before


def test_replaying_and_a_second_event_change_nothing_more(world):
    first = uid()
    payload = {
        "organisation_id": world.org,
        "person_id": world.person,
        "identity_user_id": world.user,
        "erased_at": NOW.isoformat(),
    }
    run(PERSON_ERASED, world.org, payload, first)
    once = export(world.org, [world.person, world.user])
    assert run(PERSON_ERASED, world.org, payload, first) == "duplicate"
    run(USER_ERASED, world.org, {"user_id": world.user, "erased_at": NOW.isoformat()})
    run(PERSON_ERASED, world.org, payload)
    assert export(world.org, [world.person, world.user]) == once
    with organisation_scope(world.org), SessionLocal() as db:
        assert db.scalars(select(ProcessedEvent).where(ProcessedEvent.event_id == first)).one().name == PERSON_ERASED
        assert personal_data.erase(db, world.org, [world.person, world.user]) == {}


def test_person_event_without_an_account_uses_the_person_id_only(world):
    run(
        PERSON_ERASED,
        world.org,
        {
            "organisation_id": world.org,
            "person_id": world.other,
            "identity_user_id": None,
            "erased_at": NOW.isoformat(),
        },
    )
    assert not [p for p in personal(export(world.org, [world.other])) if p[1] != "reason"]


def test_another_organisation_is_untouched_and_never_exported(client, world):
    # Organisation B holds rows for the very same ids.
    room_b = Classroom(client, Org(), students=0)
    b = room_b.org.id
    allocate(b, room_b.ids["section"], world.person, name="Deepa Iyer")
    deliver(
        b,
        ACCOUNT_LINKED,
        {"person_id": world.person, "identity_user_id": world.user, "linked": True, "previous_identity_user_id": None},
    )
    room_b.held({world.person: "absent"})
    ids = [world.person, world.user]
    b_before = export(b, ids)
    a_before = export(world.org, ids)
    assert b_before["timetable_attendance_section_member"] and not any(
        r["organisation_id"] != b for rows in b_before.values() for r in rows
    )

    run(USER_ERASED, b, {"user_id": world.user, "erased_at": NOW.isoformat()})

    assert export(world.org, ids) == a_before
    assert all(t == "timetable_attendance_record_change" or False for t, _, _ in personal(export(b, ids)))
    assert not [p for p in personal(export(b, ids)) if p[1] == "student_name"]
    assert export(b, ids)["timetable_attendance_person_account"] == []


def test_export_has_every_table_and_only_the_persons_rows(world):
    ids = [world.person]
    rows = export(world.org, ids)
    assert set(rows) == {t.name for t in TABLES} == set(personal_data.PERSON_DATA["tables"])
    wanted = {world.person, world.user}
    for table in ("attendance_record", "section_member", "registration_ref"):
        assert rows[f"timetable_attendance_{table}"]
        assert {r["student_id"] for r in rows[f"timetable_attendance_{table}"]} <= wanted
    [account] = rows["timetable_attendance_person_account"]
    assert account["person_id"] == world.person
    assert all(r["entity_id"] != world.other for r in rows["timetable_attendance_audit_entry"])
    records = {r["id"] for r in rows["timetable_attendance_attendance_record"]}
    assert {c["attendance_record_id"] for c in rows["timetable_attendance_record_change"]} <= records
    for empty in ("timetable", "scheduled_class", "attendance_session", "processed_event", "term_ref"):
        assert rows[f"timetable_attendance_{empty}"] == []
    # by the sign-in id alone it finds the same learner through person_account
    assert (
        export(world.org, [world.user])["timetable_attendance_attendance_record"]
        == rows["timetable_attendance_attendance_record"]
    )


@pytest.mark.parametrize("name", [PERSON_ERASED, USER_ERASED])
def test_both_events_are_consumed(world, name):
    payload = (
        {
            "organisation_id": world.org,
            "person_id": world.person,
            "identity_user_id": world.user,
            "erased_at": NOW.isoformat(),
        }
        if name == PERSON_ERASED
        else {"user_id": world.user, "erased_at": NOW.isoformat()}
    )
    assert run(name, world.org, payload) == "applied"
    with organisation_scope(world.org), SessionLocal() as db:
        assert db.scalars(select(PersonAccount).where(PersonAccount.person_id == world.person)).first() is None
        assert all(
            m.student_name is None
            for m in db.scalars(select(SectionMember).where(SectionMember.student_id == world.person))
        )
        assert (
            db.scalars(select(RegistrationRef).where(RegistrationRef.student_id == world.person)).one().student_name
            is None
        )
        assert all(
            r.remark is None
            for r in db.scalars(select(AttendanceRecordRow).where(AttendanceRecordRow.student_id == world.person))
        )
        assert {c.reason for c in db.scalars(select(AttendanceRecordChangeRow))} >= {"[erased]"}


def test_malformed_ids_and_a_missing_organisation(world):
    with pytest.raises(ValueError):
        run(USER_ERASED, world.org, {"user_id": "not-a-uuid", "erased_at": NOW.isoformat()})
    with pytest.raises(ValueError):
        run(
            PERSON_ERASED, world.org, {"person_id": world.person, "identity_user_id": "x", "erased_at": NOW.isoformat()}
        )
    with SessionLocal() as db:
        assert CONSUMERS[USER_ERASED](db, event(USER_ERASED, None, {"user_id": world.user})) == "ignored"
