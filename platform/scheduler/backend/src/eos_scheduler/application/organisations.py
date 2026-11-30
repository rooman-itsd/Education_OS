"""How the scheduler learns which organisations are active without importing tenancy (repository rule 2).

Found on the `eos.active_organisations` entry-point group, which tenancy publishes, the same decoupling as
`eos.organisation_directory` (an organisation's name) and `eos.organisation_timezone`. An entry point and not a hook wired by
`apps/backend`: the scheduler runs as its own process (`python -m eos_scheduler`) and never executes the API's lifespan.

With no provider installed `active_ids()` returns nothing, and the scheduler logs that no organisation was seeded; an
organisation that activates later is seeded by the `tenancy.organisation.activated` consumer."""

from __future__ import annotations

import logging
from collections.abc import Callable
from importlib import metadata

from sqlalchemy.orm import Session

log = logging.getLogger("eos.scheduler")
GROUP = "eos.active_organisations"


def _discover() -> Callable[[Session], list[str]] | None:
    for point in metadata.entry_points(group=GROUP):
        return point.load()
    return None


def active_ids(db: Session) -> list[str]:
    """The ids of the organisations that can sign in, or [] when no provider is installed."""
    lookup = _discover()
    if lookup is None:
        log.warning("scheduler: no %s entry point is installed; existing organisations are not seeded", GROUP)
        return []
    return list(lookup(db))
