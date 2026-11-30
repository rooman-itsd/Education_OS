"""What examinations consumes (event-bus entry point `eos.event_consumers`): academic-management's course-offering
events, kept as the local `offering_ref` read model (PRD sections 9 and 12). The relay calls each handler with its own
session, in the event's organisation, and commits afterwards (platform/event-bus/README.md).

Implemented here:
- `academic-management.offering.created`        -> offering_ref (course and period facts, from the event's snapshot)
- `academic-management.offering.status-changed` -> offering_ref.status

Not consumed, on purpose (docs/reviewer-decisions.md):
- `offering.updated` and `course.updated`: their payloads carry only `changed_fields`, not the new values, and the
  module does not call the owner's API to read them. A change to an offering's course snapshot after its creation is
  therefore not applied to `offering_ref`.
- `course.created` / `course.archived`: `offering.created` already carries the course's code, title, credits and
  department. No deletion event is defined for an offering.
- `term.*`, `faculty-assignment.*`, `curriculum.published` and `section-allocation.changed` (a section is not the
  examinations' concern): not consumed.

Implemented for registration (enrolment-registration's `course-registration.confirmed` and `.withdrawn`, kept as the local
`registration_ref` read model, the source of who may become a candidate, FR-7):
- `course-registration.confirmed` -> registration_ref (person, offering, period, `registration_type`). A type other than
  regular, supplementary or backlog is refused, not guessed. A repeat (the republish backfill) keeps what is known.
- `course-registration.withdrawn` -> registration_ref.status. A withdrawal is final: a confirmation that arrives after it
  only supplies the fields the withdrawal did not carry.

Implemented for the student's own reads (student-information's `person.account-linked`, kept as `person_account`):
- `person.account-linked` -> person_account (which person a sign-in account is; null once unlinked). `/me/exam-schedule`,
  `/me/results` and `/me/hall-tickets` find the caller's rows by that person id, which is how candidates, results and tickets
  are keyed (`registration_ref.person_id`). A person's row is replaced only by an event that occurred at or after the one that
  set it; a republish of the same link changes nothing.

Implemented for the eligibility input "student status" (student-information's `person.created` and `person.status-changed`, kept
as `person_status`):
- both events -> person_status.status, as received (a status this module does not know is kept, and is a manual review, never a
  pass: domain/eligibility.py maps it). Replaced only by an event that occurred at or after the one that set it.

Implemented for the results approval (platform/workflow's `workflow.request.approved` and `.rejected`):
- an outcome whose `entity_type` is `examinations.result_set` -> the results submitted in that request become `approved`, or
  go back to `computed` when it was rejected. Every other module's workflow request is not ours and is ignored. An outcome that
  finds nothing pending (a redelivery, a request already applied) changes nothing.

Delivery is at-least-once and unordered (platform/event-bus/contracts/events.yaml), so:
- Idempotency is keyed on the envelope id, recorded per organisation in `processed_event` before the event is applied;
  a repeated id does nothing. The marker is written in the handler's own transaction, so a failure rolls it back and the
  redelivery applies the event. Two deliveries racing for one id are settled by the table's unique constraint: the loser
  fails and is redelivered as a duplicate.
- A creation never overwrites what a later event already set, and a status change that arrives before its creation
  leaves a partial row that the creation completes (the row is *known* only then).
- A status is replaced only by an event that occurred at or after the one that set it. The envelope `occurred_at` is
  the ordering key the event-bus contract points consumers to; it is compared per row, never across rows or modules,
  and arrival order is never used.
- An event is applied only in its own organisation: the session scope must be the event's organisation, every read
  names the organisation, and rows are written with it. An event with no organisation is not ours."""

from __future__ import annotations

import logging
from datetime import datetime
from decimal import Decimal

from eos_core.tenant import resolve_organisation
from sqlalchemy.orm import Session

from ..domain import results as rs
from .. import personal_data
from ..domain.errors import DomainRuleError
from ..domain.values import require_id, require_instant, require_number, require_text
from ..infrastructure import repository as repo
from ..infrastructure.models import OfferingRef, PersonAccount, PersonStatus, ProcessedEvent, RegistrationRef, as_utc
from . import results as results_use_cases

log = logging.getLogger("eos.examinations")

