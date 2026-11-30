"""eos_core.organisation: an organisation's IANA time zone, found on the `eos.organisation_timezone` entry point. With no
provider installed the lookup raises (a deployment fault), it never returns a guessed zone."""

import pytest
from eos_core import organisation as org
from eos_core.organisation import InvalidTimezoneError, OrganisationTimezoneUnavailableError


@pytest.fixture(autouse=True)
def _fresh():
    org.reset_cache()
    yield
    org.reset_cache()


def test_with_no_provider_installed_the_lookup_raises_instead_of_guessing(monkeypatch):
    monkeypatch.setattr(org.metadata, "entry_points", lambda group: [])
    with pytest.raises(OrganisationTimezoneUnavailableError):
        org.organisation_timezone(object(), "org-1")


def test_a_provider_on_the_entry_point_is_called_with_the_session_and_the_organisation(monkeypatch):
    class Point:
        def load(self):
            return lambda db, organisation_id: {"org-1": "Asia/Kolkata"}.get(organisation_id)

    monkeypatch.setattr(org.metadata, "entry_points", lambda group: [Point()] if group == org.GROUP else [])
    assert org.organisation_timezone(object(), "org-1") == "Asia/Kolkata"
    assert org.organisation_timezone(object(), "org-2") is None  # none set: None, never a default zone
    assert str(org.organisation_zone(object(), "org-1")) == "Asia/Kolkata"
    assert org.organisation_zone(object(), "org-2") is None


def test_a_stored_name_that_is_not_a_zone_is_refused_not_used(monkeypatch):
    class Point:
        def load(self):
            return lambda db, organisation_id: "Not/AZone"

    monkeypatch.setattr(org.metadata, "entry_points", lambda group: [Point()])
    with pytest.raises(InvalidTimezoneError):
        org.organisation_zone(object(), "org-1")
