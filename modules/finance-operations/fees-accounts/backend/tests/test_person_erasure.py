"""Erasing a person (DPDP s.12(3), gap D9; ADR-0009) and the per-person export contribution (gap D8).

- identity.user.erased and student-information.person.erased are in CONSUMERS (and the entry points are declared);
  either anonymises the person's invoices, lines, payments, refunds and concessions: name a tombstone, free text and
  payment-instrument details gone, amounts, numbers, dates, status, fee heads, person_id and the gateway reference kept
- another person of the same organisation is untouched; replaying the event, or erasing again, changes nothing more
- an event in another organisation for the same ids touches nothing here, and its export never returns these rows
- the export has every table as a key and only the person's rows; after erasure it shows what remains, with no name
- an event with no organisation does nothing; a malformed id raises ValueError (the relay retries, then dead-letters)
"""

from __future__ import annotations

import tomllib
from datetime import date
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from eos_core.db import SessionLocal, new_id, utcnow
from eos_core.tenant import organisation_scope
from eos_fees_accounts import personal_data
from eos_fees_accounts.application.consumers import CONSUMERS
from eos_fees_accounts.infrastructure.models import (
    TABLES,
    AuditEntry,
    BulkJob,
    Concession,
    FeeHead,
    FeeStructure,
    Invoice,
    InvoiceLine,
    Payment,
    Receipt,
    Refund,
)
from fees_support import NOW
from sqlalchemy import select

USER_ERASED = "identity.user.erased"
PERSON_ERASED = "student-information.person.erased"
PERSONAL = (Invoice, InvoiceLine, Payment, Receipt, Refund, Concession, BulkJob, AuditEntry)


def _seed(org: str, person_id: str, name: str) -> dict[str, str]:
    """A structure invoice and an ad hoc one for `person_id`, with a cheque payment (voided), an online payment and its
    receipt, a refund, a decided concession, a bulk-job error and audit entries: every personal field set."""
    with organisation_scope(org), SessionLocal() as db:
        db.info["organisation_id"] = org
        head = FeeHead(organisation_id=org, code=f"H{new_id()[:6]}", name="Tuition", category="tuition")
        db.add(head)
        db.flush()
        structure = FeeStructure(
            organisation_id=org,
            name="BSc 2026-27",
            academic_year="2026-27",
            items=[{"fee_head_id": head.id, "amount": "1000.00"}],
            instalments=[{"label": "Term 1", "percent": "100", "due_date": "2026-11-30"}],
            total=Decimal("1000.00"),
            status="published",
        )
        db.add(structure)
        db.flush()
        common = {"organisation_id": org, "person_id": person_id, "person_name": name, "issued_at": NOW}
        by_structure = Invoice(
            number=f"INV-{new_id()[:8]}",
            fee_structure_id=structure.id,
            instalment=1,
            academic_year="2026-27",
            title="BSc 2026-27: Term 1",
            total=Decimal("1000.00"),
            paid_total=Decimal("400.00"),
            status="partially_paid",
            due_date=date(2026, 11, 30),
            **common,
        )
        adhoc = Invoice(
            number=f"INV-{new_id()[:8]}",
            title=f"Hostel damage by {name}",
            total=Decimal("250.00"),
            status="cancelled",
            due_date=date(2026, 11, 15),
            cancelled_at=NOW,
            cancel_reason=f"{name} left the hostel after a medical emergency",
            **common,
        )
        db.add_all([by_structure, adhoc])
        db.flush()
        db.add_all(
            [
                InvoiceLine(
                    organisation_id=org,
                    invoice_id=by_structure.id,
                    position=1,
                    fee_head_id=head.id,
                    fee_head_name="Tuition",
                    description="Tuition",
                    amount=Decimal("1000.00"),
                ),
                InvoiceLine(
                    organisation_id=org,
                    invoice_id=adhoc.id,
                    position=1,
                    fee_head_id=head.id,
                    fee_head_name="Tuition",
                    description=f"Hostel damage by {name}",
                    amount=Decimal("250.00"),
                ),
            ]
        )
        cheque = Payment(
            organisation_id=org,
            invoice_id=by_structure.id,
            person_id=person_id,
            amount=Decimal("600.00"),
            mode="cheque",
            status="void",
            instrument_number="000123",
            bank_name="Canara Bank, Jayanagar",
            note=f"Paid by {name}'s father",
            paid_on=date(2026, 10, 1),
            voided_at=NOW,
            void_reason="cheque bounced: insufficient funds",
        )
        online = Payment(
            organisation_id=org,
            invoice_id=by_structure.id,
            person_id=person_id,
            amount=Decimal("400.00"),
            refunded_amount=Decimal("100.00"),
            mode="online",
            gateway_reference=f"EOS{new_id()[:8]}",
            paid_on=date(2026, 10, 2),
        )
        db.add_all([cheque, online])
        db.flush()
        receipt = Receipt(
            organisation_id=org,
            number=f"RCP-{new_id()[:8]}",
            payment_id=online.id,
            invoice_id=by_structure.id,
            person_id=person_id,
            amount=Decimal("400.00"),
            issued_at=NOW,
        )
        refund = Refund(
            organisation_id=org,
            payment_id=online.id,
            invoice_id=by_structure.id,
            person_id=person_id,
            amount=Decimal("100.00"),
            mode="original",
            status="completed",
            reason=f"{name} withdrew for health reasons",
            gateway_refund_id=f"RF{new_id()[:8]}",
            completed_at=NOW,
        )
        concession = Concession(
            organisation_id=org,
            invoice_id=by_structure.id,
            person_id=person_id,
            kind="scholarship",
            amount=Decimal("200.00"),
            reason="SC category, family income below 2.5 lakh, 40% locomotor disability",
            document_id=new_id(),
            status="approved",
            approved_amount=Decimal("200.00"),
            requested_by=new_id(),
            decided_by=new_id(),
            decided_at=NOW,
            decision_note="Income certificate verified",
        )
        job = BulkJob(
            organisation_id=org,
            fee_structure_id=structure.id,
            instalment=1,
            status="completed",
            requested=1,
            errors=[{"person_id": person_id, "message": "an invoice needs at least one line with an amount"}],
        )
        db.add_all([receipt, refund, concession, job])
        db.flush()
        for entity, row in (("invoice", by_structure), ("payment", cheque), ("concession", concession)):
            db.add(
                AuditEntry(organisation_id=org, action=f"{entity}.x", entity=entity, entity_id=row.id, occurred_at=NOW)
            )
        db.commit()
        return {
            "invoice": by_structure.id,
            "adhoc": adhoc.id,
            "cheque": cheque.id,
            "online": online.id,
            "receipt": receipt.id,
            "refund": refund.id,
            "concession": concession.id,
            "job": job.id,
        }