SOURCE = "academic-management"
OFFERING_CREATED = f"{SOURCE}.offering.created"
OFFERING_STATUS_CHANGED = f"{SOURCE}.offering.status-changed"
ENROLMENT = "enrolment-registration"
REGISTRATION_CONFIRMED = f"{ENROLMENT}.course-registration.confirmed"
REGISTRATION_WITHDRAWN = f"{ENROLMENT}.course-registration.withdrawn"
ACCOUNT_LINKED = "student-information.person.account-linked"
WORKFLOW_APPROVED = "workflow.request.approved"
WORKFLOW_REJECTED = "workflow.request.rejected"
PERSON_CREATED = "student-information.person.created"
PERSON_STATUS_CHANGED = "student-information.person.status-changed"

SUPPORTED_VERSION = 1
APPLIED, DUPLICATE, IGNORED, STALE = "applied", "duplicate", "ignored", "stale"


class UnsupportedEventVersionError(ValueError):
    """The envelope's version is not one this module understands; the relay records the failure."""


def _field(payload: dict, name: str, check, *args, **kwargs):
    """A required payload field, validated. A malformed event is refused, never half applied: the ValueError reaches
    the relay, which records it (without the text, which can carry data) and retries, then dead-letters."""
    if name not in payload or payload[name] is None:
        raise ValueError(f"{name} is missing")
    try:
        return check(payload[name], name, *args, **kwargs)
    except DomainRuleError as err:
        raise ValueError(f"{name}: {err.message}") from err


def _id(payload: dict, name: str) -> str:
    return _field(payload, name, require_id)


def _text(payload: dict, name: str, max_length: int) -> str:
    return _field(payload, name, require_text, max_length=max_length)


def _credits(payload: dict) -> Decimal:
    return _field(payload, "credits", require_number, minimum=0, maximum=Decimal("9999.99"))


def _instant(event) -> datetime:
    try:
        return require_instant(event.occurred_at, "occurred_at")
    except DomainRuleError as err:
        raise ValueError(f"occurred_at: {err.message}") from err


def _receive(db: Session, event, apply) -> str:
    """The common path of every handler: check the envelope, record the id, apply once."""
    organisation_id = event.organisation_id
    if not organisation_id:
        log.warning("examinations: %s %s has no organisation; not applied", event.name, event.id)
        return IGNORED
    scope = resolve_organisation(db)
    if scope != organisation_id:
        # The relay runs the handler in the event's organisation. Anything else would write one organisation's event
        # under another's row-level security, or none: refuse rather than guess.
        raise RuntimeError("the session is not scoped to the event's organisation")
    if (event.version or 1) != SUPPORTED_VERSION:
        raise UnsupportedEventVersionError(f"{event.name}: envelope version {event.version} is not supported")
    payload = event.payload or {}
    if not isinstance(payload, dict):
        raise ValueError("payload must be an object")
    seen = repo.ref_row(db, ProcessedEvent, ProcessedEvent.event_id, event.id, organisation_id)
    if seen is not None:
        return DUPLICATE
    # Recorded before the event is applied and flushed now, so the unique (organisation, event id) constraint settles two
    # deliveries racing: the loser's flush raises IntegrityError, the relay records the failure and redelivers, and the
    # redelivery finds the marker above. The marker lives in the handler's transaction: if anything below fails the
    # relay rolls the transaction back, marker included, and the redelivery applies the event.
    db.add(ProcessedEvent(organisation_id=organisation_id, event_id=event.id, name=event.name))
    db.flush()
    return apply(db, organisation_id, payload, _instant(event))


def _status_applies(row, occurred_at: datetime) -> bool:
    """A status from an event that occurred before the one that set the current status is stale. Equal times apply:
    they are the same change, or two changes the publisher cannot order, and the later delivery wins."""
    if row.status_as_of is None:
        return True
    known = row.status_as_of if row.status_as_of.tzinfo else row.status_as_of.replace(tzinfo=occurred_at.tzinfo)
    return occurred_at >= known


def _offering_row(db: Session, org: str, offering_id: str) -> OfferingRef:
    row = repo.ref_row(db, OfferingRef, OfferingRef.course_offering_id, offering_id, org)
    if row is None:
        row = OfferingRef(organisation_id=org, course_offering_id=offering_id)
        db.add(row)
    return row


