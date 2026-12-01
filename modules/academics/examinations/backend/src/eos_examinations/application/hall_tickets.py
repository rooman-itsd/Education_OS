"""Use cases for hall tickets (docs/prd.md FR-8, contracts/openapi.yaml): issueHallTickets, listHallTickets, withholdHallTicket,
revokeHallTicket, listMyHallTickets and getHallTicketReport. They share the conventions of application/service.py (one
transaction wrapper, one audit writer, one clock): rules first, an audit entry per state change, the contract's event, one
commit.

Decisions (issue #325):
- A ticket belongs to a student and a cycle and lists the student's `eligible` papers of the cycle. At most one ticket per
  student and cycle is current (issued or withheld); a revoked one is kept, final, and issuing again makes a new ticket.
- Issuing needs the cycle not yet published (409 `cycle_results_published`) and is serialised by the locked cycle row. A student
  with an issued ticket whose papers still match is left alone (a repeat issues nothing); one whose eligible papers changed gets
  the new list and is announced again; a withheld ticket is issued again. Students with only `pending` candidacies are counted
  under `skipped_pending`, those with none eligible under `skipped_no_eligible_paper`.
- Withholding and revoking are manual decisions with a mandatory reason (500 characters): no dues or other source decides them
  here (the fees-accounts `GET /dues` is not called from this module, see docs/reviewer-decisions.md section 18). Repeating a
  withhold or revoke that already holds returns the ticket unchanged and audits nothing; a revoked ticket is not withheld and an
  issued one is the only one that can be withheld.
- The ticket file belongs in `platform/documents`, whose client is not in `packages/sdk` yet: `document_id` stays null and the
  `hall-ticket.issued` event carries it as optional until the file is stored (docs/reviewer-decisions.md section 18).
- Students read their own tickets (`GET /me/hall-tickets`), matched on the person id the caller's account is linked to, as for the exam schedule."""

from __future__ import annotations

from collections import defaultdict

from sqlalchemy.orm import Session

from ..domain.values import require_id, require_text
from ..infrastructure import repository as repo
from ..infrastructure.models import CandidateRow, ExamCycleRow, HallTicketRow, iso
from . import candidates as cnd
from . import service as base
from .access import Actor
from .errors import ExaminationsError, not_found

ISSUED, WITHHELD, REVOKED = "issued", "withheld", "revoked"  # contract HallTicketStatus
HALL_TICKET_STATUSES = (ISSUED, WITHHELD, REVOKED)
CURRENT = (ISSUED, WITHHELD)
ELIGIBLE, PENDING = "eligible", "pending"
REASON_MAX = 500
ACTIVE_CYCLES = ("scheduled", "in_progress")


def ticket_body(row: HallTicketRow) -> dict:
    """components.schemas.HallTicket."""
    return {
        "id": row.id,
        "organisation_id": row.organisation_id,
        "exam_cycle_id": row.exam_cycle_id,
        "student_id": row.student_id,
        "status": row.status,
        "exam_paper_ids": row.exam_paper_ids,
        "document_id": row.document_id,
        "reason": row.reason,
        "issued_at": iso(row.issued_at),
    }


def _require_open(cycle: ExamCycleRow) -> None:
    if cycle.status in repo.PUBLISHED_CYCLE_STATUSES:
        raise ExaminationsError(
            409,
            "cycle_results_published",
            f"the cycle is {cycle.status}, so hall tickets no longer change",
            status=cycle.status,
        )


def _current_tickets(db: Session, exam_cycle_id: str) -> dict[str, HallTicketRow]:
    query = repo.q(db, HallTicketRow).where(
        HallTicketRow.exam_cycle_id == exam_cycle_id, HallTicketRow.status.in_(CURRENT)
    )
    return {t.student_id: t for t in db.scalars(query)}


def _candidacies(db: Session, exam_cycle_id: str) -> dict[str, list[CandidateRow]]:
    grouped: dict[str, list[CandidateRow]] = defaultdict(list)
    for c in db.scalars(repo.q(db, CandidateRow).where(CandidateRow.exam_cycle_id == exam_cycle_id)):
        grouped[c.student_id].append(c)
    return grouped


def _publish_issued(db: Session, actor: Actor, row: HallTicketRow) -> None:
    payload = {
        "hall_ticket_id": row.id,
        "exam_cycle_id": row.exam_cycle_id,
        "student_id": row.student_id,
        "exam_paper_ids": row.exam_paper_ids,
        "issued_at": iso(row.issued_at),
    }
    if row.document_id is not None:
        payload["document_id"] = row.document_id
    base._publish(db, actor, "hall-ticket.issued", payload)


