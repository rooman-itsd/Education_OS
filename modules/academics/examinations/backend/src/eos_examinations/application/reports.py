"""The results reports (docs/prd.md FR-16, contracts/openapi.yaml): getResultsPendingReport and getResultsSummaryReport. Both
are computed from this module's own data only.

Decisions (issue #325):
- results-pending: one row per cycle (by default the cycles in `evaluation`, or the named one) with a row per stage that still
  holds something. Paper stages count papers (`marks_entry`, `moderation`); result stages count course offerings
  (`awaiting_computation`: every paper locked and no result yet; `awaiting_approval`: results computed or department-approved;
  `awaiting_publication`: results approved). `awaiting_lock` is never reported: a paper in `moderation` has no
  "moderation complete" flag (domain/marks.py), so the two stages cannot be told apart and none is invented; its papers are
  counted under `moderation`. `oldest_since` is the time the oldest item reached its stage, from the audit trail (marks
  entry opened, marks submitted, marks locked) and the results' own approval times.
- results-summary: per course offering with published results in the cycle (by default the latest cycle that has any), the
  candidates, how many passed, the pass rate, the average percentage and the grade distribution, from the current published
  versions. `report:read-all` reads the organisation, narrowed by `department_id` (from the offering read model). A caller
  who holds only `report:read-department` gets a report with no items, as the duty list does: the caller's department is
  unknown (Q13), so nothing is shown and nothing is refused (the Department Admin dashboard needs the endpoint to answer
  200). When no cycle has published results the answer is a report with no cycle and no items, not an error."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy.orm import Session

from ..domain import papers as pap
from ..domain import results as rs
from ..infrastructure import repository as repo
from ..infrastructure.models import AuditEntry, ExamCycleRow, ExamPaperRow, OfferingRef, ResultRow, as_utc, iso
from . import service as base
from .access import REPORT_READ_ALL, Actor

EVALUATION = "evaluation"
PLACES = Decimal("0.01")


def _latest_audit(db: Session, action: str, entity_ids: list[str]) -> dict[str, datetime]:
    """The time of the latest audit entry of `action` for each entity."""
    if not entity_ids:
        return {}
    query = repo.q(db, AuditEntry).where(AuditEntry.action == action, AuditEntry.entity_id.in_(entity_ids))
    latest: dict[str, datetime] = {}
    for entry in db.scalars(query):
        at = as_utc(entry.occurred_at)
        if entry.entity_id not in latest or at > latest[entry.entity_id]:
            latest[entry.entity_id] = at
    return latest


def _oldest(moments) -> str | None:
    moments = [m for m in moments if m is not None]
    return iso(min(moments)) if moments else None


def results_pending_report(db: Session, actor: Actor, exam_cycle_id: str | None) -> dict:
    query = repo.q(db, ExamCycleRow)
    if (checked := base._optional_id(exam_cycle_id, "exam_cycle_id")) is not None:
        query = query.where(ExamCycleRow.id == checked)
    else:
        query = query.where(ExamCycleRow.status == EVALUATION)
    items = []
    for cycle in db.scalars(query.order_by(ExamCycleRow.starts_on, ExamCycleRow.id)):
        papers = list(db.scalars(repo.q(db, ExamPaperRow).where(ExamPaperRow.exam_cycle_id == cycle.id)))
        by_offering: dict[str, list[ExamPaperRow]] = defaultdict(list)
        for p in papers:
            by_offering[p.course_offering_id].append(p)
        current: dict[str, list[ResultRow]] = defaultdict(list)
        for r in db.scalars(
            repo.q(db, ResultRow).where(ResultRow.exam_cycle_id == cycle.id, ResultRow.status != rs.SUPERSEDED)
        ):
            current[r.course_offering_id].append(r)
        stages = []

        def add(stage: str, count: int, oldest: str | None, into: list = stages) -> None:
            if count:
                into.append({"stage": stage, "count": count, "oldest_since": oldest})

        entry_papers = [p for p in papers if p.status == pap.MARKS_ENTRY]
        opened = _latest_audit(db, "exam_paper.marks_entry_opened", [p.id for p in entry_papers])
        add("marks_entry", len(entry_papers), _oldest(opened.get(p.id) for p in entry_papers))
        in_moderation = [p for p in papers if p.status == pap.MODERATION]
        moderating = [p for p in in_moderation if p.moderation_completed_at is None]
        submitted = _latest_audit(db, "exam_paper.marks_submitted", [p.id for p in moderating])
        add("moderation", len(moderating), _oldest(submitted.get(p.id) for p in moderating))
        awaiting_lock = [p for p in in_moderation if p.moderation_completed_at is not None]
        completed = _latest_audit(db, "exam_paper.moderation_completed", [p.id for p in awaiting_lock])
        add("awaiting_lock", len(awaiting_lock), _oldest(completed.get(p.id) for p in awaiting_lock))
        locked_offerings = [
            o for o, ps in by_offering.items() if all(p.status == pap.LOCKED for p in ps) and not current.get(o)
        ]
        locked_at = _latest_audit(
            db, "exam_paper.marks_locked", [p.id for o in locked_offerings for p in by_offering[o]]
        )
        add(
            "awaiting_computation",
            len(locked_offerings),
            _oldest(
                max((locked_at.get(p.id) for p in by_offering[o] if locked_at.get(p.id)), default=None)
                for o in locked_offerings
            ),
        )
        approving = [
            o
            for o, rows in current.items()
            if any(r.status in (rs.COMPUTED, rs.DEPARTMENT_APPROVED, rs.PENDING_APPROVAL) for r in rows)
        ]
        add(
            "awaiting_approval",
            len(approving),
            _oldest(
                as_utc(r.created_at)
                for o in approving
                for r in current[o]
                if r.status in (rs.COMPUTED, rs.DEPARTMENT_APPROVED, rs.PENDING_APPROVAL)
            ),
        )
        publishing = [o for o, rows in current.items() if any(r.status == rs.APPROVED for r in rows)]
        add(
            "awaiting_publication",
            len(publishing),
            _oldest(as_utc(r.approved_at) for o in publishing for r in current[o] if r.status == rs.APPROVED),
        )
        items.append({"exam_cycle_id": cycle.id, "exam_cycle_name": cycle.name, "stages": stages})
    return {"items": items}


def _rate(part: int, whole: int) -> float:
    return float((Decimal(part) * 100 / Decimal(whole)).quantize(PLACES, rounding=ROUND_HALF_UP)) if whole else 0.0


def results_summary_report(db: Session, actor: Actor, exam_cycle_id: str | None, department_id: str | None) -> dict:
    department = base._optional_id(department_id, "department_id")
    if not actor.can(REPORT_READ_ALL):
        # report:read-department alone: the caller's department is unknown (Q13), so there is nothing to show for it
        return {
            "exam_cycle_id": base._optional_id(exam_cycle_id, "exam_cycle_id"),
            "department_id": department,
            "items": [],
        }
    published = repo.q(db, ResultRow).where(ResultRow.status == rs.PUBLISHED)
    if (checked := base._optional_id(exam_cycle_id, "exam_cycle_id")) is None:
        cycles = {
            c.id: c
            for c in db.scalars(
                repo.q(db, ExamCycleRow).where(
                    ExamCycleRow.id.in_(published.with_only_columns(ResultRow.exam_cycle_id).distinct())
                )
            )
        }
        latest = max(cycles.values(), key=lambda c: (c.starts_on, c.id), default=None)
        if latest is None:
            return {"exam_cycle_id": None, "department_id": department, "items": []}
        checked = latest.id
    rows = list(db.scalars(published.where(ResultRow.exam_cycle_id == checked)))
    refs = (
        {
            r.course_offering_id: r
            for r in db.scalars(
                repo.q(db, OfferingRef).where(OfferingRef.course_offering_id.in_({r.course_offering_id for r in rows}))
            )
        }
        if rows
        else {}
    )
    if (
        department is not None
    ):  # the department comes from the offering read model; an offering without one is not matched
        rows = [
            r for r in rows if r.course_offering_id in refs and refs[r.course_offering_id].department_id == department
        ]
    by_offering: dict[str, list[ResultRow]] = defaultdict(list)
    for r in rows:
        by_offering[r.course_offering_id].append(r)
    items = []
    for offering_id in sorted(by_offering):
        group = by_offering[offering_id]
        grades: dict[str, int] = defaultdict(int)
        for r in group:
            grades[r.grade] += 1
        passed = sum(1 for r in group if r.passed)
        item = {
            "course_offering_id": offering_id,
            "candidates": len(group),
            "passed": passed,
            "pass_rate": _rate(passed, len(group)),
            "average_percent": float(
                (sum((r.weighted_percent for r in group), Decimal(0)) / len(group)).quantize(
                    PLACES, rounding=ROUND_HALF_UP
                )
            ),
            "grade_distribution": [{"grade": g, "count": n} for g, n in sorted(grades.items())],
        }
        ref = refs.get(offering_id)
        if ref is not None:
            for field, value in (("course_code", ref.course_code), ("course_title", ref.course_title)):
                if value is not None:
                    item[field] = value
        items.append(item)
    return {"exam_cycle_id": checked, "department_id": department, "items": items}


__all__ = ["results_pending_report", "results_summary_report"]
