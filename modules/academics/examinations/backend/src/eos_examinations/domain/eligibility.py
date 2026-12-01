"""Candidate eligibility (docs/prd.md FR-7), as rules independent of FastAPI and SQLAlchemy.

A candidate's status is decided from four inputs, in this order, each failing with its own reason: registration in the
offering, student status, attendance and dues. An input whose source is not available leaves the candidate `pending`
(a manual review): it never counts as eligible silently, never fails silently, and it adds no reason.

Student status (approved direction J, 30 Nov 2026): `active` passes; `suspended` and `withdrawn` fail; every other status
(`pending`, `graduated`, `alumnus`, one student-information adds later, or none received yet) is unavailable, so the candidate
goes to manual review. This mapping is explicit and deliberately small: a status is passed or failed only when the direction names
it, never inferred.

Attendance: the cycle's `min_attendance_percent` (D7). A cycle with **no** minimum configured is unavailable (pending
configuration), not "not required": the module never silently passes or fails a student for want of a threshold. A minimum with
no attendance reading is unavailable as well. Dues: unavailable when the cycle checks dues, until a reliable source is wired. The cycle's own examination rules (the PRD's fifth input) have
no definition yet and are not an input.

Registration types (decision D2, issue #325): enrolment-registration registers `regular`, `supplementary` and `backlog`
students. A `regular` registration makes a student a candidate in the papers of a cycle that is not `supplementary`;
`supplementary` and `backlog` registrations make a student a candidate in the papers of a `supplementary` cycle, and only
there. A registration of another type for the cycle's kind makes no candidate. This pairing is this module's rule, not
enrolment-registration's: how supplementary and backlog students are registered is still open with Praveen (Q1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

PENDING, ELIGIBLE, INELIGIBLE = "pending", "eligible", "ineligible"
ELIGIBILITY_STATUSES = (PENDING, ELIGIBLE, INELIGIBLE)  # contract EligibilityStatus

REGISTRATION, STUDENT_STATUS, ATTENDANCE, DUES = "registration", "student_status", "attendance", "dues"
INPUTS = (REGISTRATION, STUDENT_STATUS, ATTENDANCE, DUES)  # contract pending_inputs, in the order FR-7 applies them

PASSED, FAILED, UNAVAILABLE, NOT_REQUIRED = "passed", "failed", "unavailable", "not_required"

# The reason an input adds when it fails (contract EligibilityReasonCode).
REASON_CODE = {
    REGISTRATION: "not_registered",
    STUDENT_STATUS: "student_status",
    ATTENDANCE: "attendance_shortage",
    DUES: "dues_outstanding",
}

REGULAR, SUPPLEMENTARY, BACKLOG = "regular", "supplementary", "backlog"
REGISTRATION_TYPES = (REGULAR, SUPPLEMENTARY, BACKLOG)  # enrolment-registration's RegistrationType
SUPPLEMENTARY_CYCLE = "supplementary"  # contract CycleType


def registration_makes_candidate(cycle_type: str, registration_type: str) -> bool:
    """Decision D2: whether a registration of this type puts the student in the papers of a cycle of this type."""
    if cycle_type == SUPPLEMENTARY_CYCLE:
        return registration_type in (SUPPLEMENTARY, BACKLOG)
    return registration_type == REGULAR


ACTIVE_STATUSES = ("active",)  # student-information PersonStatus values that let a student sit
BLOCKING_STATUSES = ("suspended", "withdrawn")  # the ones that do not (the approved direction names exactly these)


def student_status_input(status: str | None) -> str:
    """The student-status input from the person's status as student-information sent it. Anything not named above, and no
    status at all, is unavailable: a manual review, never a pass."""
    if status in ACTIVE_STATUSES:
        return PASSED
    if status in BLOCKING_STATUSES:
        return FAILED
    return UNAVAILABLE


def attendance_input(percent: Decimal | None, minimum: Decimal | None) -> str:
    """The attendance input against the cycle's own minimum (decision D7: `min_attendance_percent` of the exam cycle, never a
    constant). Unavailable when the cycle sets no minimum (pending configuration) and when it sets one and no reading is available;
    the minimum itself passes (`at least`)."""
    if minimum is None or percent is None:
        return UNAVAILABLE
    return PASSED if percent >= minimum else FAILED


@dataclass(frozen=True)
class Decision:
    status: str
    reasons: tuple[dict, ...]  # contract EligibilityReason: {code, detail}
    pending_inputs: tuple[str, ...]


DETAIL = {
    REGISTRATION: "the student holds no confirmed registration in the offering",
    STUDENT_STATUS: "the student's status does not allow sitting the exam",
    ATTENDANCE: "attendance is below the cycle's minimum",
    DUES: "dues are outstanding",
}


def decide(outcomes: dict[str, str]) -> Decision:
    """Ineligible when any input failed (a reason per failed input, in FR-7's order); otherwise pending while any input is
    unavailable; otherwise eligible. `pending_inputs` lists what is unavailable, whichever way the decision went."""
    failed = [name for name in INPUTS if outcomes.get(name) == FAILED]
    pending = tuple(name for name in INPUTS if outcomes.get(name) == UNAVAILABLE)
    reasons = tuple({"code": REASON_CODE[name], "detail": DETAIL[name]} for name in failed)
    if failed:
        return Decision(INELIGIBLE, reasons, pending)
    return Decision(PENDING if pending else ELIGIBLE, (), pending)


# Why an input is unavailable, for the candidate's `pending_reasons` (contract PendingReason.code).
THRESHOLD_NOT_CONFIGURED = "threshold_not_configured"
NO_ATTENDANCE_READING = "no_attendance_reading"
DUES_SOURCE_NOT_CONNECTED = "dues_source_not_connected"
STATUS_NOT_RECEIVED = "status_not_received"
STATUS_NEEDS_REVIEW = "status_needs_review"
PENDING_DETAIL = {
    THRESHOLD_NOT_CONFIGURED: "the exam cycle sets no minimum attendance, so attendance cannot be judged",
    NO_ATTENDANCE_READING: "no attendance reading is available for the student",
    DUES_SOURCE_NOT_CONNECTED: "the cycle checks dues and no dues source is connected",
    STATUS_NOT_RECEIVED: "no status of the student has been received from student-information",
    STATUS_NEEDS_REVIEW: "the student's status is not one that clearly allows or blocks sitting an exam",
}


def pending_reasons(pending_inputs: tuple[str, ...], minimum: Decimal | None, status: str | None) -> list[dict]:
    """One entry per unavailable input saying why, so a reviewer knows what to configure or decide."""
    out = []
    for name in pending_inputs:
        if name == ATTENDANCE:
            code = THRESHOLD_NOT_CONFIGURED if minimum is None else NO_ATTENDANCE_READING
        elif name == DUES:
            code = DUES_SOURCE_NOT_CONNECTED
        elif name == STUDENT_STATUS:
            code = STATUS_NOT_RECEIVED if status is None else STATUS_NEEDS_REVIEW
        else:
            continue
        out.append({"input": name, "code": code, "detail": PENDING_DETAIL[code]})
    return out
