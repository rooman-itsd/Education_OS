"""Facts about an organisation that a module needs and may not import tenancy for (module standard rule 1): today, its
IANA time zone (decision D1: a time zone is an organisation setting, stored by platform/tenancy).

The lookup is found on the `eos.organisation_timezone` entry-point group, as `eos.organisation_directory` is for an
organisation's name. Deliberately not a hook assigned by `apps/backend` at startup (as `eos_core.workflow` is): the work
that needs a time zone, such as a scheduled job's handler, runs in the event-bus relay, which is its own process and never
executes the API's lifespan. An entry point is found by any process that has tenancy installed.

`organisation_timezone()` returns the IANA name, or None when the organisation has none set (a module must then say so and
not guess one: there is no default zone). It raises `OrganisationTimezoneUnavailableError` when no provider is installed in
this process, which is a deployment fault and not an organisation without a setting.

Every instant stays UTC (`datetime` with `tzinfo=UTC`); the zone only turns an organisation's wall-clock times (a class at
09:00 on a given date) into instants and back."""

from __future__ import annotations

import zoneinfo
from collections.abc import Callable
from importlib import metadata

GROUP = "eos.organisation_timezone"

_Lookup = Callable[..., "str | None"]
_lookup: _Lookup | None = None
_looked = False


class OrganisationTimezoneUnavailableError(RuntimeError):
    """No provider of organisation time zones is installed in this process."""


class InvalidTimezoneError(ValueError):
    """Not an IANA time zone name the platform's time zone database knows."""


def validate_timezone(name: object) -> str:
    """The name, when it is an IANA time zone this process knows (`Asia/Kolkata`, `Europe/London`, `UTC`). The check is
    against the database's own list, so a path-like or abbreviated string (`../x`, `IST`, ``) is refused."""
    if not isinstance(name, str) or not name or name != name.strip():
        raise InvalidTimezoneError("timezone must be an IANA time zone name such as Asia/Kolkata")
    if name not in zoneinfo.available_timezones():
        raise InvalidTimezoneError(f"{name!r} is not an IANA time zone name")
    return name


def _discover() -> _Lookup | None:
    """The first registered lookup. One module (tenancy) owns organisations, so there is never a second."""
    for point in metadata.entry_points(group=GROUP):
        return point.load()
    return None


def organisation_timezone(db, organisation_id: str) -> str | None:
    """The organisation's IANA time zone, or None when none is set."""
    global _lookup, _looked
    if not _looked:
        _lookup, _looked = _discover(), True
    if _lookup is None:
        raise OrganisationTimezoneUnavailableError(f"no {GROUP} entry point is installed in this process")
    return _lookup(db, organisation_id)


def organisation_zone(db, organisation_id: str) -> zoneinfo.ZoneInfo | None:
    """The same as a `ZoneInfo`, or None when none is set."""
    name = organisation_timezone(db, organisation_id)
    return None if name is None else zoneinfo.ZoneInfo(validate_timezone(name))


def reset_cache() -> None:
    """Tests that install or remove the entry point call this; nothing else needs it."""
    global _lookup, _looked
    _lookup, _looked = None, False
