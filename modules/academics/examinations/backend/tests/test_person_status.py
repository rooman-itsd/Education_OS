"""student-information.person.created and .person.status-changed -> person_status (the eligibility input "student status", FR-7).
Delivered through the handlers as in test_consumers.py. The status is kept as received; what it means is the domain's mapping
(test_domain_eligibility.py, test_api_candidates.py)."""

from datetime import timedelta
from pathlib import Path

import pytest
import yaml

pytest.importorskip("eos_core", reason="needs eos_core on PYTHONPATH (see conftest.py)")

from conftest import NOW, uid  # noqa: E402
from eos_core.db import SessionLocal, init_db  # noqa: E402
from eos_core.tenant import organisation_scope  # noqa: E402
from eos_examinations.application import consumers  # noqa: E402
from eos_examinations.application.consumers import (  # noqa: E402
    APPLIED,
    DUPLICATE,
    PERSON_CREATED,
    PERSON_STATUS_CHANGED,
    STALE,
)
from eos_examinations.infrastructure import repository as repo  # noqa: E402
from eos_examinations.infrastructure.models import PersonStatus  # noqa: E402
from test_consumers import deliver  # noqa: E402

MODULE = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module", autouse=True)
def _tables():
    init_db()


def created(person_id: str, status: str = "pending") -> dict:
    return {
        "organisation_id": uid(),
        "person_id": person_id,
        "first_name": "Asha",
        "last_name": "Rao",
        "email": "asha@example.org",
        "status": status,
        "source": {"module": "admissions", "entity": "application", "id": uid()},
        "identity_user_id": None,
    }


def changed(person_id: str, status: str, previous: str = "active") -> dict:
    return {
        "organisation_id": uid(),
        "person_id": person_id,
        "status": status,
        "previous_status": previous,
        "reason": "term fees",
        "effective_date": "2026-11-05",
    }


def status_of(org_id: str, person_id: str) -> str | None:
    with organisation_scope(org_id), SessionLocal() as db:
        row = repo.ref_row(db, PersonStatus, PersonStatus.person_id, person_id, org_id)
        return None if row is None else row.status


def test_the_events_are_consumed_and_the_contract_publishes_the_fields_read():
    manifest = yaml.safe_load((MODULE / "module.yaml").read_text(encoding="utf-8"))
    for name in (PERSON_CREATED, PERSON_STATUS_CHANGED):
        assert name in manifest["consumes_events"] and name in consumers.CONSUMERS
    contract = MODULE.parents[2] / "modules" / "student-lifecycle" / "student-information" / "contracts" / "events.yaml"
    if not contract.exists():
        pytest.skip("the student-information contract is not in this checkout")
    events = {e["name"]: e for e in yaml.safe_load(contract.read_text(encoding="utf-8"))["events"]}
    for name in (PERSON_CREATED, PERSON_STATUS_CHANGED):
        assert {"person_id", "status"} <= set(events[name]["payload"]), name


def test_a_creation_seeds_the_status_and_a_change_replaces_it(org):
    person = uid()
    assert deliver(org.id, PERSON_CREATED, created(person, "pending"), occurred_at=NOW) == APPLIED
    assert status_of(org.id, person) == "pending"
    assert (
        deliver(
            org.id, PERSON_STATUS_CHANGED, changed(person, "active", "pending"), occurred_at=NOW + timedelta(hours=1)
        )
        == APPLIED
    )
    assert status_of(org.id, person) == "active"


def test_an_older_event_never_replaces_a_newer_status(org):
    person = uid()
    deliver(org.id, PERSON_STATUS_CHANGED, changed(person, "suspended"), occurred_at=NOW + timedelta(hours=2))
    assert (
        deliver(org.id, PERSON_CREATED, created(person, "pending"), occurred_at=NOW) == STALE
    )  # the creation arrives late
    assert status_of(org.id, person) == "suspended"


def test_the_same_envelope_twice_is_a_duplicate(org):
    event_id = uid()
    person = uid()
    assert deliver(org.id, PERSON_STATUS_CHANGED, changed(person, "active"), event_id=event_id) == APPLIED
    assert deliver(org.id, PERSON_STATUS_CHANGED, changed(person, "withdrawn"), event_id=event_id) == DUPLICATE
    assert status_of(org.id, person) == "active"


def test_a_status_this_module_does_not_know_is_kept_not_refused(org):
    person = uid()
    assert deliver(org.id, PERSON_STATUS_CHANGED, changed(person, "on-sabbatical")) == APPLIED
    assert status_of(org.id, person) == "on-sabbatical"  # the mapping sends it to a manual review


def test_a_status_is_per_organisation(org, other_org):
    person = uid()
    deliver(org.id, PERSON_STATUS_CHANGED, changed(person, "suspended"))
    assert status_of(other_org.id, person) is None


@pytest.mark.parametrize(
    "payload",
    [
        {"person_id": "not-an-id", "status": "active"},
        {"person_id": None, "status": "active"},
        {"status": "active"},
        {"person_id": "x", "status": ""},
        {"person_id": "x", "status": None},
        {"person_id": "x", "status": "s" * 41},
    ],
)
def test_a_malformed_event_is_refused_and_writes_nothing(org, payload):
    bad = dict(payload)
    if bad.get("person_id") == "x":
        bad["person_id"] = uid()
    with pytest.raises(ValueError):
        deliver(org.id, PERSON_STATUS_CHANGED, bad)
    with organisation_scope(org.id), SessionLocal() as db:
        assert list(db.scalars(repo.q(db, PersonStatus))) == []