def _snapshot(org: str) -> dict[str, list[dict]]:
    """Every row of the organisation in the personal tables, as plain values."""
    with organisation_scope(org), SessionLocal() as db:
        out = {}
        for model in PERSONAL:
            q = select(model).where(model.organisation_id == org).order_by(model.id)
            out[model.__tablename__] = [
                {c.name: getattr(r, c.name) for c in model.__table__.columns} for r in db.scalars(q)
            ]
        return out


def _of(snapshot: dict[str, list[dict]], person_id: str, rows: dict[str, str]) -> dict[str, list[dict]]:
    """Only the rows `_seed` made for one person (by row id)."""
    own = set(rows.values())
    out = {}
    for table, items in snapshot.items():
        out[table] = [r for r in items if r["id"] in own or r.get("invoice_id") in own or r.get("entity_id") in own]
    return out


def _event(name: str, org: str | None, payload: dict, event_id: str | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        id=event_id or new_id(),
        name=name,
        organisation_id=org,
        payload=payload,
        occurred_at=utcnow(),
        version=1,
        actor=None,
    )


def _deliver(event: SimpleNamespace) -> None:
    """As the relay does: the event's organisation scope, the handler, then commit."""
    with organisation_scope(event.organisation_id), SessionLocal() as db:
        db.info["organisation_id"] = event.organisation_id
        CONSUMERS[event.name](db, event)
        db.commit()


def _person_event(org: str, person_id: str, user_id: str | None = None, event_id: str | None = None):
    payload = {
        "organisation_id": org,
        "person_id": person_id,
        "identity_user_id": user_id,
        "erased_at": NOW.isoformat(),
    }
    return _event(PERSON_ERASED, org, payload, event_id)


