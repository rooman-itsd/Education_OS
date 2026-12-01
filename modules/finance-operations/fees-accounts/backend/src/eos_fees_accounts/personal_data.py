"""What fees-accounts holds about one person: its erasure (DPDP s.12(3), gap D9) and its part of the per-person export
(s.11, gap D8), as ADR-0009 sets out. This module imports neither the identity nor the student-information package;
it consumes their events by name.

- Erasure. `identity.user.erased` (`user_id`) and `student-information.person.erased` (`person_id` and the linked
  `identity_user_id`, or null) run `erase` for those ids, through `CONSUMERS` in application/consumers.py. A person is
  matched on the subject columns only (`person_id` of invoices, payments, receipts, refunds and concessions, and the
  person's own invoices), never where they only acted (`issued_by`, `recorded_by`, `requested_by`, `decided_by`).
- What the law keeps. Invoices, receipts, payments and refunds are GST and accounting records: their numbers, amounts,
  dates, status, fee heads and the `person_id` column (which now names a tombstone in identity or student-information)
  stay, so the books, the reports and every other person's ledger still add up. The cached name becomes
  "Erased person"; free text that can describe the person (cancel and void reasons, payment notes, refund and
  concession reasons, decision notes, typed invoice and line descriptions) goes; payment-instrument details (cheque or
  DD number, bank name) go. Concessions keep their kind, amount, percent, status and approved amount, since they
  changed what was billed, but lose their reason and supporting document, which can reveal category, income or
  disability.
- Kept on purpose: the payment's `gateway_reference` and the refund's `gateway_refund_id`. They are payment-sbiepay's
  opaque transaction ids, not card or account details; reconciling the gateway's settlement and refund reports needs
  them, and `payment-sbiepay.payment.succeeded` / `.refunded` are applied once by them, so a redelivered gateway event
  after an erasure would otherwise record the money twice.
- Export. `export(db, organisation_id, ids)` returns, for every table this module owns, the rows about the persons
  `ids` names, JSON-ready. Registered on the `eos.person_data` entry point in backend/pyproject.toml.

Every query filters on the organisation explicitly, whatever scope the caller's session is in. Erasing twice changes
nothing more."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Iterable
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from .infrastructure.models import (
    TABLES,
    AuditEntry,
    BulkJob,
    Concession,
    Invoice,
    InvoiceLine,
    Payment,
    Receipt,
    Refund,
)

USER_ERASED = "identity.user.erased"
PERSON_ERASED = "student-information.person.erased"
ERASED_NAME = "Erased person"
ERASED_TEXT = "[erased]"

log = logging.getLogger("eos.fees_accounts")


# ---------------------------------------------------------------- shared lookups


def _clean(ids: Iterable[str | None]) -> list[str]:
    return sorted({str(i) for i in ids if i})


def _invoices(db: Session, organisation_id: str, ids: list[str]) -> list[Invoice]:
    if not ids:
        return []
    q = select(Invoice).where(Invoice.organisation_id == organisation_id, Invoice.person_id.in_(ids))
    return list(db.scalars(q.order_by(Invoice.number)))


def _about(db: Session, model, organisation_id: str, ids: list[str], invoice_ids: list[str]) -> list:
    """Rows of `model` whose subject is one of `ids`, or that belong to one of the person's invoices."""
    if not ids:
        return []
    subject = model.person_id.in_(ids)
    if invoice_ids:
        subject = or_(subject, model.invoice_id.in_(invoice_ids))
    q = select(model).where(model.organisation_id == organisation_id, subject)
    return list(db.scalars(q.order_by(model.id)))


def _lines(db: Session, organisation_id: str, invoice_ids: list[str]) -> list[InvoiceLine]:
    if not invoice_ids:
        return []
    q = select(InvoiceLine).where(
        InvoiceLine.organisation_id == organisation_id, InvoiceLine.invoice_id.in_(invoice_ids)
    )
    return list(db.scalars(q.order_by(InvoiceLine.invoice_id, InvoiceLine.position)))


# ---------------------------------------------------------------- erasure


def _set(row, **values) -> bool:
    """Set the columns that differ; True when the row changed (so a replay counts nothing)."""
    changed = False
    for key, value in values.items():
        if getattr(row, key) != value:
            setattr(row, key, value)
            changed = True
    return changed


