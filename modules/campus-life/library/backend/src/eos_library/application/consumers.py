"""Handlers for the events library consumes (module.yaml consumes_events). Agreed with fees-accounts on #175: when an
organisation invoices library fines, fees-accounts publishes fees-accounts.invoice.paid with source_module "library"
and source_reference the fine id, and library marks that fine paid.

The event-bus relay finds CONSUMERS through the `eos.event_consumers` entry point (backend/pyproject.toml); a host
without the relay can call handle(db, name, payload) directly. Every handler is idempotent: a repeated event changes
nothing and answers why. Each runs in the event's organisation scope and commits on its own."""

from __future__ import annotations

import logging

from eos_core.tenant import is_bypass, organisation_scope
from sqlalchemy.orm import Session

from .. import personal_data
from . import service

INVOICE_PAID = "fees-accounts.invoice.paid"
IDENTITY_USER_ERASED = personal_data.IDENTITY_USER_ERASED
PERSON_ERASED = personal_data.PERSON_ERASED


def _ignored(reason: str) -> dict:
    return {"result": "ignored", "reason": reason}


def on_invoice_paid(db: Session, payload: dict) -> dict:
    if payload.get("source_module") != "library":
        return _ignored("the invoice was not raised for a library fine")
    fine_id, invoice_id = payload["source_reference"], payload["invoice_id"]
    if not isinstance(fine_id, str) or not isinstance(invoice_id, str):
        return _ignored("source_reference and invoice_id must be strings")
    outcome = service.fine_paid_through_fees(db, fine_id, invoice_id)
    return {"result": "applied" if outcome == "marked paid" else "ignored", "reason": outcome}


HANDLERS = {INVOICE_PAID: on_invoice_paid}


def handle(db: Session, name: str, payload: dict, organisation_id: str | None = None) -> dict:
    """Apply one consumed event. Unknown names are ignored, so the host can relay every event. The envelope's
    organisation_id, when the relay passes it, wins over the payload's."""
    handler = HANDLERS.get(name)
    if handler is None:
        return _ignored(f"library does not consume {name}")
    org = organisation_id or payload.get("organisation_id")
    if not org:
        return _ignored("the event carries no organisation_id")
    if is_bypass():
        # organisation_scope does not lift platform_scope's bypass, so scoped queries would see every organisation.
        raise RuntimeError("consumers.handle must not run inside platform_scope")
    db.rollback()  # a fresh transaction, so Postgres row-level security is set for this event's organisation
    with organisation_scope(org):
        try:
            return handler(db, payload)
        except (KeyError, TypeError, ValueError) as e:
            db.rollback()  # a malformed payload is ignored with its reason, never left for the relay to retry
            return _ignored(f"malformed payload: {type(e).__name__}: {e}")
        finally:
            db.rollback()  # nothing left open: the next event starts in its own scope


def _relay(db: Session, event) -> None:
    """The event-bus relay's handler signature: (db, event) with event.name and event.payload."""
    handle(db, event.name, dict(event.payload or {}), getattr(event, "organisation_id", None))


log = logging.getLogger(__name__)


def _uuid_list(*values) -> list[str]:
    from uuid import UUID

    out = []
    for v in values:
        if v is None:
            continue
        if not isinstance(v, str):
            raise ValueError(f"not an id: {v!r}")
        out.append(str(UUID(v)))
    return out


def _erase(db: Session, event, ids: list[str]) -> None:
    if not event.organisation_id:
        log.warning("%s %s carries no organisation_id; ignored", event.name, event.id)
        return
    personal_data.erase(db, event.organisation_id, ids)  # the relay commits; the replay of an event changes nothing


def on_user_erased(db: Session, event) -> None:
    """identity.user.erased {user_id, erased_at}: erase what the account's person is about here (DPDP, ADR-0009)."""
    _erase(db, event, _uuid_list((event.payload or {}).get("user_id")))


def on_person_erased(db: Session, event) -> None:
    """student-information.person.erased {organisation_id, person_id, identity_user_id, erased_at}."""
    p = event.payload or {}
    _erase(db, event, _uuid_list(p.get("person_id"), p.get("identity_user_id")))


CONSUMERS = {INVOICE_PAID: _relay, IDENTITY_USER_ERASED: on_user_erased, PERSON_ERASED: on_person_erased}
