"""The configuration, exam-cycle, paper and session operations (24) against contracts/openapi.yaml: the routes and their permissions are the
contract's, and every response body has the fields, types and enums the contract declares, no more and no fewer."""

import uuid
from pathlib import Path

import pytest
import yaml

pytest.importorskip("eos_core", reason="needs eos_core on PYTHONPATH (see conftest.py)")

from conftest import (  # noqa: E402
    BASE,
    assessment_body,
    cycle_body,
    grading_body,
    make_assessment,
    make_cycle,
    make_grading,
    make_papers,
    make_session,
    ok,
    session_body,
    uid,
)
from eos_examinations.api.router import router  # noqa: E402

CONTRACT = yaml.safe_load(
    (Path(__file__).resolve().parents[2] / "contracts" / "openapi.yaml").read_text(encoding="utf-8")
)
SCHEMAS = CONTRACT["components"]["schemas"]
JSON = {
    "string": str,
    "integer": int,
    "number": (int, float),
    "boolean": bool,
    "array": list,
    "object": dict,
    "null": type(None),
}
# The served operations (config, cycles, papers, sessions, duties, marks): operationId -> (method, path).
IMPLEMENTED = {
    "listGradingSchemes": ("get", "/grading-schemes"),
    "createGradingScheme": ("post", "/grading-schemes"),
    "getGradingScheme": ("get", "/grading-schemes/{grading_scheme_id}"),
    "replaceGradingScheme": ("put", "/grading-schemes/{grading_scheme_id}"),
    "setDefaultGradingScheme": ("post", "/grading-schemes/{grading_scheme_id}/set-default"),
    "listAssessmentSchemes": ("get", "/assessment-schemes"),
    "createAssessmentScheme": ("post", "/assessment-schemes"),
    "getAssessmentScheme": ("get", "/assessment-schemes/{assessment_scheme_id}"),
    "replaceAssessmentScheme": ("put", "/assessment-schemes/{assessment_scheme_id}"),
    "activateAssessmentScheme": ("post", "/assessment-schemes/{assessment_scheme_id}/activate"),
    "listExamCycles": ("get", "/exam-cycles"),
    "createExamCycle": ("post", "/exam-cycles"),
    "getExamCycle": ("get", "/exam-cycles/{exam_cycle_id}"),
    "updateExamCycle": ("patch", "/exam-cycles/{exam_cycle_id}"),
    "changeExamCycleStatus": ("post", "/exam-cycles/{exam_cycle_id}/status"),
    "listExamPapers": ("get", "/papers"),
    "createExamPapers": ("post", "/papers"),
    "getExamPaper": ("get", "/papers/{exam_paper_id}"),
    "updateExamPaper": ("patch", "/papers/{exam_paper_id}"),
    "listExamSessions": ("get", "/sessions"),
    "scheduleExamSession": ("post", "/sessions"),
    "getExamSession": ("get", "/sessions/{exam_session_id}"),
    "rescheduleExamSession": ("patch", "/sessions/{exam_session_id}"),
    "cancelExamSession": ("post", "/sessions/{exam_session_id}/cancel"),
    "listExamDuties": ("get", "/duties"),
    "assignExamDuty": ("post", "/duties"),
    "cancelExamDuty": ("post", "/duties/{exam_duty_id}/cancel"),
    "listMyDuties": ("get", "/me/duties"),
    "openMarksEntry": ("post", "/papers/{exam_paper_id}/marks-entry"),
    "listCandidates": ("get", "/candidates"),
    "determineEligibility": ("post", "/exam-cycles/{exam_cycle_id}/eligibility-runs"),
    "overrideCandidateEligibility": ("patch", "/candidates/{candidate_id}"),
    "getMyExamSchedule": ("get", "/me/exam-schedule"),
    "listMarks": ("get", "/papers/{exam_paper_id}/marks"),
    "enterMarks": ("put", "/papers/{exam_paper_id}/marks"),
    "submitMarks": ("post", "/papers/{exam_paper_id}/marks/submit"),
    "moderateMarks": ("post", "/papers/{exam_paper_id}/moderation"),
    "lockMarks": ("post", "/papers/{exam_paper_id}/lock"),
    "computeResults": ("post", "/exam-cycles/{exam_cycle_id}/results/compute"),
    "approveResultsDepartment": ("post", "/exam-cycles/{exam_cycle_id}/results/approve-department"),
    "approveResults": ("post", "/exam-cycles/{exam_cycle_id}/results/approve"),
    "publishResults": ("post", "/exam-cycles/{exam_cycle_id}/results/publish"),
    "listResults": ("get", "/results"),
    "listMyResults": ("get", "/me/results"),
    "reviseResult": ("post", "/results/{result_id}/revise"),
    "listHallTickets": ("get", "/hall-tickets"),
    "issueHallTickets": ("post", "/exam-cycles/{exam_cycle_id}/hall-tickets"),
    "withholdHallTicket": ("post", "/hall-tickets/{hall_ticket_id}/withhold"),
    "revokeHallTicket": ("post", "/hall-tickets/{hall_ticket_id}/revoke"),
    "listMyHallTickets": ("get", "/me/hall-tickets"),
    "getHallTicketReport": ("get", "/reports/hall-tickets"),
    "getResultsPendingReport": ("get", "/reports/results-pending"),
    "getResultsSummaryReport": ("get", "/reports/results-summary"),
}
WIDENED = {  # the contract's descriptions: write-all widens write-department
    "createAssessmentScheme",
    "replaceAssessmentScheme",
    "activateAssessmentScheme",
}
WRITE_ALL = "examinations:assessment-scheme:write-all"
# the marks operations that declare a 403; lockMarks declares none, but is refused for a missing key like the others (a gap)
MARKS_OPERATIONS = {"openMarksEntry", "listMarks", "enterMarks", "submitMarks", "moderateMarks"}
PAPER_READ_OPERATIONS = {
    "listExamPapers",
    "getExamPaper",
    "getMyExamSchedule",
    "listCandidates",
    "determineEligibility",
    "overrideCandidateEligibility",
    "approveResultsDepartment",
    "approveResults",
    "listResults",
}  # declare a 403 (D6; the schedule is the caller own; the candidates are the controller's)
DUTY_READ_ALL = "examinations:duty:read-all"
# The wider key an operation also accepts (the contract's descriptions name it): the route's keys are x-permission plus it.
WIDENING = {
    "createAssessmentScheme": WRITE_ALL,
    "replaceAssessmentScheme": WRITE_ALL,
    "activateAssessmentScheme": WRITE_ALL,
    "listExamDuties": DUTY_READ_ALL,
    "approveResultsDepartment": "examinations:result:approve-all",
    "listResults": "examinations:result:read-all",
    "getResultsSummaryReport": "examinations:report:read-all",
}