def erase(db: Session, organisation_id: str, ids: Iterable[str]) -> dict[str, int]:
    """Anonymise everything this organisation's fees-accounts holds about the persons `ids` names. Returns the rows
    changed per table. Nothing is deleted: every row here is part of the accounts (models.py)."""
    ids = _clean(ids)
    invoices = _invoices(db, organisation_id, ids)
    invoice_ids = [inv.id for inv in invoices]
    lines = _lines(db, organisation_id, invoice_ids)
    first_head: dict[str, str] = {}
    for line in lines:
        first_head.setdefault(line.invoice_id, line.fee_head_name)
    counts = dict.fromkeys((Invoice, InvoiceLine, Payment, Receipt, Refund, Concession, BulkJob, AuditEntry), 0)

    for inv in invoices:
        values: dict[str, Any] = {"person_name": ERASED_NAME, "cancel_reason": None}
        if inv.fee_structure_id is None:
            # An ad hoc invoice's title is the first line's typed description; a structure's is its name and
            # instalment label, which say nothing about the person. Fall back as create_invoice does without one.
            values["title"] = first_head.get(inv.id, "Invoice")
        counts[Invoice] += _set(inv, **values)
    for line in lines:
        # The fee head stays the line's description of the service (what a GST invoice needs); typed text goes.
        counts[InvoiceLine] += _set(line, description=line.fee_head_name)
    for payment in _about(db, Payment, organisation_id, ids, invoice_ids):
        counts[Payment] += _set(payment, instrument_number=None, bank_name=None, note=None, void_reason=None)
    for refund in _about(db, Refund, organisation_id, ids, invoice_ids):
        counts[Refund] += _set(refund, reason=ERASED_TEXT)
    for concession in _about(db, Concession, organisation_id, ids, invoice_ids):
        counts[Concession] += _set(concession, reason=ERASED_TEXT, document_id=None, decision_note=None)
    # Receipts hold number, amount, status and the issued receipt's document: all kept (the issued receipt is the
    # record the law keeps). Bulk jobs hold the person's id and a system error message. audit_entry holds actor,
    # action, entity and time only. Nothing in them to anonymise.
    db.flush()
    return {model.__tablename__: n for model, n in counts.items()}


def _uuid(value: Any, field: str) -> str:
    try:
        return str(uuid.UUID(str(value)))
    except (TypeError, ValueError, AttributeError) as e:
        raise ValueError(f"{field} is not a uuid: {value!r}") from e


def _run(db: Session, event, ids: set[str]) -> None:
    counts = erase(db, event.organisation_id, ids)
    log.info("fees-accounts erased person data for event %s (%s): %s", event.id, event.name, counts)


def on_user_erased(db: Session, event) -> None:
    """identity.user.erased: {user_id, erased_at}. A learner's fees may be keyed on the account (README)."""
    if not event.organisation_id:
        log.warning("%s %s carries no organisation_id; nothing to erase", event.name, event.id)
        return
    payload = event.payload or {}
    _run(db, event, {_uuid(payload.get("user_id"), "user_id")})


def on_person_erased(db: Session, event) -> None:
    """student-information.person.erased: {organisation_id, person_id, identity_user_id or null, erased_at}."""
    if not event.organisation_id:
        log.warning("%s %s carries no organisation_id; nothing to erase", event.name, event.id)
        return
    payload = event.payload or {}
    ids = {_uuid(payload.get("person_id"), "person_id")}
    if payload.get("identity_user_id") is not None:
        ids.add(_uuid(payload["identity_user_id"], "identity_user_id"))
    _run(db, event, ids)


# ---------------------------------------------------------------- export


def _json(value: Any) -> Any:
    if isinstance(value, datetime):
        return (value if value.tzinfo else value.replace(tzinfo=UTC)).isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, list):
        return [_json(v) for v in value]
    if isinstance(value, dict):
        return {k: _json(v) for k, v in value.items()}
    return value


def _row(row) -> dict[str, Any]:
    return {c.name: _json(getattr(row, c.name)) for c in row.__table__.columns}


def export(db: Session, organisation_id: str, ids: Iterable[str]) -> dict[str, list[dict[str, Any]]]:
    """Every row of this module about the persons `ids` names, by table (every table this module owns is a key).
    An erased person is included: what remains after an erasure is what the export shows."""
    ids = _clean(ids)
    invoices = _invoices(db, organisation_id, ids)
    invoice_ids = [inv.id for inv in invoices]
    lines = _lines(db, organisation_id, invoice_ids)
    payments = _about(db, Payment, organisation_id, ids, invoice_ids)
    receipts = _about(db, Receipt, organisation_id, ids, invoice_ids)
    refunds = _about(db, Refund, organisation_id, ids, invoice_ids)
    concessions = _about(db, Concession, organisation_id, ids, invoice_ids)

    jobs = []
    if ids:
        wanted = set(ids)
        q = select(BulkJob).where(BulkJob.organisation_id == organisation_id).order_by(BulkJob.created_at)
        for job in db.scalars(q):
            mine = [e for e in job.errors or [] if isinstance(e, dict) and e.get("person_id") in wanted]
            if mine:
                jobs.append({**_row(job), "errors": _json(mine)})  # only the person's entries, never another's

    own = {r.id for r in (*invoices, *payments, *receipts, *refunds, *concessions)} | set(ids)
    audit = []
    if ids:
        q = select(AuditEntry).where(AuditEntry.organisation_id == organisation_id, AuditEntry.entity_id.in_(own))
        audit = list(db.scalars(q.order_by(AuditEntry.occurred_at, AuditEntry.id)))

    # Fee heads, structures, number sequences, targets and settings describe the organisation, never a person: empty.
    out: dict[str, list[dict[str, Any]]] = {t.name: [] for t in TABLES}
    out.update(
        {
            Invoice.__tablename__: [_row(r) for r in invoices],
            InvoiceLine.__tablename__: [_row(r) for r in lines],
            Payment.__tablename__: [_row(r) for r in payments],
            Receipt.__tablename__: [_row(r) for r in receipts],
            Refund.__tablename__: [_row(r) for r in refunds],
            Concession.__tablename__: [_row(r) for r in concessions],
            BulkJob.__tablename__: jobs,
            AuditEntry.__tablename__: [_row(r) for r in audit],
        }
    )
    return out


PERSON_DATA = {"tables": [t.name for t in TABLES], "export": export}