def _offering_created(db: Session, org: str, p: dict, occurred_at: datetime) -> str:
    # Every field is validated before the row is touched, so a malformed event writes nothing.
    offering = _id(p, "course_offering_id")
    course = _id(p, "course_id")
    period = _id(p, "academic_period_id")
    code, title = _text(p, "course_code", 40), _text(p, "course_title", 200)
    credits = _credits(p)
    department = _id(p, "department_id") if p.get("department_id") is not None else None
    row = _offering_row(db, org, offering)
    if row.academic_period_id is not None:
        return IGNORED  # already created; the status a later event set is left alone
    row.course_id, row.academic_period_id, row.course_code, row.course_title = course, period, code, title
    row.credits, row.department_id = credits, department
    return APPLIED


def _offering_status_changed(db: Session, org: str, p: dict, occurred_at: datetime) -> str:
    offering = _id(p, "course_offering_id")
    status = _text(p, "to_status", 20)
    row = _offering_row(db, org, offering)
    if not _status_applies(row, occurred_at):
        return STALE
    row.status, row.status_as_of = status, occurred_at
    return APPLIED


REGISTRATION_TYPES = ("regular", "supplementary", "backlog")  # enrolment-registration's RegistrationType
CONFIRMED, WITHDRAWN = "confirmed", "withdrawn"


def _registration_row(db: Session, org: str, registration_id: str, p: dict, status: str) -> RegistrationRef:
    row = repo.ref_row(db, RegistrationRef, RegistrationRef.registration_id, registration_id, org)
    if row is None:
        row = RegistrationRef(
            organisation_id=org,
            registration_id=registration_id,
            person_id=_id(p, "person_id"),
            course_offering_id=_id(p, "course_offering_id"),
            status=status,
        )
        db.add(row)
    return row


def _moment(payload: dict, name: str) -> datetime:
    """A date-time field of a payload (an ISO 8601 string on the wire), with a zone, in UTC."""
    value = payload.get(name)
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00")) if isinstance(value, str) else value
    except ValueError:
        raise ValueError(f"{name} must be a date and time") from None
    return _field({name: parsed}, name, require_instant)


def _registration_confirmed(db: Session, org: str, p: dict, occurred_at: datetime) -> str:
    # Every field is validated before the row is touched, so a malformed event writes nothing.
    registration_id = _id(p, "registration_id")
    person, offering, period = _id(p, "person_id"), _id(p, "course_offering_id"), _id(p, "academic_period_id")
    kind = _text(p, "registration_type", 20)
    if kind not in REGISTRATION_TYPES:
        raise ValueError(f"registration_type must be one of {', '.join(REGISTRATION_TYPES)}")
    confirmed_at = _moment(p, "confirmed_at")
    row = _registration_row(db, org, registration_id, p, CONFIRMED)
    if row.registration_type is not None:
        return IGNORED  # a registration is confirmed once; a repeat (the republish backfill) keeps what is known
    # A withdrawal that arrived first stays: the confirmation only supplies what the withdrawal did not carry.
    row.person_id, row.course_offering_id = person, offering
    row.academic_period_id, row.registration_type, row.confirmed_at = period, kind, confirmed_at
    return APPLIED


def _registration_withdrawn(db: Session, org: str, p: dict, occurred_at: datetime) -> str:
    registration_id = _id(p, "registration_id")
    _id(p, "person_id"), _id(p, "course_offering_id")
    withdrawn_at = _moment(p, "withdrawn_at")
    row = _registration_row(db, org, registration_id, p, WITHDRAWN)
    if row.status == WITHDRAWN and row.withdrawn_at is not None:
        return IGNORED
    row.status, row.withdrawn_at = WITHDRAWN, withdrawn_at
    return APPLIED


def _account_linked(db: Session, org: str, p: dict, occurred_at: datetime) -> str:
    """Set the person's sign-in account: the user id when linked, none when the link is cleared. One row per person,
    replaced only by an event that occurred at or after the one that set it."""
    person = _id(p, "person_id")
    linked = p.get("linked")
    if not isinstance(linked, bool):
        raise ValueError("linked must be true or false")
    user = _id(p, "identity_user_id") if linked else None
    row = repo.ref_row(db, PersonAccount, PersonAccount.person_id, person, org)
    if row is None:
        row = PersonAccount(organisation_id=org, person_id=person)
        db.add(row)
    elif row.linked_as_of is not None and occurred_at < as_utc(row.linked_as_of):
        return STALE
    row.identity_user_id, row.linked_as_of = user, occurred_at
    return APPLIED