@base.transactional
def issue_hall_tickets(db: Session, actor: Actor, exam_cycle_id: str, body: object) -> dict:
    """FR-8: tickets for the students of the cycle (or the named ones) with at least one eligible paper."""
    cycle = cnd._cycle_or_404(db, base._domain(require_id, exam_cycle_id, "exam_cycle_id"), lock=True)
    data = base._object({} if body is None else body, "body", ("student_ids",))
    named: set[str] | None = None
    if "student_ids" in data:
        ids = data["student_ids"]
        if not isinstance(ids, list):
            raise base.invalid("invalid_student_ids", "student_ids must be a list", "student_ids")
        named = {base._domain(require_id, v, "student_ids") for v in ids}
    _require_open(cycle)
    candidacies = _candidacies(db, cycle.id)
    current = _current_tickets(db, cycle.id)
    now = base.clock()
    issued = skipped_none = skipped_pending = 0
    for student_id in sorted(named if named is not None else candidacies):
        rows = candidacies.get(student_id, [])
        papers = sorted(c.exam_paper_id for c in rows if c.eligibility_status == ELIGIBLE)
        if not papers:
            if rows and all(c.eligibility_status == PENDING for c in rows):
                skipped_pending += 1
            else:
                skipped_none += 1
            continue
        ticket = current.get(student_id)
        if ticket is not None and ticket.status == ISSUED and ticket.exam_paper_ids == papers:
            continue  # nothing changed: a repeat issues nothing
        before = None if ticket is None else {"status": ticket.status, "exam_paper_ids": ticket.exam_paper_ids}
        if ticket is None:
            ticket = HallTicketRow(organisation_id=actor.organisation_id, exam_cycle_id=cycle.id, student_id=student_id)
            db.add(ticket)
        ticket.status, ticket.exam_paper_ids, ticket.reason, ticket.issued_at = ISSUED, papers, None, now
        ticket.issued_by = actor.user_id
        base._audit(
            db,
            actor,
            "hall_ticket.issued",
            "hall_ticket",
            ticket,
            before=before,
            after={"status": ISSUED, "exam_paper_ids": papers},
        )
        _publish_issued(db, actor, ticket)
        issued += 1
    db.commit()
    body_out = {"exam_cycle_id": cycle.id, "issued": issued, "skipped_no_eligible_paper": skipped_none}
    if skipped_pending:
        body_out["skipped_pending"] = skipped_pending
    return body_out


def _reason(body: object) -> str:
    data = base._object(body, "body", ("reason",))
    return base._domain(require_text, data.get("reason"), "reason", max_length=REASON_MAX)


def _locked_ticket(db: Session, hall_ticket_id: str) -> tuple[HallTicketRow, ExamCycleRow]:
    checked = base._domain(require_id, hall_ticket_id, "hall_ticket_id")
    row = repo.get(db, HallTicketRow, checked)
    if row is None:
        raise not_found("hall_ticket_not_found", "hall ticket not found")
    cycle = cnd._cycle_or_404(db, row.exam_cycle_id, lock=True)
    db.refresh(row)  # re-read under the cycle lock: a concurrent change may have moved it
    return row, cycle


@base.transactional
def withhold_hall_ticket(db: Session, actor: Actor, hall_ticket_id: str, body: object) -> dict:
    """FR-8: an issued ticket is withheld, with a reason, and can be issued again. A repeat changes nothing."""
    reason = _reason(body)
    row, cycle = _locked_ticket(db, hall_ticket_id)
    if row.status == WITHHELD:
        return ticket_body(row)
    if row.status == REVOKED:
        raise ExaminationsError(
            409, "invalid_status_transition", "a revoked ticket is final", status=row.status, allowed=None
        )
    _require_open(cycle)
    now = base.clock()
    row.status, row.reason = WITHHELD, reason
    base._audit(
        db,
        actor,
        "hall_ticket.withheld",
        "hall_ticket",
        row,
        before={"status": ISSUED},
        after={"status": WITHHELD},
        reason=reason,
    )
    base._publish(
        db,
        actor,
        "hall-ticket.withheld",
        {
            "hall_ticket_id": row.id,
            "exam_cycle_id": row.exam_cycle_id,
            "student_id": row.student_id,
            "reason": reason,
            "withheld_at": iso(now),
        },
    )
    db.commit()
    return ticket_body(row)


