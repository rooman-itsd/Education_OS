"""What transport consumes (event-bus entry point `eos.event_consumers`).

- `identity.user.erased`                  -> anonymise that user's passes and driver record
- `student-information.person.erased`     -> the same for the person id and the linked account id

The relay calls each handler in a session scoped to the event's organisation and commits afterwards. Erasing is
idempotent, so a redelivery changes nothing and needs no processed-event record. An event with no organisation is not
ours; a malformed id is refused (ValueError) so the relay retries and then dead-letters it."""

from __future__ import annotations

import logging
import re

from sqlalchemy.orm import Session

from .. import personal_data

log = logging.getLogger("eos.transport")

USER_ERASED = "identity.user.erased"
PERSON_ERASED = "student-information.person.erased"
UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


def _uuid(payload: dict, name: str, required: bool = True) -> str | None:
    value = payload.get(name)
    if value is None and not required:
        return None
    if not isinstance(value, str) or not UUID.match(value):
        raise ValueError(f"{name} must be a uuid")
    return value


def _erase(db: Session, event, ids: list[str]) -> None:
    if not event.organisation_id:
        log.warning("%s %s has no organisation; ignored", event.name, event.id)
        return
    personal_data.erase(db, event.organisation_id, ids)


def on_user_erased(db: Session, event) -> None:
    _erase(db, event, [_uuid(event.payload, "user_id")])


def on_person_erased(db: Session, event) -> None:
    ids = [_uuid(event.payload, "person_id"), _uuid(event.payload, "identity_user_id", required=False)]
    _erase(db, event, [i for i in ids if i])


CONSUMERS = {USER_ERASED: on_user_erased, PERSON_ERASED: on_person_erased}
