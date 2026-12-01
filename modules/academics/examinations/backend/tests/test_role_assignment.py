"""Who holds `examinations-controller` (decision of 1 Dec 2026, option A): the catalogue's description says what the roles really
are. A profile role holds a module role only through `module_roles` of its dashboard layout (eos_core.config); the examination-staff
layout lists the controller, the org-admin layout does not, so org-admin holds no examinations key. The description used to say
"Default for ... org-admin", which granted nothing. These checks pin both: the wording, and that no permission was added."""

from pathlib import Path

import pytest
import yaml

pytest.importorskip("eos_core", reason="needs eos_core on PYTHONPATH (see conftest.py)")

from eos_core.config import expand_roles, permissions_for  # noqa: E402

CONTRACT = Path(__file__).resolve().parents[2] / "contracts" / "permissions.yaml"
CONTROLLER = "examinations-controller"


def _role(name: str) -> dict:
    return next(r for r in yaml.safe_load(CONTRACT.read_text(encoding="utf-8"))["roles"] if r["name"] == name)


def test_the_description_does_not_claim_the_role_is_a_default_of_org_admin():
    description = _role(CONTROLLER)["description"]
    assert "Default for examination-staff and org-admin" not in description
    assert "examination-staff" in description
    assert "org-admin does not hold it" in description


def test_org_admin_does_not_inherit_the_controller_or_any_examinations_key():
    assert CONTROLLER not in expand_roles(["org-admin"])
    assert [k for k in permissions_for(["org-admin"]) if k.startswith("examinations:")] == []


def test_examination_staff_still_holds_the_controller_and_all_its_keys():
    assert CONTROLLER in expand_roles(["examination-staff"])
    assert set(_role(CONTROLLER)["grants"]) <= permissions_for(["examination-staff"])


def test_a_user_given_the_controller_role_directly_holds_its_keys():
    assert set(_role(CONTROLLER)["grants"]) <= permissions_for([CONTROLLER])
