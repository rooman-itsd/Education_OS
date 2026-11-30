"""FR-5 and approved direction H: scheduled classes are generated from a published timetable's slots, when it is published,
on request (`POST /timetables/{id}/generate-classes`) and by a reconciliation job that recovers whatever publication missed.

A slot is a weekly wall-clock time ("Monday 09:00 to 10:00"). Its class on a date is that wall-clock time read in the
**organisation's** IANA time zone (decision D1, `eos_core.organisation`) and stored as UTC instants. There is no default
zone: an organisation without one gets 409 `organisation_timezone_not_set` and no class, because a guessed zone would put
every class at the wrong hour. A time that does not exist on a date (a daylight-saving gap) is moved to the instant the clock
reaches after the gap, as `zoneinfo` does, and a repeated one takes its first occurrence.

Idempotent by construction: one class per slot and date (a unique key, and the timetable's row lock serialises two runs), so
only the missing (slot, date) occurrences are created. A class that was cancelled still holds its date, so cancelling does not
bring it back. An occurrence is skipped, and counted, when its instructor assignment is unknown or ended
(`skipped_unassignable`) or when it clashes with a class that already exists, for example an ad-hoc make-up class
(`skipped_conflicting`): the others are still created, and a skipped one is retried at the next run.

Three callers share this: the API (an actor), publication (inside its own savepoint, so a failure there never undoes the
publication: the reconciliation job creates what was missed) and the job (no actor: the system acts)."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta, tzinfo

from eos_core import events
from eos_core.db import new_id
from eos_core.organisation import OrganisationTimezoneUnavailableError, organisation_zone
from sqlalchemy.orm import Session

from ..domain import class_conflicts as cc
from ..domain import classes as cl
from ..domain.errors import DomainRuleError
from ..infrastructure import repository as repo
from ..infrastructure.config import load_settings
from ..infrastructure.models import ScheduledClassRow, TimetableRow, as_utc, iso
from . import service as svc
from .access import Actor
from .errors import TimetableAttendanceError, from_domain, invalid

log = logging.getLogger("eos.timetable_attendance")

JOB_KEY = "timetable-attendance.generate-classes"
JOB_FINISHED = f"{svc.MODULE}.job.finished"
SUCCEEDED, FAILED = "succeeded", "failed"

# Registered through application/jobs.py under `eos.scheduler_jobs`. Organisation-scoped: the scheduler fires it once per
# organisation that has a schedule for it; `default_cron` is the cadence the direction asks for (every 15 minutes).
JOBS = {
    JOB_KEY: {
        "scope": "organisation",
        "idempotent": True,
        "default_cron": "*/15 * * * *",
        "description": "Scheduled classes missing for the organisation's published timetables, inside a bounded window "
        "ahead, are generated: what publication could not do (no time zone yet) or missed is recovered.",
    },
}


@dataclass
class Generated:
    created: int = 0
    skipped_existing: int = 0
    skipped_unassignable: int = 0
    skipped_conflicting: int = 0

    def add(self, other: Generated) -> None:
        self.created += other.created
        self.skipped_existing += other.skipped_existing
        self.skipped_unassignable += other.skipped_unassignable
        self.skipped_conflicting += other.skipped_conflicting

    def body(self) -> dict:
        """The contract's generation result (`created`, `skipped_existing`) and two additive counts."""
        return {
            "created": self.created,
            "skipped_existing": self.skipped_existing,
            "skipped_unassignable": self.skipped_unassignable,
            "skipped_conflicting": self.skipped_conflicting,
        }


def organisation_zone_or_refuse(db: Session, organisation_id: str) -> tzinfo:
    """The organisation's time zone, or a refusal that says what to do: never a guessed zone."""
    try:
        zone = organisation_zone(db, organisation_id)
    except OrganisationTimezoneUnavailableError:
        raise TimetableAttendanceError(
            503,
            "organisation_timezone_unavailable",
            "this deployment cannot read the organisation's time zone (platform/tenancy is not installed in this process)",
        ) from None
    if zone is None:
        raise TimetableAttendanceError(
            409,
            "organisation_timezone_not_set",
            "the organisation's time zone is not set, so class times cannot be worked out; an administrator sets it "
            '(PATCH /api/v1/tenancy/organisation with {"timezone": "Asia/Kolkata"})',
        )
    return zone