def _export(org: str, ids: set[str]) -> dict[str, list[dict]]:
    with organisation_scope(org), SessionLocal() as db:
        db.info["organisation_id"] = org
        return personal_data.export(db, org, ids)


def test_both_events_are_consumed_and_the_entry_points_declared():
    assert set(CONSUMERS) == {USER_ERASED, PERSON_ERASED}
    project = tomllib.loads((Path(__file__).resolve().parents[1] / "pyproject.toml").read_text())["project"]
    points = project["entry-points"]
    assert points["eos.event_consumers"] == {"fees-accounts": "eos_fees_accounts.application.consumers:CONSUMERS"}
    assert points["eos.person_data"] == {"fees-accounts": "eos_fees_accounts.personal_data:PERSON_DATA"}
    assert personal_data.PERSON_DATA["tables"] == [t.name for t in TABLES]
    assert personal_data.PERSON_DATA["export"] is personal_data.export


@pytest.mark.parametrize("event_name", [USER_ERASED, PERSON_ERASED])
def test_erasure_anonymises_the_person_and_keeps_what_the_law_requires(client, event_name):
    org = new_id()
    person, other = new_id(), new_id()
    rows = _seed(org, person, "Asha Rao")
    other_rows = _seed(org, other, "Ravi Kumar")
    before = _snapshot(org)

    if event_name == USER_ERASED:
        event = _event(USER_ERASED, org, {"user_id": person, "erased_at": NOW.isoformat()})
    else:
        event = _person_event(org, person)
    _deliver(event)
    after = _snapshot(org)

    # Another person of the same organisation: every row unchanged.
    assert _of(after, other, other_rows) == _of(before, other, other_rows)

    mine = _of(after, person, rows)
    invoices = {r["id"]: r for r in mine[Invoice.__tablename__]}
    assert {r["person_name"] for r in invoices.values()} == {"Erased person"}
    assert all(r["cancel_reason"] is None for r in invoices.values())
    assert invoices[rows["invoice"]]["title"] == "BSc 2026-27: Term 1"  # a structure's name says nothing about them
    assert invoices[rows["adhoc"]]["title"] == "Tuition"  # typed text falls back to the fee head
    assert {r["description"] for r in mine[InvoiceLine.__tablename__]} == {"Tuition"}
    for r in mine[Payment.__tablename__]:
        assert (r["instrument_number"], r["bank_name"], r["note"], r["void_reason"]) == (None, None, None, None)
    assert {r["reason"] for r in mine[Refund.__tablename__]} == {"[erased]"}
    for r in mine[Concession.__tablename__]:
        assert (r["reason"], r["document_id"], r["decision_note"]) == ("[erased]", None, None)

    # What GST and accounting law keeps: ids, numbers, amounts, dates, status, fee heads, references.
    kept = {
        Invoice: ("person_id", "number", "total", "paid_total", "status", "due_date", "issued_at", "fee_structure_id"),
        InvoiceLine: ("fee_head_id", "fee_head_name", "amount"),
        Payment: ("person_id", "amount", "refunded_amount", "mode", "status", "paid_on", "gateway_reference"),
        Receipt: ("person_id", "number", "amount", "status", "issued_at", "document_id"),
        Refund: ("person_id", "amount", "status", "mode", "gateway_refund_id", "completed_at"),
        Concession: ("person_id", "kind", "amount", "status", "approved_amount", "requested_by", "decided_by"),
        BulkJob: ("errors",),
        AuditEntry: ("actor", "action", "entity", "entity_id", "occurred_at"),
    }
    was = _of(before, person, rows)
    for model, columns in kept.items():
        table = model.__tablename__
        assert len(mine[table]) == len(was[table]) > 0, table  # nothing deleted
        assert [{c: r[c] for c in columns} for r in mine[table]] == [{c: r[c] for c in columns} for r in was[table]]
    assert {r["person_id"] for r in mine[Invoice.__tablename__]} == {person}


def test_replaying_the_event_or_erasing_again_changes_nothing_more(client):
    org = new_id()
    person, user = new_id(), new_id()
    _seed(org, person, "Asha Rao")
    _seed(org, user, "Asha Rao")  # fees raised on her account before student-information knew her
    event = _person_event(org, person, user)
    _deliver(event)
    once = _snapshot(org)
    assert {r["person_name"] for r in once[Invoice.__tablename__]} == {"Erased person"}  # both ids erased

    _deliver(event)  # the same event again (at-least-once delivery)
    _deliver(_event(USER_ERASED, org, {"user_id": user, "erased_at": NOW.isoformat()}))  # a second erasure
    assert _snapshot(org) == once
    with organisation_scope(org), SessionLocal() as db:
        db.info["organisation_id"] = org
        assert set(personal_data.erase(db, org, {person, user}).values()) == {0}


