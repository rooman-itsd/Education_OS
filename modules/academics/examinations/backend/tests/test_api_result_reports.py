"""The result reports: getResultsPendingReport (`GET /reports/results-pending`) and getResultsSummaryReport
(`GET /reports/results-summary`). Built on the helpers of test_api_results.py (offerings with locked marks), with the clock
frozen at 2026-11-05 (conftest.py)."""

import pytest

pytest.importorskip("eos_core", reason="needs eos_core on PYTHONPATH (see conftest.py)")

from conftest import BASE, FACULTY, HEAD, NOW, STUDENT, make_cycle, make_grading, ok, set_row, uid  # noqa: E402
from eos_examinations.infrastructure.models import ExamCycleRow, ExamPaperRow  # noqa: E402
from test_api_contract import SCHEMAS, check  # noqa: E402
from test_api_results import add_ref, compute, offering, outcome, through_approval, url  # noqa: E402


@pytest.fixture
def cycle(client, org, h) -> dict:
    scheme = make_grading(client, h)
    ok(client.post(f"{BASE}/grading-schemes/{scheme['id']}/set-default", headers=h))
    made = make_cycle(client, h)
    set_row(org.id, ExamCycleRow, made["id"], status="evaluation")
    return made


PENDING = f"{BASE}/reports/results-pending"
SUMMARY = f"{BASE}/reports/results-summary"


def stages(client, h, cycle_id) -> dict[str, int]:
    report = ok(client.get(PENDING, params={"exam_cycle_id": cycle_id}, headers=h))
    check(report, SCHEMAS["ResultsPendingReport"])
    [item] = report["items"]
    return {s["stage"]: s["count"] for s in item["stages"]}


def test_the_pending_report_follows_an_offering_through_the_pipeline(client, org, h, cycle, workflow):
    o = offering(client, org, h, cycle, [(uid(), 50, 50)])
    assert stages(client, h, cycle["id"]) == {"awaiting_computation": 1}  # papers locked, nothing computed
    compute(client, h, cycle)
    assert stages(client, h, cycle["id"]) == {"awaiting_approval": 1}
    request = ok(client.post(url(cycle, "submit-for-approval"), headers=h))["approval_request_id"]
    assert stages(client, h, cycle["id"]) == {"awaiting_approval": 1}  # submitted still waits for the approvers
    outcome(org.id, workflow, request)
    assert stages(client, h, cycle["id"]) == {"awaiting_publication": 1}
    ok(client.post(url(cycle, "publish"), json={"course_offering_ids": [o["id"]]}, headers=h))
    assert stages(client, h, cycle["id"]) == {}  # nothing left to do


def test_paper_stages_count_papers_and_say_since_when(client, org, h, cycle):
    o = offering(client, org, h, cycle, [(uid(), 50, 50)], lock=False)
    for paper in o["papers"].values():
        set_row(org.id, ExamPaperRow, paper["id"], status="marks_entry")
    first = o["papers"]["INT"]["id"]
    set_row(org.id, ExamPaperRow, first, status="moderation")
    report = ok(client.get(PENDING, params={"exam_cycle_id": cycle["id"]}, headers=h))
    by_stage = {s["stage"]: s for s in report["items"][0]["stages"]}
    assert (by_stage["marks_entry"]["count"], by_stage["moderation"]["count"]) == (1, 1)
    assert "awaiting_lock" not in by_stage  # moderation is not completed: the paper is still in moderation
    assert by_stage["marks_entry"]["oldest_since"] is None  # no audit entry: these papers were set directly


def test_the_audit_trail_gives_the_time_a_stage_was_reached(client, org, h, cycle):
    o = offering(client, org, h, cycle, [(uid(), 50, 50)])
    compute(client, h, cycle)
    report = ok(client.get(PENDING, params={"exam_cycle_id": cycle["id"]}, headers=h))
    [stage] = report["items"][0]["stages"]
    assert stage["stage"] == "awaiting_approval" and stage["oldest_since"].startswith("2026-11-05")
    assert o["id"]


def test_by_default_only_cycles_in_evaluation_are_reported_and_a_bad_id_is_a_400(client, org, h, cycle):
    assert [i["exam_cycle_id"] for i in ok(client.get(PENDING, headers=h))["items"]] == [cycle["id"]]
    set_row(org.id, ExamCycleRow, cycle["id"], status="results_published")
    assert ok(client.get(PENDING, headers=h)) == {"items": []}
    assert client.get(PENDING, params={"exam_cycle_id": "x"}, headers=h).status_code == 400


def test_the_pending_report_is_for_report_read_all_only(client, org, other_org, h, cycle):
    assert client.get(PENDING).status_code == 401
    for role in (HEAD, FACULTY, STUDENT):
        _, headers = org.user(role)
        assert client.get(PENDING, headers=headers).status_code == 403, role
    assert ok(client.get(PENDING, headers=other_org.controller())) == {
        "items": []
    }  # another organisation sees none of it


# ---------------------------------------------------------------- summary


def publish_all(client, h, cycle) -> None:
    through_approval(client, h, cycle)
    ok(client.post(url(cycle, "publish"), headers=h))


