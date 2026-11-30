"""Events this module consumes (module.yaml consumes_events), registered with the event bus on the
`eos.event_consumers` entry point in backend/pyproject.toml. The bus calls each handler in a session scoped to the
event's organisation and commits it; delivery is at-least-once and erasure is idempotent.

Both events start the erasure of one person's applications (DPDP, ADR-0009). Events are read by attribute, so this
module does not import the event bus or either publisher."""

from __future__ import annotations

import logging
import uuid

from sqlalchemy.orm import Session

from .. import personal_data

log = logging.getLogger(__name__)

USER_ERASED = "identity.user.erased"
PERSON_ERASED = "student-information.person.erased"


def _uuid(value, field: str) -> str:
    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, AttributeError, TypeError) as exc:
        raise ValueError(f"{field} is not a uuid: {value!r}") from exc


def _erase(db: Session, event, ids: list[str]) -> None:
    if not event.organisation_id:
        log.warning("%s %s has no organisation_id; nothing erased", event.name, event.id)
        return
    db.info["organisation_id"] = event.organisation_id
    personal_data.erase(db, event.organisation_id, ids)


def on_user_erased(db: Session, event) -> None:
    payload = event.payload or {}
    ids = [_uuid(payload.get("user_id"), "user_id")]
    _erase(db, event, ids)


def on_person_erased(db: Session, event) -> None:
    payload = event.payload or {}
    ids = [_uuid(payload.get("person_id"), "person_id")]
    if payload.get("identity_user_id") is not None:
        ids.append(_uuid(payload["identity_user_id"], "identity_user_id"))
    _erase(db, event, ids)


CONSUMERS = {USER_ERASED: on_user_erased, PERSON_ERASED: on_person_erased}
