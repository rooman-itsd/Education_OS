"""DPDP gap D16: the Privacy Notice version a user acknowledges is the one registration records (tenancy's
`terms_version`, EOS_TERMS_VERSION or DEFAULT_TERMS_VERSION). The host wires identity's hook to it, so there is one
source; without the wiring identity knows no notice and nobody would be asked."""

from eos_tenancy.application import service as tenancy
from eos_testing import register_and_login
from eos_testing.tenancy import auth

NOTICE = "/api/v1/identity/me/notice"


def test_the_notice_version_is_the_registration_terms_version(client, monkeypatch):
    a = register_and_login(client, slug="d16-notice", academy_type="dance-academy")
    h = auth(a["token"])
    assert client.get(NOTICE, headers=h).json() == {
        "version": tenancy.terms_version(),
        "acknowledged": False,
        "acknowledged_at": None,
    }
    r = client.post(f"{NOTICE}/acknowledge", json={"version": tenancy.terms_version()}, headers=h)
    assert r.status_code == 200 and r.json()["acknowledged"] is True
    # a server whose pages are ahead of its code sets EOS_TERMS_VERSION: everyone is asked again
    monkeypatch.setenv("EOS_TERMS_VERSION", "2027-02-01")
    assert client.get(NOTICE, headers=h).json()["acknowledged"] is False
    assert client.get(NOTICE, headers=h).json()["version"] == "2027-02-01"