@base.transactional
def revoke_hall_ticket(db: Session, actor: Actor, hall_ticket_id: str, body: object) -> dict:
    """FR-8: a ticket, issued or withheld, is revoked with a reason. Final; a repeat changes nothing."""
    reason = _reason(body)
    row, cycle = _locked_ticket(db, hall_ticket_id)
    if row.status == REVOKED:
        return ticket_body(row)
    _require_open(cycle)
    before = row.status
    now = base.clock()
    row.status, row.reason = REVOKED, reason
    base._audit(
        db,
        actor,
        "hall_ticket.revoked",
        "hall_ticket",
        row,
        before={"status": before},
        after={"status": REVOKED},
        reason=reason,
    )
    base._publish(
        db,
        actor,
        "hall-ticket.revoked",
        {
            "hall_ticket_id": row.id,
            "exam_cycle_id": row.exam_cycle_id,
            "student_id": row.student_id,
            "reason": reason,
            "revoked_at": iso(now),
        },
    )
    db.commit()
    return ticket_body(row)


def list_hall_tickets(
    db: Session,
    actor: Actor,
    exam_cycle_id: str | None,
    student_id: str | None,
    status: str | None,
    limit: int,
    offset: int,
) -> dict:
    query = repo.q(db, HallTicketRow)
    for column, value, field in (
        (HallTicketRow.exam_cycle_id, exam_cycle_id, "exam_cycle_id"),
        (HallTicketRow.student_id, student_id, "student_id"),
    ):
        if (checked := base._optional_id(value, field)) is not None:
            query = query.where(column == checked)
    if (state := base._optional_choice(status, "status", HALL_TICKET_STATUSES)) is not None:
        query = query.where(HallTicketRow.status == state)
    rows, total = repo.page(
        db, query, [HallTicketRow.exam_cycle_id, HallTicketRow.student_id, HallTicketRow.id], limit, offset
    )
    return {"items": [ticket_body(r) for r in rows], "total": total}


def list_my_hall_tickets(db: Session, actor: Actor, exam_cycle_id: str | None) -> dict:
    """The caller's own tickets, current and revoked, newest cycle first."""
    query = repo.q(db, HallTicketRow).where(HallTicketRow.student_id.in_(repo.person_ids_for_user(db, actor.user_id)))
    if (checked := base._optional_id(exam_cycle_id, "exam_cycle_id")) is not None:
        query = query.where(HallTicketRow.exam_cycle_id == checked)
    rows = db.scalars(query.order_by(HallTicketRow.exam_cycle_id, HallTicketRow.issued_at, HallTicketRow.id))
    return {"items": [ticket_body(r) for r in rows]}


def hall_ticket_report(db: Session, actor: Actor, exam_cycle_id: str | None) -> dict:
    """GET /reports/hall-tickets: per cycle, the students with an eligible paper and what became of their tickets. By default the
    cycles that are scheduled or in progress."""
    query = repo.q(db, ExamCycleRow)
    if (checked := base._optional_id(exam_cycle_id, "exam_cycle_id")) is not None:
        query = query.where(ExamCycleRow.id == checked)
    else:
        query = query.where(ExamCycleRow.status.in_(ACTIVE_CYCLES))
    items = []
    for cycle in db.scalars(query.order_by(ExamCycleRow.starts_on, ExamCycleRow.id)):
        eligible = {
            c.student_id
            for c in db.scalars(
                repo.q(db, CandidateRow).where(
                    CandidateRow.exam_cycle_id == cycle.id, CandidateRow.eligibility_status == ELIGIBLE
                )
            )
        }
        tickets = list(db.scalars(repo.q(db, HallTicketRow).where(HallTicketRow.exam_cycle_id == cycle.id)))
        current = {t.student_id: t for t in tickets if t.status in CURRENT}
        reasons: dict[str, int] = defaultdict(int)
        for t in current.values():
            if t.status == WITHHELD and t.reason:
                reasons[t.reason] += 1
        item = {
            "exam_cycle_id": cycle.id,
            "exam_cycle_name": cycle.name,
            "eligible_students": len(eligible),
            "issued": sum(1 for t in current.values() if t.status == ISSUED),
            "withheld": sum(1 for t in current.values() if t.status == WITHHELD),
            "revoked": sum(1 for t in tickets if t.status == REVOKED),
            "not_issued": len(eligible - set(current)),
        }
        if reasons:
            item["withheld_reasons"] = [{"reason": r, "count": n} for r, n in sorted(reasons.items())]
        items.append(item)
    return {"items": items}


__all__ = [
    "hall_ticket_report",
    "issue_hall_tickets",
    "list_hall_tickets",
    "list_my_hall_tickets",
    "revoke_hall_ticket",
    "withhold_hall_ticket",
]