def resolve(schema: dict) -> dict:
    """The schema with $ref followed and allOf merged."""
    if "$ref" in schema:
        return resolve(SCHEMAS[schema["$ref"].rsplit("/", 1)[1]])
    if "allOf" in schema:
        merged: dict = {"properties": {}, "required": []}
        for part in schema["allOf"]:
            part = resolve(part)
            merged["properties"].update(part.get("properties", {}))
            merged["required"] += part.get("required", [])
            merged.update({k: v for k, v in part.items() if k not in ("properties", "required")})
        return merged
    return schema


def check(value, schema: dict, where: str = "$", *, read_only_ok: bool = True) -> None:
    schema = resolve(schema)
    types = schema.get("type")
    if types:
        allowed = types if isinstance(types, list) else [types]
        good = any(isinstance(value, JSON[t]) for t in allowed)
        if isinstance(value, bool) and "boolean" not in allowed:
            good = False
        assert good, f"{where}: {value!r} is not {allowed}"
    if "enum" in schema:
        assert value in schema["enum"], f"{where}: {value!r} not in {schema['enum']}"
    if schema.get("format") == "uuid" and isinstance(value, str):
        uuid.UUID(value)
    if schema.get("format") == "date" and isinstance(value, str):
        assert len(value) == 10
    if isinstance(value, int | float) and not isinstance(value, bool):
        if "minimum" in schema:
            assert value >= schema["minimum"], where
        if "maximum" in schema:
            assert value <= schema["maximum"], where
    if isinstance(value, dict) and "properties" in schema:
        missing = set(schema.get("required", [])) - set(value)
        assert not missing, f"{where}: missing {missing}"
        # `department_id` is readOnly and "cached from the course offering": the offering read model is not filled yet,
        # so it is not served and is not required (docs/reviewer-decisions.md).
        extra = set(value) - set(schema["properties"])
        assert not extra, f"{where}: not in the contract: {extra}"
        for key, item in value.items():
            check(item, schema["properties"][key], f"{where}.{key}")
    if isinstance(value, list) and "items" in schema:
        for i, item in enumerate(value):
            check(item, schema["items"], f"{where}[{i}]")
    if isinstance(value, list) and "minItems" in schema:
        assert len(value) >= schema["minItems"], where


