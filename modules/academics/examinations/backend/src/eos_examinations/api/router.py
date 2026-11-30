"""HTTP surface of examinations, as described in contracts/openapi.yaml. The host app mounts `router` under
/api/v1/examinations (enabling the module in the application configuration is not part of this change). Handlers only
map HTTP to the use cases in application/service.py.

Errors follow the repository's convention: a use-case refusal becomes HTTPException(status, {code, message, details}),
which FastAPI wraps as {"detail": ...}. Request bodies are read as objects and checked by the use cases, so a
malformed body is the contract's 400 with a code, not FastAPI's 422.

This batch serves the configuration and exam-cycle operations: listGradingSchemes, createGradingScheme,
getGradingScheme, replaceGradingScheme, setDefaultGradingScheme, listAssessmentSchemes, createAssessmentScheme,
getAssessmentScheme, replaceAssessmentScheme, activateAssessmentScheme, listExamCycles, createExamCycle, getExamCycle,
updateExamCycle and changeExamCycleStatus; and the paper and session operations: listExamPapers, createExamPapers,
getExamPaper, updateExamPaper, listExamSessions, scheduleExamSession, getExamSession, rescheduleExamSession and
cancelExamSession; and the duty operations: listExamDuties, assignExamDuty, cancelExamDuty and listMyDuties; and the candidate operations: listCandidates, determineEligibility and overrideCandidateEligibility; and the marks
operations: openMarksEntry, listMarks, enterMarks, submitMarks, moderateMarks and lockMarks; and the result operations: computeResults, approveResultsDepartment, approveResults,
publishResults, listResults, listMyResults and reviseResult; and the hall-ticket operations: issueHallTickets,
listHallTickets, withholdHallTicket, revokeHallTicket, listMyHallTickets and getHallTicketReport; and the result reports: getResultsPendingReport and getResultsSummaryReport."""

from __future__ import annotations

from eos_core.db import get_db
from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ..application import access as k
from ..application import candidates as cnd
from ..application import duties as dty
from ..application import hall_tickets as hlt
from ..application import marks as mks
from ..application import my_schedule as mys
from ..application import reports as rep
from ..application import results as res
from ..application import schedule as sch
from ..application import service as svc
from ..application.access import Actor
from ..application.errors import ExaminationsError
from .deps import require

router = APIRouter(tags=["examinations"])

LIMIT = Query(50, ge=1, le=200)
OFFSET = Query(0, ge=0)

# x-permission is the narrowest key; the wider key of the same action is accepted too (contracts/permissions.yaml).
ASSESSMENT_WRITE = require(k.ASSESSMENT_SCHEME_WRITE_DEPARTMENT, k.ASSESSMENT_SCHEME_WRITE_ALL)


