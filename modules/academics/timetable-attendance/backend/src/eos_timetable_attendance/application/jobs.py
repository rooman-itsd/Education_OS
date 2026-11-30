"""The scheduler jobs this module declares, on the entry point `eos.scheduler_jobs` (platform/scheduler), and the handler of each.

Both are organisation-scoped and idempotent. `default_cron` is the cadence the approved direction H asks for (closing expired
attendance sessions every five minutes, generating missing classes every fifteen); the scheduler seeds a default schedule only
for platform-scoped jobs today, so until it also seeds organisation-scoped ones an operator creates each organisation's schedule
(docs/reviewer-decisions.md)."""

from __future__ import annotations

from . import auto_close, generation

JOBS = {**auto_close.JOBS, **generation.JOBS}

# `scheduler.job.due` -> the handler that runs it (application/consumers.py)
HANDLERS = {auto_close.JOB_KEY: auto_close.run, generation.JOB_KEY: generation.run}