def operation(operation_id: str) -> dict:
    method, path = IMPLEMENTED[operation_id]
    return CONTRACT["paths"][path][method]


def body_schema(operation_id: str, status: int) -> dict:
    return operation(operation_id)["responses"][str(status)]["content"]["application/json"]["schema"]


def test_every_implemented_route_is_a_contract_operation_with_its_x_permission():
    routes = {}
    for route in router.routes:
        for method in route.methods:
            keys = set()
            for dep in route.dependant.dependencies:
                keys |= set(getattr(dep.call, "permissions", ()))
            routes[(method.lower(), route.path)] = keys
    assert set(routes) == set(IMPLEMENTED.values())
    for operation_id, (method, path) in IMPLEMENTED.items():
        op = CONTRACT["paths"][path][method]
        assert op["operationId"] == operation_id
        expected = {op["x-permission"]} | ({WIDENING[operation_id]} if operation_id in WIDENING else set())
        assert routes[(method, path)] == expected, operation_id
        if operation_id in WIDENING:
            assert (
                WIDENING[operation_id] in op["description"]
            )  # the contract itself says the wider key widens the scope


def test_the_servers_prefix_is_the_one_the_tests_mount():
    assert BASE == CONTRACT["servers"][0]["url"]


def test_every_permission_key_the_routes_use_is_in_the_catalogue():
    catalogue = {
        p["key"]
        for p in yaml.safe_load(
            (Path(__file__).resolve().parents[2] / "contracts" / "permissions.yaml").read_text(encoding="utf-8")
        )["permissions"]
    }
    for method, path in IMPLEMENTED.values():
        assert CONTRACT["paths"][path][method]["x-permission"] in catalogue