def _emit(db: Session, organisation_id: str, actor_user_id: str | None, row: ScheduledClassRow) -> None:
    """scheduled-class.created, as an ad-hoc class publishes it; the actor is the caller, or none when the system acts."""
    events.publish(
        db,
        f"{svc.MODULE}.scheduled-class.created",
        organisation_id,
        {
            "organisation_id": organisation_id,
            "scheduled_class_id": row.id,
            "timetable_id": row.timetable_id,
            "academic_period_id": row.academic_period_id,
            "course_offering_id": row.course_offering_id,
            "section_id": row.section_id,
            "instructor_assignment_id": row.instructor_assignment_id,
            "instructor_id": row.instructor_id,
            "class_date": iso(row.class_date),
            "starts_at": iso(row.starts_at),
            "ends_at": iso(row.ends_at),
            "location_label": row.location_label,
        },
        actor=actor_user_id,
    )


def generate_classes(
    db: Session,
    organisation_id: str,
    actor_user_id: str | None,
    timetable: TimetableRow,
    first: date | None = None,
    last: date | None = None,
    *,
    window_days: int | None = None,
) -> Generated:
    """Create the missing classes of a published timetable between `first` and `last`, inside its academic period.

    Defaults: `first` is today in the organisation's zone or the period's start, whichever is later; `last` is the period's end,
    or `first` plus `window_days` when a bounded window is asked for (the reconciliation job), whichever is earlier. The caller
    holds the timetable's row lock and commits."""
    if timetable.status != "published":
        raise TimetableAttendanceError(
            409,
            "timetable_not_published",
            "classes are generated only for a published timetable",
            timetable_status=timetable.status,
        )
    term = repo.term_ref(db, timetable.academic_period_id)
    if term is None:
        raise TimetableAttendanceError(
            409,
            "academic_period_unknown",
            "the timetable's academic period is not known yet",
            field="academic_period_id",
        )
    zone = organisation_zone_or_refuse(db, organisation_id)
    now = as_utc(svc.clock())
    today = now.astimezone(zone).date()
    start = max(first or today, term.starts_on)
    end = term.ends_on if last is None else min(last, term.ends_on)
    if window_days is not None and last is None:
        end = min(end, start + timedelta(days=window_days))
    result = Generated()
    if end < start:
        return result
    slots = [svc._slot_domain(s) for s in repo.slots_of(db, timetable.id)]
    existing: dict[str, set[date]] = {}
    for cls in repo.classes_of_timetable(db, timetable.id):
        if cls.slot_id is not None:
            existing.setdefault(cls.slot_id, set()).add(cls.class_date)
    assignments = repo.assignment_refs(db, {s.instructor_assignment_id for s in slots})
    for slot in slots:
        try:
            have = existing.get(slot.id, set())
            wanted = list(cl.slot_dates(slot, start, end))
            missing = [d for d in wanted if d not in have]
        except DomainRuleError as err:  # an invalid range: only reachable from the API's own dates
            raise from_domain(err) from err
        result.skipped_existing += len(wanted) - len(missing)
        assignment = assignments.get(slot.instructor_assignment_id)
        if assignment is None or assignment.status == "ended":
            result.skipped_unassignable += len(missing)
            continue
        for day in missing:
            starts_at, ends_at = cl.occurrence_window(day, slot, zone)
            window = cc.Window(slot.section_id, assignment.instructor_id, slot.location_label, starts_at, ends_at)
            clashes = cc.find(window, _occupants(db, window))
            if clashes:
                result.skipped_conflicting += 1
                continue
            row = ScheduledClassRow(
                id=new_id(),
                organisation_id=organisation_id,
                timetable_id=timetable.id,
                slot_id=slot.id,
                academic_period_id=timetable.academic_period_id,
                course_offering_id=slot.course_offering_id,
                section_id=slot.section_id,
                instructor_assignment_id=slot.instructor_assignment_id,
                instructor_id=assignment.instructor_id,
                class_date=day,
                starts_at=starts_at,
                ends_at=ends_at,
                location_label=slot.location_label,
                status=cl.SCHEDULED,
            )
            db.add(row)
            db.flush()
            _emit(db, organisation_id, actor_user_id, row)
            result.created += 1
    if result.created:
        svc._audit(
            db,
            None if actor_user_id is None else Actor(user_id=actor_user_id, organisation_id=organisation_id),
            "timetable.classes_generated",
            "timetable",
            timetable,
            after={"from": iso(start), "to": iso(end), **result.body()},
        )
    return result