IDENTITY_USER_ERASED = "identity.user.erased"
PERSON_ERASED = "student-information.person.erased"


def _erase_user(db: Session, org: str, p: dict, occurred_at: datetime) -> str:
    personal_data.erase(db, org, [_id(p, "user_id")])
    return APPLIED


def _erase_person(db: Session, org: str, p: dict, occurred_at: datetime) -> str:
    ids = [_id(p, "person_id")]
    if p.get("identity_user_id") is not None:
        ids.append(_id(p, "identity_user_id"))
    personal_data.erase(db, org, ids)
    return APPLIED


def on_user_erased(db: Session, event) -> str:
    """Anonymise what this module holds about an erased sign-in account (DPDP, ADR-0009)."""
    return _receive(db, event, _erase_user)


def on_person_erased(db: Session, event) -> str:
    """Anonymise what this module holds about an erased person and their linked account (DPDP, ADR-0009)."""
    return _receive(db, event, _erase_person)


def on_account_linked(db: Session, event) -> str:
    return _receive(db, event, _account_linked)


def _person_status(db: Session, org: str, p: dict, occurred_at: datetime) -> str:
    """Keep the person's status. Both events carry `person_id` and `status`; the status is stored as received (at most 40 characters)
    and mapped later, so a status added by student-information needs no change here to be reviewed rather than passed."""
    person, status = _id(p, "person_id"), _text(p, "status", 40)
    row = repo.ref_row(db, PersonStatus, PersonStatus.person_id, person, org)
    if row is None:
        db.add(PersonStatus(organisation_id=org, person_id=person, status=status, status_as_of=occurred_at))
        return APPLIED
    if occurred_at < as_utc(row.status_as_of):
        return STALE
    row.status, row.status_as_of = status, occurred_at
    return APPLIED


def on_person_created(db: Session, event) -> str:
    return _receive(db, event, _person_status)


def on_person_status_changed(db: Session, event) -> str:
    return _receive(db, event, _person_status)


def _approval_outcome(approved: bool):
    def apply(db: Session, org: str, p: dict, occurred_at: datetime) -> str:
        if p.get("entity_type") != rs.WORKFLOW_ENTITY_TYPE:
            return IGNORED
        set_id, request_id = _id(p, "entity_id"), _id(p, "request_id")
        by = _id(p, "approved_by" if approved else "rejected_by")
        comments = p.get("comments")
        if comments is not None and not isinstance(comments, str):
            raise ValueError("comments must be text")
        changed = results_use_cases.apply_approval_outcome(
            db, org, set_id=set_id, request_id=request_id, approved=approved, by=by, comments=comments, at=occurred_at
        )
        return APPLIED if changed else IGNORED

    return apply


_approved, _rejected = _approval_outcome(True), _approval_outcome(False)


def on_workflow_approved(db: Session, event) -> str:
    return _receive(db, event, _approved)


def on_workflow_rejected(db: Session, event) -> str:
    return _receive(db, event, _rejected)


def on_registration_confirmed(db: Session, event) -> str:
    return _receive(db, event, _registration_confirmed)


def on_registration_withdrawn(db: Session, event) -> str:
    return _receive(db, event, _registration_withdrawn)


def on_offering_created(db: Session, event) -> str:
    return _receive(db, event, _offering_created)


def on_offering_status_changed(db: Session, event) -> str:
    return _receive(db, event, _offering_status_changed)


# Registered in pyproject.toml under `eos.event_consumers`; module.yaml `consumes_events` lists the same names.
CONSUMERS = {
    OFFERING_CREATED: on_offering_created,
    OFFERING_STATUS_CHANGED: on_offering_status_changed,
    REGISTRATION_CONFIRMED: on_registration_confirmed,
    REGISTRATION_WITHDRAWN: on_registration_withdrawn,
    ACCOUNT_LINKED: on_account_linked,
    PERSON_CREATED: on_person_created,
    PERSON_STATUS_CHANGED: on_person_status_changed,
    WORKFLOW_APPROVED: on_workflow_approved,
    WORKFLOW_REJECTED: on_workflow_rejected,
    IDENTITY_USER_ERASED: on_user_erased,
    PERSON_ERASED: on_person_erased,
}