def test_success_bodies_and_statuses_match_the_contract(client, org, h):
    grading = client.post(f"{BASE}/grading-schemes", json=grading_body(), headers=h)
    assert grading.status_code == 201 and "201" in operation("createGradingScheme")["responses"]
    check(grading.json(), body_schema("createGradingScheme", 201))
    g = grading.json()["id"]
    check(ok(client.get(f"{BASE}/grading-schemes/{g}", headers=h)), body_schema("getGradingScheme", 200))
    check(ok(client.get(f"{BASE}/grading-schemes", headers=h)), body_schema("listGradingSchemes", 200))
    check(
        ok(client.put(f"{BASE}/grading-schemes/{g}", json=grading_body("New"), headers=h)),
        body_schema("replaceGradingScheme", 200),
    )
    default = ok(client.post(f"{BASE}/grading-schemes/{g}/set-default", headers=h))
    check(default, body_schema("setDefaultGradingScheme", 200))
    assert default["is_default"] is True

    scheme = client.post(f"{BASE}/assessment-schemes", json=assessment_body(), headers=h)
    assert scheme.status_code == 201
    check(scheme.json(), body_schema("createAssessmentScheme", 201))
    a = scheme.json()["id"]
    check(ok(client.get(f"{BASE}/assessment-schemes/{a}", headers=h)), body_schema("getAssessmentScheme", 200))
    check(ok(client.get(f"{BASE}/assessment-schemes", headers=h)), body_schema("listAssessmentSchemes", 200))
    check(
        ok(
            client.put(
                f"{BASE}/assessment-schemes/{a}", json=assessment_body(scheme.json()["course_offering_id"]), headers=h
            )
        ),
        body_schema("replaceAssessmentScheme", 200),
    )
    activated = ok(client.post(f"{BASE}/assessment-schemes/{a}/activate", headers=h))
    check(activated, body_schema("activateAssessmentScheme", 200))
    assert activated["status"] == "active"

    full = cycle_body(eligibility_cutoff_date="2026-11-10", min_attendance_percent=75, check_dues=True)
    cycle = client.post(f"{BASE}/exam-cycles", json=full, headers=h)
    assert cycle.status_code == 201
    check(cycle.json(), body_schema("createExamCycle", 201))
    c = cycle.json()["id"]
    check(ok(client.get(f"{BASE}/exam-cycles/{c}", headers=h)), body_schema("getExamCycle", 200))
    check(ok(client.get(f"{BASE}/exam-cycles", headers=h)), body_schema("listExamCycles", 200))
    check(
        ok(client.patch(f"{BASE}/exam-cycles/{c}", json={"name": "N", "min_attendance_percent": None}, headers=h)),
        body_schema("updateExamCycle", 200),
    )
    moved = ok(client.post(f"{BASE}/exam-cycles/{c}/status", json={"status": "scheduled"}, headers=h))
    check(moved, body_schema("changeExamCycleStatus", 200))
    assert moved["status"] == "scheduled"


def test_an_empty_list_matches_the_contract(client, h):
    for operation_id, path in (
        ("listGradingSchemes", "/grading-schemes"),
        ("listAssessmentSchemes", "/assessment-schemes"),
        ("listExamCycles", "/exam-cycles"),
    ):
        body = ok(client.get(f"{BASE}{path}", headers=h))
        assert body == {"items": [], "total": 0}
        check(body, body_schema(operation_id, 200))