def _occupants(db: Session, window: cc.Window) -> list[cc.Occupant]:
    """The classes that could clash with the window, from the database (a class created earlier in this call was flushed, so it is
    seen: two occurrences of one run cannot clash with each other through the same section or instructor)."""
    rows = repo.overlapping_classes(
        db,
        window.starts_at,
        window.ends_at,
        section_id=window.section_id,
        instructor_id=window.instructor_id,
        with_room=window.location_label is not None,
    )
    return [
        cc.Occupant(
            r.id, r.section_id, r.instructor_id, r.location_label, as_utc(r.starts_at), as_utc(r.ends_at), r.status
        )
        for r in rows
    ]


@svc.transactional
def generate_for_timetable(db: Session, a: Actor, timetable_id: str, body: object) -> dict:
    """POST /timetables/{id}/generate-classes (FR-5): `from` and `to` (dates, both optional) narrow the range. Idempotent."""
    data = svc._object({} if body is None else body, "body", ("from", "to"))
    first, last = _date(data.get("from"), "from"), _date(data.get("to"), "to")
    if first is not None and last is not None and last < first:
        raise invalid("invalid_range", "to must not be before from", "to")
    row = svc._timetable(db, timetable_id, lock=True)
    result = generate_classes(db, a.organisation_id, a.user_id, row, first, last)
    db.commit()
    return result.body()


def _date(value: object, field: str) -> date | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise invalid("invalid_date", f"{field} must be a date (YYYY-MM-DD)", field)
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise invalid("invalid_date", f"{field} must be a date (YYYY-MM-DD)", field) from None


def generate_on_publication(db: Session, a: Actor, timetable: TimetableRow) -> int:
    """Generate the classes of a timetable that is being published. In its own savepoint: whatever goes wrong here (no time zone
    yet, an unknown academic period) leaves nothing behind and does not undo the publication; the reconciliation job creates
    the classes later. Returns how many were created."""
    try:
        with db.begin_nested():
            return generate_classes(db, a.organisation_id, a.user_id, timetable).created
    except TimetableAttendanceError as err:
        log.warning(
            "timetable-attendance: classes of timetable %s were not generated at publication (%s); the reconciliation "
            "job will create them",
            timetable.id,
            err.code,
        )
    except Exception:  # noqa: BLE001 - the savepoint is rolled back; publication stands
        log.exception("timetable-attendance: classes of timetable %s were not generated at publication", timetable.id)
    return 0


def reconcile(db: Session, organisation_id: str) -> tuple[Generated, int, str | None]:
    """Generate what is missing for every published timetable of the organisation, inside the bounded window ahead
    (TIMETABLE_ATTENDANCE_GENERATION_WINDOW_DAYS). Each timetable runs in its own savepoint under its row lock: one that fails
    leaves nothing behind and does not stop the others. Returns (totals, failed timetables, a refusal that stops the run)."""
    total = Generated()
    failed = 0
    window = load_settings().generation_window_days
    try:
        organisation_zone_or_refuse(db, organisation_id)
    except TimetableAttendanceError as err:
        return total, failed, err.message
    for timetable_id in [t.id for t in repo.published_timetables(db)]:
        try:
            with db.begin_nested():
                row = svc._timetable(db, timetable_id, lock=True)
                total.add(generate_classes(db, organisation_id, None, row, window_days=window))
        except Exception:  # noqa: BLE001 - the savepoint is rolled back; the error class is logged, not its text
            db.expire_all()
            failed += 1
            log.exception("timetable-attendance: could not generate the classes of timetable %s", timetable_id)
    return total, failed, None


def run(db: Session, organisation_id: str, payload: dict, occurred_at: datetime) -> str:
    """The job: generate what is missing, then report the run so the scheduler can close it."""
    total, failed, refusal = reconcile(db, organisation_id)
    if refusal is not None:
        outcome, detail = FAILED, f"no class was generated: {refusal}"
    else:
        outcome = FAILED if failed else SUCCEEDED
        detail = f"{total.created} class(es) generated"
        if total.skipped_conflicting or total.skipped_unassignable:
            detail += f"; skipped {total.skipped_conflicting} clashing and {total.skipped_unassignable} without a usable assignment"
        if failed:
            detail += f"; {failed} timetable(s) could not be processed and are retried at the next run"
    events.publish(
        db, JOB_FINISHED, organisation_id, {"run_id": payload.get("run_id"), "outcome": outcome, "detail": detail}
    )
    return "applied"
