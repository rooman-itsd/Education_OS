"""An index that starts with organisation_id on `scheduler_seeded_organisation_default`.

scheduler_0003 keyed the table on (job, organisation_id). Row-level security filters every query by organisation_id, and no index
began with it, so on PostgreSQL each such query read the whole table (found by apps/backend's
test_every_organisation_table_has_an_index_starting_with_organisation_id on a real server; SQLite cannot show it). Additive: an
index only, no row changes.

Revision ID: scheduler_0004
Revises: scheduler_0003
Create Date: 2026-12-01
"""

from __future__ import annotations

from alembic import op

revision = "scheduler_0004"
down_revision = "scheduler_0003"
branch_labels = None
depends_on = None

TABLE = "scheduler_seeded_organisation_default"
INDEX = "ix_scheduler_seeded_organisation_default_organisation_id"


def upgrade() -> None:
    op.create_index(INDEX, TABLE, ["organisation_id"])


def downgrade() -> None:
    op.drop_index(INDEX, table_name=TABLE)