def test_error_bodies_are_the_contracts_error_response_with_declared_statuses(client, org, h):
    g = make_grading(client, h)["id"]
    a = make_assessment(client, h)
    c = make_cycle(client, h, g)["id"]
    missing = uid()
    bad_assessment = assessment_body(a["course_offering_id"], [])
    draft_weight = make_assessment(
        client, h, components=[{**assessment_body()["components"][0], "weightage_percent": 50}]
    )
    calls = {
        "createGradingScheme": [(400, client.post(f"{BASE}/grading-schemes", json={"name": "x"}, headers=h))],
        "getGradingScheme": [(404, client.get(f"{BASE}/grading-schemes/{missing}", headers=h))],
        "replaceGradingScheme": [
            (400, client.put(f"{BASE}/grading-schemes/{g}", json={"name": "x", "bands": []}, headers=h)),
            (404, client.put(f"{BASE}/grading-schemes/{missing}", json=grading_body(), headers=h)),
        ],
        "setDefaultGradingScheme": [(404, client.post(f"{BASE}/grading-schemes/{missing}/set-default", headers=h))],
        "createAssessmentScheme": [(400, client.post(f"{BASE}/assessment-schemes", json={}, headers=h))],
        "getAssessmentScheme": [(404, client.get(f"{BASE}/assessment-schemes/{missing}", headers=h))],
        "replaceAssessmentScheme": [
            (400, client.put(f"{BASE}/assessment-schemes/{a['id']}", json=bad_assessment, headers=h)),
            (404, client.put(f"{BASE}/assessment-schemes/{missing}", json=assessment_body(), headers=h)),
        ],
        "activateAssessmentScheme": [
            (404, client.post(f"{BASE}/assessment-schemes/{missing}/activate", headers=h)),
            (422, client.post(f"{BASE}/assessment-schemes/{draft_weight['id']}/activate", headers=h)),
        ],
        "createExamCycle": [
            (400, client.post(f"{BASE}/exam-cycles", json=cycle_body(ends_on="2026-01-01"), headers=h)),
            (422, client.post(f"{BASE}/exam-cycles", json=cycle_body(grading_scheme_id=missing), headers=h)),
        ],
        "getExamCycle": [(404, client.get(f"{BASE}/exam-cycles/{missing}", headers=h))],
        "updateExamCycle": [
            (400, client.patch(f"{BASE}/exam-cycles/{c}", json={"name": " "}, headers=h)),
            (404, client.patch(f"{BASE}/exam-cycles/{missing}", json={"name": "x"}, headers=h)),
        ],
        "changeExamCycleStatus": [
            (404, client.post(f"{BASE}/exam-cycles/{missing}/status", json={"status": "scheduled"}, headers=h)),
            (409, client.post(f"{BASE}/exam-cycles/{c}/status", json={"status": "closed"}, headers=h)),
        ],
    }
    ok(client.post(f"{BASE}/assessment-schemes/{a['id']}/activate", headers=h))
    calls["replaceAssessmentScheme"].append(
        (
            409,
            client.put(
                f"{BASE}/assessment-schemes/{a['id']}", json=assessment_body(a["course_offering_id"]), headers=h
            ),
        )
    )
    error = SCHEMAS["ErrorResponse"]
    for operation_id, results in calls.items():
        for status, response in results:
            assert response.status_code == status, (operation_id, response.text)
            assert str(status) in operation(operation_id)["responses"], (operation_id, status)  # declared
            check(response.json()["detail"], error, operation_id)


def test_a_409_of_updating_a_cycle_and_replacing_a_grading_scheme_is_declared_and_shaped(client, org, h):
    g = make_grading(client, h)["id"]
    c = make_cycle(client, h, g)["id"]
    ok(client.post(f"{BASE}/exam-cycles/{c}/status", json={"status": "scheduled"}, headers=h))
    ok(client.post(f"{BASE}/exam-cycles/{c}/status", json={"status": "in_progress"}, headers=h))
    r = client.patch(f"{BASE}/exam-cycles/{c}", json={"name": "late"}, headers=h)
    assert r.status_code == 409 and "409" in operation("updateExamCycle")["responses"]
    check(r.json()["detail"], SCHEMAS["ErrorResponse"])
    assert r.json()["detail"]["details"]["status"] == "in_progress"  # `details` is the contract's free object


