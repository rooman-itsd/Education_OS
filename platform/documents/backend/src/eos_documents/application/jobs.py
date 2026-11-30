"""Scheduled jobs owned by platform/documents (entry point `eos.scheduler_jobs`)."""

from __future__ import annotations

SWEEP_PENDING = "documents.sweep-pending-uploads"

JOBS: dict[str, dict[str, object]] = {
    SWEEP_PENDING: {
        "scope": "platform",
        "default_cron": "15 * * * *",  # hourly at :15
        "idempotent": True,
        "description": "Delete expired unconfirmed pending_upload intents and their staged objects.",
    }
}