def test_the_summary_counts_candidates_passes_the_average_and_the_grades_of_published_results(client, org, h, cycle):
    # 80/70 passes (74%, P), 10/10 fails (10%, F), 30/30 fails (30%, F), 100/100 passes (100%, P)
    o = offering(client, org, h, cycle, [(uid(), 80, 70), (uid(), 10, 10), (uid(), 30, 30), (uid(), 100, 100)])
    add_ref(org, o["id"], 4, "CS101")
    compute(client, h, cycle)
    assert (
        ok(client.get(SUMMARY, params={"exam_cycle_id": cycle["id"]}, headers=h))["items"] == []
    )  # nothing published yet
    publish_all(client, h, cycle)
    report = ok(client.get(SUMMARY, headers=h))  # by default: the latest cycle with published results
    check(report, SCHEMAS["ResultsSummaryReport"])
    assert report["exam_cycle_id"] == cycle["id"] and report["department_id"] is None
    [row] = report["items"]
    assert (row["course_offering_id"], row["course_code"], row["course_title"]) == (o["id"], "CS101", "CS101 title")
    assert (row["candidates"], row["passed"], row["pass_rate"], row["average_percent"]) == (4, 2, 50.0, 53.5)
    assert row["grade_distribution"] == [{"grade": "F", "count": 2}, {"grade": "P", "count": 2}]


def test_a_revision_changes_the_summary_by_its_current_version(client, org, h, cycle):
    s = uid()
    offering(client, org, h, cycle, [(s, 50, 50)])
    compute(client, h, cycle)
    publish_all(client, h, cycle)
    [result] = ok(client.get(f"{BASE}/results", params={"exam_cycle_id": cycle["id"]}, headers=h))["items"]
    ok(
        client.post(
            f"{BASE}/results/{result['id']}/revise",
            json={"reason": "fix", "components": [{"component_code": "END", "final_marks": 0}]},
            headers=h,
        )
    )
    [row] = ok(client.get(SUMMARY, headers=h))["items"]
    assert (row["candidates"], row["passed"], row["average_percent"]) == (1, 0, 20.0)  # one student, one version


def test_a_department_narrows_the_summary_through_the_offering_read_model(client, org, h, cycle):
    department = uid()
    a = offering(client, org, h, cycle, [(uid(), 50, 50)])
    b = offering(client, org, h, cycle, [(uid(), 50, 50)])
    add_ref(org, a["id"], 4, "CS101")
    from conftest import session_for
    from eos_examinations.infrastructure import repository as repo
    from eos_examinations.infrastructure.models import OfferingRef

    with session_for(org.id) as db:
        db.scalars(
            repo.q(db, OfferingRef).where(OfferingRef.course_offering_id == a["id"])
        ).one().department_id = department
        db.commit()
    add_ref(org, b["id"], 4, "CS102")  # no department known: not matched by a department filter
    compute(client, h, cycle)
    publish_all(client, h, cycle)
    assert len(ok(client.get(SUMMARY, headers=h))["items"]) == 2
    narrowed = ok(client.get(SUMMARY, params={"department_id": department}, headers=h))
    assert [i["course_offering_id"] for i in narrowed["items"]] == [a["id"]] and narrowed["department_id"] == department
    assert ok(client.get(SUMMARY, params={"department_id": uid()}, headers=h))["items"] == []


def test_with_no_published_results_the_summary_has_no_cycle_and_no_items(client, org, h, cycle):
    offering(client, org, h, cycle, [(uid(), 50, 50)])
    assert ok(client.get(SUMMARY, headers=h)) == {"exam_cycle_id": None, "department_id": None, "items": []}


def test_the_summary_is_scoped_and_checked(client, org, other_org, h, cycle):
    offering(client, org, h, cycle, [(uid(), 50, 50)])
    compute(client, h, cycle)
    publish_all(client, h, cycle)
    _, head = org.user(
        HEAD
    )  # report:read-department alone sees nothing while the department is unknown (Q13), and is not refused
    assert ok(client.get(SUMMARY, headers=head)) == {"exam_cycle_id": None, "department_id": None, "items": []}
    for role in (FACULTY, STUDENT):
        _, headers = org.user(role)
        assert client.get(SUMMARY, headers=headers).status_code == 403, role
    assert client.get(SUMMARY).status_code == 401
    assert ok(client.get(SUMMARY, headers=other_org.controller()))["items"] == []
    for query in ({"exam_cycle_id": "x"}, {"department_id": "x"}):
        assert client.get(SUMMARY, params=query, headers=h).status_code == 400, query
    named = ok(
        client.get(SUMMARY, params={"exam_cycle_id": uid()}, headers=h)
    )  # an unknown cycle has nothing to summarise
    assert named["items"] == [] and named["exam_cycle_id"] is not None


def test_a_paper_whose_moderation_is_completed_awaits_its_lock_and_is_no_longer_in_moderation(client, org, h, cycle):
    o = offering(client, org, h, cycle, [(uid(), 50, 50)], lock=False)
    first, second = o["papers"]["INT"]["id"], o["papers"]["END"]["id"]
    set_row(org.id, ExamPaperRow, first, status="moderation")
    set_row(org.id, ExamPaperRow, second, status="moderation", moderation_completed_at=NOW)
    by_stage = {
        s["stage"]: s
        for s in ok(client.get(PENDING, params={"exam_cycle_id": cycle["id"]}, headers=h))["items"][0]["stages"]
    }
    assert (by_stage["moderation"]["count"], by_stage["awaiting_lock"]["count"]) == (1, 1)  # one paper in each
    set_row(org.id, ExamPaperRow, first, moderation_completed_at=NOW)
    by_stage = {
        s["stage"]: s
        for s in ok(client.get(PENDING, params={"exam_cycle_id": cycle["id"]}, headers=h))["items"][0]["stages"]
    }
    assert "moderation" not in by_stage and by_stage["awaiting_lock"]["count"] == 2