def test_the_contract_gaps_this_batch_records():
    """Known gaps, recorded in docs/reviewer-decisions.md and the PR notes: none is worked around. The contract declares
    a 401 on every operation (test_every_operation_declares_401_and_answers_it) but a 403 only on the three assessment-scheme writes; a bad
    filter value answers 400 on both listings and an unknown status value answers 400 on changeExamCycleStatus, where
    the contract declares neither. This test fails when the contract changes, as a reminder to assert the new answers."""
    for operation_id in IMPLEMENTED:
        declared = set(operation(operation_id)["responses"])
        assert "401" in declared, operation_id
        assert ("403" in declared) == (operation_id in WIDENED | MARKS_OPERATIONS | PAPER_READ_OPERATIONS), (
            operation_id
        )  # marks declare theirs
    # papers and sessions: a bad filter on both listings, and a missing reason on cancelExamSession, answer 400 where
    # the contract declares none; an unknown cycle or paper on create and schedule is the declared 422.
    for operation_id in (
        "listExamCycles",
        "listAssessmentSchemes",
        "changeExamCycleStatus",
        "listExamPapers",
        "listExamSessions",
        "cancelExamSession",
        "listExamDuties",
        "cancelExamDuty",
    ):
        assert "400" not in operation(operation_id)["responses"], operation_id
    # duties: assign declares 400, 409 and 422 but no 404 (an unknown session or paper is a 422); cancel declares 404 and
    # 409 but no 400 (a missing reason is one); /me/duties declares only 200, so its bad include_past is a 400 too
    assert set(operation("assignExamDuty")["responses"]) == {"201", "400", "401", "409", "422"}
    assert set(operation("cancelExamDuty")["responses"]) == {"200", "401", "404", "409"}
    assert set(operation("listMyDuties")["responses"]) == {"200", "401"}
    assert "422" not in operation("updateExamCycle")["responses"]  # an unknown grading scheme there is a 400


def test_paper_and_session_bodies_and_statuses_match_the_contract(client, org, h):
    g = make_grading(client, h)["id"]
    ok(client.post(f"{BASE}/grading-schemes/{g}/set-default", headers=h))
    cycle = make_cycle(client, h)["id"]
    offering = uid()
    papers = make_papers(client, h, cycle, offering, duration_minutes=90)
    created = client.post(
        f"{BASE}/papers",
        json={"exam_cycle_id": cycle, "course_offering_id": uid(), "component_codes": ["END"]},
        headers=h,
    )
    assert created.status_code == 422  # no active scheme: declared
    for paper in papers:
        check(paper, SCHEMAS["ExamPaper"])
    check(
        {"items": papers},
        operation("createExamPapers")["responses"]["201"]["content"]["application/json"]["schema"],
    )
    p = papers[0]["id"]
    check(ok(client.get(f"{BASE}/papers/{p}", headers=h)), body_schema("getExamPaper", 200))
    check(ok(client.get(f"{BASE}/papers", headers=h)), body_schema("listExamPapers", 200))
    check(
        ok(client.patch(f"{BASE}/papers/{p}", json={"duration_minutes": 120, "title": "Paper I"}, headers=h)),
        body_schema("updateExamPaper", 200),
    )
    session = client.post(f"{BASE}/sessions", json=session_body(cycle, [x["id"] for x in papers]), headers=h)
    assert session.status_code == 201
    check(session.json(), body_schema("scheduleExamSession", 201))
    sid = session.json()["id"]
    check(ok(client.get(f"{BASE}/sessions/{sid}", headers=h)), body_schema("getExamSession", 200))
    check(ok(client.get(f"{BASE}/sessions", headers=h)), body_schema("listExamSessions", 200))
    check(
        ok(client.patch(f"{BASE}/sessions/{sid}", json={"venue_label": None, "invigilators_required": 3}, headers=h)),
        body_schema("rescheduleExamSession", 200),
    )
    cancelled = ok(client.post(f"{BASE}/sessions/{sid}/cancel", json={"reason": "flood"}, headers=h))
    check(cancelled, body_schema("cancelExamSession", 200))
    assert (cancelled["status"], cancelled["cancel_reason"]) == ("cancelled", "flood")


