"""#325, approved direction A: examinations results are approved by platform/workflow, end to end with the installed modules and
no stand-ins. An organisation's admin creates the chain `examinations.results` (workflow seeds none); the examinations API
submits the computed results through the real `eos_core.workflow` hook; a second admin approves or rejects in workflow; the
real relay delivers `workflow.request.approved` or `.rejected` to examinations' own consumer; publication needs the approval.
Without the chain the API says "Approval not set up" and publication stays blocked."""

import uuid

import pytest
from eos_core.db import SessionLocal
from eos_core.security import create_token
from eos_core.tenant import organisation_scope
from eos_event_bus.application.consumers import discover as discover_consumers
from eos_event_bus.application.relay import Relay
from eos_event_bus.application.transport import InProcessTransport
from eos_event_bus.infrastructure.config import EventBusConfig
from eos_examinations.infrastructure.models import ExamCycleRow, ResultRow
from eos_identity.application.service import create_user
from eos_testing import register_and_login
from eos_testing.tenancy import auth
from sqlalchemy import select

EX = "/api/v1/examinations"
WF = "/api/v1/workflow"
CHAIN = "examinations.results"


def _drain() -> None:
    relay = Relay(InProcessTransport(discover_consumers()), EventBusConfig())
    for _ in range(20):
        if relay.run_once().claimed == 0:
            return
    raise AssertionError("the outbox did not drain")


def _organisation(client, *, chain: bool) -> dict:
    slug = f"exr-{uuid.uuid4().hex[:8]}"
    o = register_and_login(client, slug=slug)
    admin = auth(o["token"])
    organisation_id = o["org"]["id"]
    with organisation_scope(organisation_id), SessionLocal() as db:
        approver = create_user(
            db,
            organisation_id=organisation_id,
            email=f"approver@{slug}.example.com",
            name="Approver",
            password="Passw0rd!x",
            roles=["org-admin"],
        )
        db.commit()
        approver_id = approver.id
        controller = create_user(
            db,
            organisation_id=organisation_id,
            email=f"controller@{slug}.example.com",
            name="Controller",
            password="Passw0rd!x",
            roles=["examination-staff"],
        )
        db.commit()
        controller_id = controller.id
    if chain:
        r = client.post(
            f"{WF}/chains",
            json={
                "code": CHAIN,
                "title": "Result approval",
                "steps": [{"step_order": 1, "name": "Controller of examinations", "approver_role": "org-admin"}],
            },
            headers=admin,
        )
        assert r.status_code == 201, r.text
    token = create_token(user_id=approver_id, organisation_id=organisation_id, roles=["org-admin"])
    controller_token = create_token(
        user_id=controller_id, organisation_id=organisation_id, roles=["examinations-controller"]
    )
    return {
        "id": organisation_id,
        "admin": admin,
        "approver": {"Authorization": f"Bearer {token}"},
        "controller": {"Authorization": f"Bearer {controller_token}"},
    }


def _cycle_with_one_computed_result(client, org: dict) -> dict:
    """A cycle in evaluation with one computed result, written through the model: computing needs the whole marks pipeline,
    which examinations' own tests cover."""
    bands = [
        {"min_percent": 0, "max_percent": 40, "grade": "F", "grade_point": 0, "is_pass": False},
        {"min_percent": 40, "max_percent": 100, "grade": "P", "grade_point": 6, "is_pass": True},
    ]
    scheme = client.post(f"{EX}/grading-schemes", json={"name": "10 point", "bands": bands}, headers=org["controller"])
    assert scheme.status_code == 201, scheme.text
    client.post(f"{EX}/grading-schemes/{scheme.json()['id']}/set-default", headers=org["controller"])
    cycle = client.post(
        f"{EX}/exam-cycles",
        json={
            "academic_period_id": str(uuid.uuid4()),
            "code": "2026-ODD-END",
            "name": "Odd semester end term",
            "cycle_type": "end_term",
            "starts_on": "2026-11-20",
            "ends_on": "2026-12-10",
        },
        headers=org["controller"],
    )
    assert cycle.status_code == 201, cycle.text
    cycle_id, offering_id, student_id = cycle.json()["id"], str(uuid.uuid4()), str(uuid.uuid4())
    with organisation_scope(org["id"]), SessionLocal() as db:
        db.get(ExamCycleRow, cycle_id).status = "evaluation"
        db.add(
            ResultRow(
                organisation_id=org["id"],
                exam_cycle_id=cycle_id,
                student_id=student_id,
                course_offering_id=offering_id,
                version=1,
                components=[],
                weighted_percent=70,
                grade="P",
                grade_point=6,
                passed=True,
                status="computed",
            )
        )
        db.commit()
    return {"id": cycle_id, "offering": offering_id}


def _status(org: dict, cycle: dict) -> str:
    with organisation_scope(org["id"]), SessionLocal() as db:
        return db.scalars(select(ResultRow).where(ResultRow.exam_cycle_id == cycle["id"])).one().status