def test_another_organisation_is_never_touched(client):
    org_a, org_b = new_id(), new_id()
    person = new_id()
    _seed(org_a, person, "Asha Rao")
    before = _snapshot(org_a)

    _deliver(_person_event(org_b, person, person))
    _deliver(_event(USER_ERASED, org_b, {"user_id": person, "erased_at": NOW.isoformat()}))
    assert _snapshot(org_a) == before
    exported = _export(org_b, {person})
    assert set(exported) == {t.name for t in TABLES} and not any(exported.values())


def test_export_holds_only_the_persons_rows_and_after_erasure_what_remains(client):
    org = new_id()
    person, other = new_id(), new_id()
    rows = _seed(org, person, "Asha Rao")
    other_rows = _seed(org, other, "Ravi Kumar")
    # One bulk job that failed for both: the export shows only the person's own entry.
    with organisation_scope(org), SessionLocal() as db:
        db.info["organisation_id"] = org
        shared = db.get(BulkJob, rows["job"])
        shared.errors = [*shared.errors, {"person_id": other, "message": "no lines"}]
        db.commit()

    data = _export(org, {person})
    assert set(data) == {t.name for t in TABLES}
    for table in ("invoice", "payment", "receipt", "refund", "concession"):
        assert len(data[f"fees_accounts_{table}"]) == {"invoice": 2, "payment": 2}.get(table, 1), table
        assert {r["person_id"] for r in data[f"fees_accounts_{table}"]} == {person}, table
    own_invoices = {rows["invoice"], rows["adhoc"]}
    assert {r["invoice_id"] for r in data["fees_accounts_invoice_line"]} == own_invoices
    assert [e["person_id"] for job in data["fees_accounts_bulk_job"] for e in job["errors"]] == [person]
    assert {r["entity_id"] for r in data["fees_accounts_audit_entry"]} == {
        rows["invoice"],
        rows["cheque"],
        rows["concession"],
    }
    for table in ("fee_head", "fee_structure", "number_sequence", "collection_target", "settings"):
        assert data[f"fees_accounts_{table}"] == []
    flat = repr(data)
    assert "Asha Rao" in flat and "Ravi Kumar" not in flat and other not in flat
    assert not set(other_rows.values()) & {r["id"] for rs in data.values() for r in rs}
    assert data["fees_accounts_invoice"][0]["total"] in ("1000.00", "250.00")  # JSON-ready: decimals as strings
    assert isinstance(data["fees_accounts_invoice"][0]["issued_at"], str)

    _deliver(_event(USER_ERASED, org, {"user_id": person, "erased_at": NOW.isoformat()}))
    after = _export(org, {person})
    assert len(after["fees_accounts_invoice"]) == 2  # kept, amounts and numbers intact
    assert {r["person_name"] for r in after["fees_accounts_invoice"]} == {"Erased person"}
    flat = repr(after)
    for gone in ("Asha Rao", "Canara", "000123", "lakh", "health", "Income certificate", "bounced"):
        assert gone not in flat, gone


def test_an_event_without_organisation_does_nothing_and_a_malformed_id_raises(client):
    org = new_id()
    person = new_id()
    _seed(org, person, "Asha Rao")
    before = _snapshot(org)
    with SessionLocal() as db:
        CONSUMERS[USER_ERASED](db, _event(USER_ERASED, None, {"user_id": person}))
        CONSUMERS[PERSON_ERASED](db, _event(PERSON_ERASED, None, {"person_id": person}))
    assert _snapshot(org) == before
    for event in (
        _event(USER_ERASED, org, {"user_id": "not-a-uuid"}),
        _event(USER_ERASED, org, {}),
        _event(PERSON_ERASED, org, {"person_id": person, "identity_user_id": "nope"}),
    ):
        with pytest.raises(ValueError), organisation_scope(org), SessionLocal() as db:
            CONSUMERS[event.name](db, event)
    assert _snapshot(org) == before