def test_paper_and_session_errors_are_declared_and_shaped(client, org, h):
    g = make_grading(client, h)["id"]
    cycle = make_cycle(client, h, g)["id"]
    papers = make_papers(client, h, cycle)
    ids = [x["id"] for x in papers]
    session = make_session(client, h, cycle, ids[:1])["id"]
    missing = uid()
    calls = {
        "createExamPapers": [
            (400, client.post(f"{BASE}/papers", json={}, headers=h)),
            (
                409,
                client.post(
                    f"{BASE}/papers",
                    json={
                        "exam_cycle_id": cycle,
                        "course_offering_id": papers[0]["course_offering_id"],
                        "component_codes": ["END"],
                    },
                    headers=h,
                ),
            ),
            (
                422,
                client.post(
                    f"{BASE}/papers",
                    json={"exam_cycle_id": missing, "course_offering_id": uid(), "component_codes": ["END"]},
                    headers=h,
                ),
            ),
        ],
        "getExamPaper": [(404, client.get(f"{BASE}/papers/{missing}", headers=h))],
        "updateExamPaper": [
            (400, client.patch(f"{BASE}/papers/{ids[1]}", json={"duration_minutes": 0}, headers=h)),
            (404, client.patch(f"{BASE}/papers/{missing}", json={"duration_minutes": 5}, headers=h)),
            (409, client.patch(f"{BASE}/papers/{ids[0]}", json={"duration_minutes": 5}, headers=h)),
        ],
        "scheduleExamSession": [
            (400, client.post(f"{BASE}/sessions", json={}, headers=h)),
            (409, client.post(f"{BASE}/sessions", json=session_body(cycle, ids[:1]), headers=h)),
            (422, client.post(f"{BASE}/sessions", json=session_body(cycle, [missing]), headers=h)),
        ],
        "getExamSession": [(404, client.get(f"{BASE}/sessions/{missing}", headers=h))],
        "rescheduleExamSession": [
            (400, client.patch(f"{BASE}/sessions/{session}", json={"ends_at": "2000-01-01T00:00:00+00:00"}, headers=h)),
            (404, client.patch(f"{BASE}/sessions/{missing}", json={"venue_label": "x"}, headers=h)),
        ],
        "cancelExamSession": [(404, client.post(f"{BASE}/sessions/{missing}/cancel", json={"reason": "x"}, headers=h))],
    }
    ok(client.post(f"{BASE}/sessions/{session}/cancel", json={"reason": "x"}, headers=h))
    calls["rescheduleExamSession"].append(
        (409, client.patch(f"{BASE}/sessions/{session}", json={"venue_label": "y"}, headers=h))
    )
    calls["cancelExamSession"].append(
        (409, client.post(f"{BASE}/sessions/{session}/cancel", json={"reason": "x"}, headers=h))
    )
    for operation_id, results in calls.items():
        for status, response in results:
            assert response.status_code == status, (operation_id, status, response.text)
            assert str(status) in operation(operation_id)["responses"], (operation_id, status)
            check(response.json()["detail"], SCHEMAS["ErrorResponse"], operation_id)


def test_duty_bodies_and_statuses_match_the_contract(client, org, h):
    from conftest import make_duty, make_session_for_duties

    cycle, session, paper = make_session_for_duties(client, h)
    staff = uid()
    invigilation = client.post(
        f"{BASE}/duties",
        json={"staff_id": staff, "duty_type": "invigilation", "exam_session_id": session["id"]},
        headers=h,
    )
    assert invigilation.status_code == 201
    check(invigilation.json(), body_schema("assignExamDuty", 201))
    evaluation = make_duty(client, h, staff, "evaluation", paper_id=paper["id"])
    check(evaluation, SCHEMAS["ExamDuty"])
    check(ok(client.get(f"{BASE}/duties", headers=h)), body_schema("listExamDuties", 200))
    check(
        ok(client.get(f"{BASE}/duties?staff_id={staff}&status=assigned&limit=1&offset=1", headers=h)),
        body_schema("listExamDuties", 200),
    )
    _, mine = org.user("examinations-faculty", user_id=staff)
    check(ok(client.get(f"{BASE}/me/duties", headers=mine)), body_schema("listMyDuties", 200))
    check(ok(client.get(f"{BASE}/me/duties?include_past=true", headers=mine)), body_schema("listMyDuties", 200))
    cancelled = ok(client.post(f"{BASE}/duties/{evaluation['id']}/cancel", json={"reason": "swapped"}, headers=h))
    check(cancelled, body_schema("cancelExamDuty", 200))
    assert (cancelled["status"], cancelled["cancel_reason"]) == ("cancelled", "swapped")