@pytest.fixture
def org(client):
    return _organisation(client, chain=True)


def test_results_are_submitted_approved_in_workflow_and_then_published(client, org):
    cycle = _cycle_with_one_computed_result(client, org)
    named = {"course_offering_ids": [cycle["offering"]]}
    submitted = client.post(f"{EX}/exam-cycles/{cycle['id']}/results/submit-for-approval", headers=org["controller"])
    assert submitted.status_code == 200, submitted.text
    request_id = submitted.json()["approval_request_id"]
    assert _status(org, cycle) == "pending_approval"
    request = client.get(f"{WF}/requests/{request_id}", headers=org["admin"]).json()
    assert request["entity_type"] == "examinations.result_set" and request["status"] == "pending"
    # nothing publishes before the chain approves
    early = client.post(f"{EX}/exam-cycles/{cycle['id']}/results/publish", json=named, headers=org["controller"])
    assert early.status_code == 409 and early.json()["detail"]["code"] == "invalid_status_transition"
    # an admin of the chain's approver role approves, in workflow
    approved = client.post(f"{WF}/requests/{request_id}/approve", json={"comments": "ok"}, headers=org["approver"])
    assert approved.status_code == 200 and approved.json()["status"] == "approved", approved.text
    assert _status(org, cycle) == "pending_approval"  # the outcome travels by event, not by a call
    _drain()
    assert _status(org, cycle) == "approved"
    published = client.post(f"{EX}/exam-cycles/{cycle['id']}/results/publish", headers=org["controller"])
    assert published.status_code == 200 and published.json()["results"] == 1, published.text
    assert _status(org, cycle) == "published"
    _drain()  # nothing is applied twice
    assert _status(org, cycle) == "published"


def test_a_rejection_in_workflow_returns_the_results_to_computed(client, org):
    cycle = _cycle_with_one_computed_result(client, org)
    submitted = client.post(f"{EX}/exam-cycles/{cycle['id']}/results/submit-for-approval", headers=org["controller"])
    request_id = submitted.json()["approval_request_id"]
    rejected = client.post(f"{WF}/requests/{request_id}/reject", json={"comments": "recheck"}, headers=org["approver"])
    assert rejected.status_code == 200 and rejected.json()["status"] == "rejected", rejected.text
    _drain()
    assert _status(org, cycle) == "computed"
    again = client.post(f"{EX}/exam-cycles/{cycle['id']}/results/submit-for-approval", headers=org["controller"])
    assert again.status_code == 200 and again.json()["results"] == 1  # it can be submitted afresh
    assert again.json()["approval_request_id"] != request_id


def test_without_the_chain_the_api_says_approval_is_not_set_up_and_publication_stays_blocked(client):
    org = _organisation(client, chain=False)
    cycle = _cycle_with_one_computed_result(client, org)
    refused = client.post(f"{EX}/exam-cycles/{cycle['id']}/results/submit-for-approval", headers=org["controller"])
    assert refused.status_code == 409, refused.text
    detail = refused.json()["detail"]
    assert detail["code"] == "approval_not_set_up" and detail["message"].startswith("Approval not set up")
    assert detail["details"] == {"reason": "unknown_chain", "chain_code": CHAIN}
    assert _status(org, cycle) == "computed"
    blocked = client.post(
        f"{EX}/exam-cycles/{cycle['id']}/results/publish",
        json={"course_offering_ids": [cycle["offering"]]},
        headers=org["controller"],
    )
    assert blocked.status_code == 409
    # the administrator creates the chain; the same results can now be submitted
    chain = client.post(
        f"{WF}/chains",
        json={
            "code": CHAIN,
            "title": "Result approval",
            "steps": [{"step_order": 1, "name": "Controller of examinations", "approver_role": "org-admin"}],
        },
        headers=org["admin"],
    )
    assert chain.status_code == 201, chain.text
    ok = client.post(f"{EX}/exam-cycles/{cycle['id']}/results/submit-for-approval", headers=org["controller"])
    assert ok.status_code == 200 and ok.json()["results"] == 1


def test_one_organisations_approval_never_touches_anothers_results(client, org):
    other = _organisation(client, chain=True)
    mine, theirs = _cycle_with_one_computed_result(client, org), _cycle_with_one_computed_result(client, other)
    for o, c in ((org, mine), (other, theirs)):
        assert (
            client.post(f"{EX}/exam-cycles/{c['id']}/results/submit-for-approval", headers=o["controller"]).status_code
            == 200
        )
    request_id = client.get(f"{EX}/results", params={"exam_cycle_id": mine["id"]}, headers=org["controller"]).json()[
        "items"
    ][0]["approval_request_id"]
    assert client.post(f"{WF}/requests/{request_id}/approve", json={}, headers=org["approver"]).status_code == 200
    _drain()
    assert (_status(org, mine), _status(other, theirs)) == ("approved", "pending_approval")
