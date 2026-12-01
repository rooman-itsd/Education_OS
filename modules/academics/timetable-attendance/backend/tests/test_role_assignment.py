"""Who holds `timetable-attendance-admin` (decision of 1 Dec 2026, option A): the catalogue's description says what the role really
is. A profile role holds a module role only through `module_roles` of its dashboard layout (eos_core.config); no layout lists this
role, so org-admin does not hold it and it is assigned to a user directly. The description used to say "Default for org-admin",
which granted nothing. These checks pin both: the wording, and that no permission was added."""

from pathlib import Path

import pytest
import yaml

pytest.importorskip("eos_core", reason="needs eos_core on PYTHONPATH (see conftest.py)")

from eos_core.config import expand_roles, permissions_for  # noqa: E402

CONTRACT = Path(__file__).resolve().parents[2] / "contracts" / "permissions.yaml"
ADMIN = "timetable-attendance-admin"
PUBLISH = "timetable-attendance:timetable:publish"


def _role(name: str) -> dict:
    return next(r for r in yaml.safe_load(CONTRACT.read_text(encoding="utf-8"))["roles"] if r["name"] == name)


def test_the_description_does_not_claim_the_role_is_a_default_of_org_admin():
    description = _role(ADMIN)["description"]
    assert "Default for org-admin" not in description
    assert "org-admin does not" in description


def test_org_admin_does_not_inherit_the_admin_role_or_any_timetable_attendance_key():
    assert ADMIN not in expand_roles(["org-admin"])
    assert [k for k in permissions_for(["org-admin"]) if k.startswith("timetable-attendance:")] == []
    assert PUBLISH not in permissions_for(["org-admin"])


def test_no_profile_role_other_than_the_department_head_is_given_publish_by_a_layout():
    """The layouts that do reach timetable publish are unchanged: the department head's, and nobody else's."""
    layouts = Path(__file__).resolve().parents[5] / "platform" / "identity" / "config" / "dashboards"
    holders = {
        f.stem for f in layouts.glob("*.yaml") if PUBLISH in permissions_for([f.stem]) and f.stem != "super-admin"
    }
    assert holders == {"department-admin"}


def test_a_user_given_the_admin_role_directly_holds_all_its_keys():
    assert set(_role(ADMIN)["grants"]) <= permissions_for([ADMIN])
    assert PUBLISH in permissions_for([ADMIN])