def test_duty_errors_are_declared_and_shaped(client, org, h):
    from conftest import make_duty, make_session_for_duties

    cycle, session, paper = make_session_for_duties(client, h)
    staff, missing = uid(), uid()
    duty = make_duty(client, h, staff, "invigilation", session_id=session["id"])
    calls = {
        "assignExamDuty": [
            (400, client.post(f"{BASE}/duties", json={}, headers=h)),
            (400, client.post(f"{BASE}/duties", json={"staff_id": staff, "duty_type": "evaluation"}, headers=h)),
            (
                409,
                client.post(
                    f"{BASE}/duties",
                    json={"staff_id": staff, "duty_type": "invigilation", "exam_session_id": session["id"]},
                    headers=h,
                ),
            ),
            (
                422,
                client.post(
                    f"{BASE}/duties",
                    json={"staff_id": staff, "duty_type": "evaluation", "exam_paper_id": missing},
                    headers=h,
                ),
            ),
            (
                422,
                client.post(
                    f"{BASE}/duties",
                    json={"staff_id": staff, "duty_type": "invigilation", "exam_session_id": missing},
                    headers=h,
                ),
            ),
        ],
        "cancelExamDuty": [
            (404, client.post(f"{BASE}/duties/{missing}/cancel", json={"reason": "x"}, headers=h)),
        ],
    }
    ok(client.post(f"{BASE}/duties/{duty['id']}/cancel", json={"reason": "x"}, headers=h))
    calls["cancelExamDuty"].append(
        (409, client.post(f"{BASE}/duties/{duty['id']}/cancel", json={"reason": "x"}, headers=h))
    )
    for operation_id, results in calls.items():
        for status, response in results:
            assert response.status_code == status, (operation_id, status, response.text)
            if status != 400 or operation_id == "assignExamDuty":
                assert str(status) in operation(operation_id)["responses"], (operation_id, status)
            check(response.json()["detail"], SCHEMAS["ErrorResponse"], operation_id)


def _all_operations():
    for path, item in CONTRACT["paths"].items():
        for method, op in item.items():
            if method in ("get", "post", "put", "patch", "delete"):
                yield op["operationId"], method, path, op


def test_every_operation_declares_401_and_answers_it(client):
    """All 53 operations need a signed-in caller: the contract declares the 401 (the shared Unauthorized response, whose body
    is the platform's `{"detail": ...}`) and the API answers it with no token, a token that is not a bearer one, and a
    token that does not verify. A 403 stays for a signed-in caller without the permission (tested per operation)."""
    operations = list(_all_operations())
    assert len(operations) == 53
    assert CONTRACT["components"]["responses"]["Unauthorized"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/AuthenticationError"
    }
    assert SCHEMAS["AuthenticationError"]["required"] == ["detail"]
    for operation_id, method, path, op in operations:
        assert op["responses"]["401"] == {"$ref": "#/components/responses/Unauthorized"}, operation_id
        url = BASE + path.replace("{", "").replace("}", "")
        for name in ("exam_cycle_id", "assessment_scheme_id", "grading_scheme_id", "exam_paper_id", "exam_session_id"):
            url = url.replace(name, uid())
        url = "/".join(uid() if part.endswith("_id") else part for part in url.split("/"))
        for headers in ({}, {"Authorization": "Token abc"}, {"Authorization": "Bearer not.a.token"}):
            response = client.request(method.upper(), url, headers=headers, json={} if method != "get" else None)
            assert response.status_code == 401, (operation_id, headers, response.status_code)
            body = response.json()
            assert set(body) == {"detail"} and isinstance(body["detail"], str), operation_id