def _run(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except ExaminationsError as e:
        raise HTTPException(e.status, e.body()) from e


# ---------------------------------------------------------------- exam cycles


@router.get("/exam-cycles")
def list_exam_cycles(
    academic_period_id: str | None = None,
    status: str | None = None,
    cycle_type: str | None = None,
    limit: int = LIMIT,
    offset: int = OFFSET,
    _: Actor = Depends(require(k.EXAM_CYCLE_READ)),
    db: Session = Depends(get_db),
):
    return _run(svc.list_exam_cycles, db, academic_period_id, status, cycle_type, limit, offset)


@router.post("/exam-cycles", status_code=201)
def create_exam_cycle(
    body: dict = Body(...), a: Actor = Depends(require(k.EXAM_CYCLE_MANAGE)), db: Session = Depends(get_db)
):
    return _run(svc.create_exam_cycle, db, a, body)


@router.get("/exam-cycles/{exam_cycle_id}")
def get_exam_cycle(exam_cycle_id: str, _: Actor = Depends(require(k.EXAM_CYCLE_READ)), db: Session = Depends(get_db)):
    return _run(svc.get_exam_cycle, db, exam_cycle_id)


@router.patch("/exam-cycles/{exam_cycle_id}")
def update_exam_cycle(
    exam_cycle_id: str,
    body: dict = Body(...),
    a: Actor = Depends(require(k.EXAM_CYCLE_MANAGE)),
    db: Session = Depends(get_db),
):
    return _run(svc.update_exam_cycle, db, a, exam_cycle_id, body)


@router.post("/exam-cycles/{exam_cycle_id}/status")
def change_exam_cycle_status(
    exam_cycle_id: str,
    body: dict = Body(...),
    a: Actor = Depends(require(k.EXAM_CYCLE_MANAGE)),
    db: Session = Depends(get_db),
):
    return _run(svc.change_exam_cycle_status, db, a, exam_cycle_id, body)


# ---------------------------------------------------------------- assessment schemes


@router.get("/assessment-schemes")
def list_assessment_schemes(
    course_offering_id: str | None = None,
    status: str | None = None,
    limit: int = LIMIT,
    offset: int = OFFSET,
    _: Actor = Depends(require(k.ASSESSMENT_SCHEME_READ)),
    db: Session = Depends(get_db),
):
    return _run(svc.list_assessment_schemes, db, course_offering_id, status, limit, offset)


@router.post("/assessment-schemes", status_code=201)
def create_assessment_scheme(
    body: dict = Body(...), a: Actor = Depends(ASSESSMENT_WRITE), db: Session = Depends(get_db)
):
    return _run(svc.create_assessment_scheme, db, a, body)


@router.get("/assessment-schemes/{assessment_scheme_id}")
def get_assessment_scheme(
    assessment_scheme_id: str, _: Actor = Depends(require(k.ASSESSMENT_SCHEME_READ)), db: Session = Depends(get_db)
):
    return _run(svc.get_assessment_scheme, db, assessment_scheme_id)


@router.put("/assessment-schemes/{assessment_scheme_id}")
def replace_assessment_scheme(
    assessment_scheme_id: str,
    body: dict = Body(...),
    a: Actor = Depends(ASSESSMENT_WRITE),
    db: Session = Depends(get_db),
):
    return _run(svc.replace_assessment_scheme, db, a, assessment_scheme_id, body)


@router.post("/assessment-schemes/{assessment_scheme_id}/activate")
def activate_assessment_scheme(
    assessment_scheme_id: str, a: Actor = Depends(ASSESSMENT_WRITE), db: Session = Depends(get_db)
):
    return _run(svc.activate_assessment_scheme, db, a, assessment_scheme_id)


# ---------------------------------------------------------------- grading schemes


@router.get("/grading-schemes")
def list_grading_schemes(_: Actor = Depends(require(k.GRADING_SCHEME_READ)), db: Session = Depends(get_db)):
    return _run(svc.list_grading_schemes, db)


@router.post("/grading-schemes", status_code=201)
def create_grading_scheme(
    body: dict = Body(...), a: Actor = Depends(require(k.GRADING_SCHEME_MANAGE)), db: Session = Depends(get_db)
):
    return _run(svc.create_grading_scheme, db, a, body)


@router.get("/grading-schemes/{grading_scheme_id}")
def get_grading_scheme(
    grading_scheme_id: str, _: Actor = Depends(require(k.GRADING_SCHEME_READ)), db: Session = Depends(get_db)
):
    return _run(svc.get_grading_scheme, db, grading_scheme_id)


@router.put("/grading-schemes/{grading_scheme_id}")
def replace_grading_scheme(
    grading_scheme_id: str,
    body: dict = Body(...),
    a: Actor = Depends(require(k.GRADING_SCHEME_MANAGE)),
    db: Session = Depends(get_db),
):
    return _run(svc.replace_grading_scheme, db, a, grading_scheme_id, body)


@router.post("/grading-schemes/{grading_scheme_id}/set-default")
def set_default_grading_scheme(
    grading_scheme_id: str, a: Actor = Depends(require(k.GRADING_SCHEME_MANAGE)), db: Session = Depends(get_db)
):
    return _run(svc.set_default_grading_scheme, db, a, grading_scheme_id)


# ---------------------------------------------------------------- papers


@router.get("/papers")
def list_exam_papers(
    exam_cycle_id: str | None = None,
    course_offering_id: str | None = None,
    department_id: str | None = None,
    status: str | None = None,
    limit: int = LIMIT,
    offset: int = OFFSET,
    a: Actor = Depends(require(k.PAPER_READ_ASSIGNED)),
    db: Session = Depends(get_db),
):
    return _run(sch.list_exam_papers, db, a, exam_cycle_id, course_offering_id, department_id, status, limit, offset)


@router.post("/papers", status_code=201)
def create_exam_papers(
    body: dict = Body(...), a: Actor = Depends(require(k.PAPER_MANAGE)), db: Session = Depends(get_db)
):
    return _run(sch.create_exam_papers, db, a, body)


@router.get("/papers/{exam_paper_id}")
def get_exam_paper(
    exam_paper_id: str, a: Actor = Depends(require(k.PAPER_READ_ASSIGNED)), db: Session = Depends(get_db)
):
    return _run(sch.get_exam_paper, db, a, exam_paper_id)


@router.patch("/papers/{exam_paper_id}")
def update_exam_paper(
    exam_paper_id: str,
    body: dict = Body(...),
    a: Actor = Depends(require(k.PAPER_MANAGE)),
    db: Session = Depends(get_db),
):
    return _run(sch.update_exam_paper, db, a, exam_paper_id, body)


# ---------------------------------------------------------------- sessions


@router.get("/sessions")
def list_exam_sessions(
    exam_cycle_id: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    course_offering_id: str | None = None,
    status: str | None = None,
    limit: int = LIMIT,
    offset: int = OFFSET,
    _: Actor = Depends(require(k.SESSION_READ)),
    db: Session = Depends(get_db),
):
    return _run(
        sch.list_exam_sessions, db, exam_cycle_id, date_from, date_to, course_offering_id, status, limit, offset
    )


@router.post("/sessions", status_code=201)
def schedule_exam_session(
    body: dict = Body(...), a: Actor = Depends(require(k.SESSION_MANAGE)), db: Session = Depends(get_db)
):
    return _run(sch.schedule_exam_session, db, a, body)


@router.get("/sessions/{exam_session_id}")
def get_exam_session(exam_session_id: str, _: Actor = Depends(require(k.SESSION_READ)), db: Session = Depends(get_db)):
    return _run(sch.get_exam_session, db, exam_session_id)


@router.patch("/sessions/{exam_session_id}")
def reschedule_exam_session(
    exam_session_id: str,
    body: dict = Body(...),
    a: Actor = Depends(require(k.SESSION_MANAGE)),
    db: Session = Depends(get_db),
):
    return _run(sch.reschedule_exam_session, db, a, exam_session_id, body)


@router.post("/sessions/{exam_session_id}/cancel")
def cancel_exam_session(
    exam_session_id: str,
    body: dict = Body(...),
    a: Actor = Depends(require(k.SESSION_MANAGE)),
    db: Session = Depends(get_db),
):
    return _run(sch.cancel_exam_session, db, a, exam_session_id, body)


# ---------------------------------------------------------------- duties


@router.get("/duties")
def list_exam_duties(
    exam_cycle_id: str | None = None,
    staff_id: str | None = None,
    duty_type: str | None = None,
    exam_session_id: str | None = None,
    exam_paper_id: str | None = None,
    status: str | None = None,
    limit: int = LIMIT,
    offset: int = OFFSET,
    a: Actor = Depends(require(k.DUTY_READ_DEPARTMENT, k.DUTY_READ_ALL)),
    db: Session = Depends(get_db),
):
    return _run(
        dty.list_exam_duties,
        db,
        a,
        exam_cycle_id,
        staff_id,
        duty_type,
        exam_session_id,
        exam_paper_id,
        status,
        limit,
        offset,
    )


@router.post("/duties", status_code=201)
def assign_exam_duty(body: dict = Body(...), a: Actor = Depends(require(k.DUTY_ASSIGN)), db: Session = Depends(get_db)):
    return _run(dty.assign_exam_duty, db, a, body)


@router.post("/duties/{exam_duty_id}/cancel")
def cancel_exam_duty(
    exam_duty_id: str,
    body: dict = Body(...),
    a: Actor = Depends(require(k.DUTY_ASSIGN)),
    db: Session = Depends(get_db),
):
    return _run(dty.cancel_exam_duty, db, a, exam_duty_id, body)


@router.get("/me/duties")
def list_my_duties(
    include_past: str | None = None,
    a: Actor = Depends(require(k.DUTY_READ_OWN)),
    db: Session = Depends(get_db),
):
    return _run(dty.list_my_duties, db, a, include_past)


@router.get("/candidates")
def list_candidates(
    exam_cycle_id: str | None = None,
    exam_paper_id: str | None = None,
    course_offering_id: str | None = None,
    student_id: str | None = None,
    eligibility_status: str | None = None,
    reason_code: str | None = None,
    limit: int = LIMIT,
    offset: int = OFFSET,
    a: Actor = Depends(require(k.CANDIDATE_READ_DEPARTMENT)),
    db: Session = Depends(get_db),
):
    return _run(
        cnd.list_candidates,
        db,
        a,
        exam_cycle_id,
        exam_paper_id,
        course_offering_id,
        student_id,
        eligibility_status,
        reason_code,
        limit,
        offset,
    )


@router.post("/exam-cycles/{exam_cycle_id}/eligibility-runs")
def determine_eligibility(
    exam_cycle_id: str,
    body: dict | None = Body(default=None),
    a: Actor = Depends(require(k.CANDIDATE_DETERMINE)),
    db: Session = Depends(get_db),
):
    return _run(cnd.determine_eligibility, db, a, exam_cycle_id, body)


@router.patch("/candidates/{candidate_id}")
def override_candidate_eligibility(
    candidate_id: str,
    body: dict = Body(...),
    a: Actor = Depends(require(k.CANDIDATE_OVERRIDE)),
    db: Session = Depends(get_db),
):
    return _run(cnd.override_candidate_eligibility, db, a, candidate_id, body)


@router.get("/me/exam-schedule")
def get_my_exam_schedule(
    date_from: str | None = None,
    a: Actor = Depends(require(k.SESSION_READ_OWN)),
    db: Session = Depends(get_db),
):
    return _run(mys.my_exam_schedule, db, a, date_from)


# ---------------------------------------------------------------- marks


@router.get("/papers/{exam_paper_id}/marks")
def list_marks(
    exam_paper_id: str,
    a: Actor = Depends(require(k.MARKS_READ_ASSIGNED)),
    db: Session = Depends(get_db),
):
    return _run(mks.list_marks, db, a, exam_paper_id)


@router.put("/papers/{exam_paper_id}/marks")
def enter_marks(
    exam_paper_id: str,
    body: dict = Body(...),
    a: Actor = Depends(require(k.MARKS_ENTER_ASSIGNED)),
    db: Session = Depends(get_db),
):
    return _run(mks.enter_marks, db, a, exam_paper_id, body)


@router.post("/papers/{exam_paper_id}/marks-entry")
def open_marks_entry(
    exam_paper_id: str,
    a: Actor = Depends(require(k.PAPER_MANAGE)),
    db: Session = Depends(get_db),
):
    return _run(mks.open_marks_entry, db, a, exam_paper_id)


@router.post("/papers/{exam_paper_id}/marks/submit")
def submit_marks(
    exam_paper_id: str,
    a: Actor = Depends(require(k.MARKS_ENTER_ASSIGNED)),
    db: Session = Depends(get_db),
):
    return _run(mks.submit_marks, db, a, exam_paper_id)


@router.post("/papers/{exam_paper_id}/moderation")
def moderate_marks(
    exam_paper_id: str,
    body: dict = Body(...),
    a: Actor = Depends(require(k.MARKS_MODERATE_ASSIGNED)),
    db: Session = Depends(get_db),
):
    return _run(mks.moderate_marks, db, a, exam_paper_id, body)


@router.post("/papers/{exam_paper_id}/lock")
def lock_marks(
    exam_paper_id: str,
    a: Actor = Depends(require(k.MARKS_LOCK)),
    db: Session = Depends(get_db),
):
    return _run(mks.lock_marks, db, a, exam_paper_id)


# ---------------------------------------------------------------- results


@router.post("/exam-cycles/{exam_cycle_id}/results/compute")
def compute_results(
    exam_cycle_id: str,
    body: dict | None = Body(None),
    a: Actor = Depends(require(k.RESULT_COMPUTE)),
    db: Session = Depends(get_db),
):
    return _run(res.compute_results, db, a, exam_cycle_id, body)


@router.post("/exam-cycles/{exam_cycle_id}/results/approve-department")
def approve_results_department(
    exam_cycle_id: str,
    body: dict | None = Body(None),
    a: Actor = Depends(require(k.RESULT_APPROVE_DEPARTMENT, k.RESULT_APPROVE_ALL)),
    db: Session = Depends(get_db),
):
    return _run(res.approve_results_department, db, a, exam_cycle_id, body)


@router.post("/exam-cycles/{exam_cycle_id}/results/approve")
def approve_results(
    exam_cycle_id: str,
    body: dict | None = Body(None),
    a: Actor = Depends(require(k.RESULT_APPROVE_ALL)),
    db: Session = Depends(get_db),
):
    return _run(res.approve_results, db, a, exam_cycle_id, body)


@router.post("/exam-cycles/{exam_cycle_id}/results/publish")
def publish_results(
    exam_cycle_id: str,
    body: dict | None = Body(None),
    a: Actor = Depends(require(k.RESULT_PUBLISH)),
    db: Session = Depends(get_db),
):
    return _run(res.publish_results, db, a, exam_cycle_id, body)


@router.get("/results")
def list_results(
    exam_cycle_id: str | None = None,
    course_offering_id: str | None = None,
    student_id: str | None = None,
    status: str | None = None,
    include_superseded: bool = False,
    limit: int = LIMIT,
    offset: int = OFFSET,
    a: Actor = Depends(require(k.RESULT_READ_DEPARTMENT, k.RESULT_READ_ALL)),
    db: Session = Depends(get_db),
):
    return _run(
        res.list_results,
        db,
        a,
        exam_cycle_id,
        course_offering_id,
        student_id,
        status,
        include_superseded,
        limit,
        offset,
    )


@router.get("/me/results")
def list_my_results(
    exam_cycle_id: str | None = None,
    a: Actor = Depends(require(k.RESULT_READ_OWN)),
    db: Session = Depends(get_db),
):
    return _run(res.list_my_results, db, a, exam_cycle_id)


@router.post("/results/{result_id}/revise")
def revise_result(
    result_id: str,
    body: dict = Body(...),
    a: Actor = Depends(require(k.RESULT_REVISE)),
    db: Session = Depends(get_db),
):
    return _run(res.revise_result, db, a, result_id, body)


# ---------------------------------------------------------------- hall tickets


@router.get("/hall-tickets")
def list_hall_tickets(
    exam_cycle_id: str | None = None,
    student_id: str | None = None,
    status: str | None = None,
    limit: int = LIMIT,
    offset: int = OFFSET,
    a: Actor = Depends(require(k.HALL_TICKET_READ_ALL)),
    db: Session = Depends(get_db),
):
    return _run(hlt.list_hall_tickets, db, a, exam_cycle_id, student_id, status, limit, offset)


@router.post("/exam-cycles/{exam_cycle_id}/hall-tickets")
def issue_hall_tickets(
    exam_cycle_id: str,
    body: dict | None = Body(None),
    a: Actor = Depends(require(k.HALL_TICKET_ISSUE)),
    db: Session = Depends(get_db),
):
    return _run(hlt.issue_hall_tickets, db, a, exam_cycle_id, body)


@router.post("/hall-tickets/{hall_ticket_id}/withhold")
def withhold_hall_ticket(
    hall_ticket_id: str,
    body: dict = Body(...),
    a: Actor = Depends(require(k.HALL_TICKET_WITHHOLD)),
    db: Session = Depends(get_db),
):
    return _run(hlt.withhold_hall_ticket, db, a, hall_ticket_id, body)


@router.post("/hall-tickets/{hall_ticket_id}/revoke")
def revoke_hall_ticket(
    hall_ticket_id: str,
    body: dict = Body(...),
    a: Actor = Depends(require(k.HALL_TICKET_REVOKE)),
    db: Session = Depends(get_db),
):
    return _run(hlt.revoke_hall_ticket, db, a, hall_ticket_id, body)


@router.get("/me/hall-tickets")
def list_my_hall_tickets(
    exam_cycle_id: str | None = None,
    a: Actor = Depends(require(k.HALL_TICKET_READ_OWN)),
    db: Session = Depends(get_db),
):
    return _run(hlt.list_my_hall_tickets, db, a, exam_cycle_id)


@router.get("/reports/hall-tickets")
def get_hall_ticket_report(
    exam_cycle_id: str | None = None,
    a: Actor = Depends(require(k.HALL_TICKET_READ_ALL)),
    db: Session = Depends(get_db),
):
    return _run(hlt.hall_ticket_report, db, a, exam_cycle_id)


# ---------------------------------------------------------------- result reports


@router.get("/reports/results-pending")
def get_results_pending_report(
    exam_cycle_id: str | None = None,
    a: Actor = Depends(require(k.REPORT_READ_ALL)),
    db: Session = Depends(get_db),
):
    return _run(rep.results_pending_report, db, a, exam_cycle_id)


@router.get("/reports/results-summary")
def get_results_summary_report(
    exam_cycle_id: str | None = None,
    department_id: str | None = None,
    a: Actor = Depends(require(k.REPORT_READ_DEPARTMENT, k.REPORT_READ_ALL)),
    db: Session = Depends(get_db),
):
    return _run(rep.results_summary_report, db, a, exam_cycle_id, department_id)
