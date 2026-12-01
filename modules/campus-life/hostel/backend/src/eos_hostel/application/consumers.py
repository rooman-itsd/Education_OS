"""Events this module consumes (module.yaml consumes_events), registered with the event bus on the
`eos.event_consumers` entry point in backend/pyproject.toml. The bus calls each handler in its own transaction, in
the event's organisation, and commits it; delivery is at-least-once and erasure is idempotent.

Both events erase what hostel holds about a person (personal_data.erase). The event is read by attribute, so this
module does not import the event bus or the modules that publish these events."""

from __future__ import annotations

import logging
from uuid import UUID

from sqlalchemy.orm import Session

from .. import personal_data

log = logging.getLogger(__name__)

USER_ERASED = "identity.user.erased"
PERSON_ERASED = "student-information.person.erased"


def _uuid(value, what: str) -> str:
    try:
        return str(UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        raise ValueError(f"{what} is not a uuid: {value!r}") from None


def _erase(db: Session, event, ids: list[str]) -> None:
    db.info["organisation_id"] = event.organisation_id
    changed = personal_data.erase(db, event.organisation_id, ids)
    db.flush()
    log.info("hostel erased person data for event %s: %s", event.id, changed)


def on_user_erased(db: Session, event) -> None:
    if not event.organisation_id:
        log.warning("hostel: %s event %s has no organisation_id; ignored", event.name, event.id)
        return
    _erase(db, event, [_uuid((event.payload or {}).get("user_id"), "user_id")])


def on_person_erased(db: Session, event) -> None:
    if not event.organisation_id:
        log.warning("hostel: %s event %s has no organisation_id; ignored", event.name, event.id)
        return
    payload = event.payload or {}
    ids = [_uuid(payload.get("person_id"), "person_id")]
    if payload.get("identity_user_id"):
        ids.append(_uuid(payload["identity_user_id"], "identity_user_id"))
    _erase(db, event, ids)


CONSUMERS = {USER_ERASED: on_user_erased, PERSON_ERASED: on_person_erased}
