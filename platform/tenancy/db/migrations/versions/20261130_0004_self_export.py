"""Self-service export (DPDP, gap D12): when an organisation administrator last downloaded the organisation's own
export, for the once-an-hour limit. No table is created here; tenancy_organisation stays the one table without
organisation_id (see tenancy_0001). Nullable: no organisation has exported itself yet.

Revision ID: tenancy_0004
Revises: tenancy_0003
Create Date: 2026-11-30
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "tenancy_0004"
down_revision = "tenancy_0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("tenancy_organisation") as batch:
        batch.add_column(sa.Column("last_self_export_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("tenancy_organisation") as batch:
        batch.drop_column("last_self_export_at")
