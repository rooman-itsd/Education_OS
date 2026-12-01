"""The standard result-report fields and the explicit `absent` outcome (approved directions L and M): `marks_obtained`,
`maximum_marks`, `percentage`, `outcome`, `absent_components`, `revision` and `exam_cycle_name`, the same in `GET /results`, the
student's `GET /me/results` and a revision. Nothing about grading changes: only what is reported."""

from decimal import Decimal

import pytest

pytest.importorskip("eos_core", reason="needs eos_core on PYTHONPATH (see conftest.py)")

from conftest import BASE, STUDENT, make_cycle, make_grading, ok, set_row, uid  # noqa: E402
from eos_examinations.domain import results as rs  # noqa: E402
from eos_examinations.infrastructure.models import ExamCycleRow  # noqa: E402
from test_api_contract import SCHEMAS, check  # noqa: E402
from test_api_results import add_ref, compute, offering, results, through_approval, url  # noqa: E402

D = Decimal


@pytest.fixture
def cycle(client, org, h) -> dict:
    scheme = make_grading(client, h)
    ok(client.post(f"{BASE}/grading-schemes/{scheme['id']}/set-default", headers=h))
    made = make_cycle(client, h)
    set_row(org.id, ExamCycleRow, made["id"], status="evaluation")
    return made


def scores(*parts) -> list[dict]:
    return [
        {"component_code": code, "final_marks": marks, "max_marks": maximum, "absent": marks is None}
        for code, marks, maximum in parts
    ]


# ---------------------------------------------------------------- the domain function


def test_marks_are_the_final_marks_of_the_components_sat_over_the_maximum_of_all_of_them():
    fields = rs.standard_fields(scores(("INT", 30, 50), ("END", 45.5, 100)), True)
    assert fields == {"marks_obtained": 75.5, "maximum_marks": 150.0, "absent_components": [], "outcome": "pass"}
    assert rs.standard_fields(scores(("INT", 30, 50), ("END", 45.5, 100)), False)["outcome"] == "fail"


def test_a_student_who_sat_one_component_is_not_absent_but_the_absent_one_is_named():
    fields = rs.standard_fields(scores(("INT", 40, 50), ("END", None, 100)), False)
    assert (
        fields["absent_components"] == ["END"] and fields["marks_obtained"] == 40.0 and fields["maximum_marks"] == 150.0
    )
    assert fields["outcome"] == "fail"  # sat something: the pass rule decides


def test_a_student_who_sat_nothing_is_absent_outright_and_a_zero_mark_is_not_absence():
    absent = rs.standard_fields(scores(("INT", None, 50), ("END", None, 100)), False)
    assert (
        absent["outcome"] == "absent"
        and absent["marks_obtained"] == 0.0
        and absent["absent_components"] == ["INT", "END"]
    )
    zero = rs.standard_fields(scores(("INT", 0, 50), ("END", 0, 100)), False)
    assert zero["outcome"] == "fail" and zero["absent_components"] == []  # sat and scored zero: a fail, not an absence


def test_no_components_is_never_called_absent_and_decimals_do_not_drift():
    assert rs.standard_fields([], True)["outcome"] == "pass"
    assert (
        rs.standard_fields(scores(("A", 0.1, 1), ("B", 0.2, 1)), True)["marks_obtained"] == 0.3
    )  # not 0.30000000000000004


# ---------------------------------------------------------------- through the API


def test_every_result_carries_the_standard_fields_and_the_contract_declares_them(client, org, h, cycle):
    present, partly, away = uid(), uid(), uid()
    o = offering(client, org, h, cycle, [(present, 80, 70), (partly, 80, None), (away, None, None)])
    add_ref(org, o["id"], 4)
    compute(client, h, cycle)
    by = {r["student_id"]: r for r in results(client, h, cycle)}
    for row in by.values():
        check(row, SCHEMAS["Result"])
        assert row["percentage"] == row["weighted_percent"] and row["revision"] == row["version"] == 1
        assert row["exam_cycle_name"] == cycle["name"] and row["maximum_marks"] == 200.0
    assert (by[present]["marks_obtained"], by[present]["outcome"], by[present]["absent_components"]) == (
        150.0,
        "pass",
        [],
    )
    assert (by[partly]["marks_obtained"], by[partly]["absent_components"]) == (80.0, ["END"])
    assert by[partly]["outcome"] in ("pass", "fail")  # sat one component: not absent
    assert (by[away]["marks_obtained"], by[away]["outcome"]) == (0.0, "absent")
    assert sorted(by[away]["absent_components"]) == ["END", "INT"]
    assert by[away]["grade"]  # the grade is whatever the existing rules give: this change grades nothing differently


def test_the_student_sees_the_same_fields_and_a_revision_keeps_the_history_and_bumps_the_revision(
    client, org, h, cycle
):
    student, mine = org.user(STUDENT)
    o = offering(client, org, h, cycle, [(student, 50, 50)])
    add_ref(org, o["id"], 4)
    compute(client, h, cycle)
    through_approval(client, h, cycle)
    ok(client.post(url(cycle, "publish"), headers=h))
    [group] = ok(client.get(f"{BASE}/me/results", headers=mine))["items"]
    [mine_v1] = group["results"]
    assert (mine_v1["revision"], mine_v1["outcome"], mine_v1["exam_cycle_name"]) == (1, "pass", cycle["name"])
    row = results(client, h, cycle)[0]
    revised = ok(
        client.post(
            f"{BASE}/results/{row['id']}/revise",
            json={"reason": "moderation error", "components": [{"component_code": "END", "final_marks": 90}]},
            headers=h,
        )
    )
    assert revised["revision"] == 2 and revised["marks_obtained"] == 140.0 and revised["maximum_marks"] == 200.0
    history = ok(
        client.get(f"{BASE}/results", params={"exam_cycle_id": cycle["id"], "include_superseded": "true"}, headers=h)
    )["items"]
    assert sorted(r["revision"] for r in history) == [1, 2]  # the old version is kept, not rewritten
    assert {r["status"] for r in history if r["revision"] == 1} == {"superseded"}
