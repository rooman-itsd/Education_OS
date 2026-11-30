"""Record which organisation-scoped default schedules were seeded, once per (job, organisation).

`scheduler_seeded_default` is keyed on the job alone (platform jobs). A job that runs once per organisation and ships a
`default_cron` (timetable-attendance's class generation every 15 minutes and session closure every 5) needs one seeded row
per organisation, so an organisation that deletes or retimes its default does not see it come back on restart, and two
schedulers starting together, or a scheduler and the activation consumer, create one schedule and not two: the second
insert on the composite key waits, then conflicts. Additive: no row is changed and no schedule is created here.

Revision ID: scheduler_0003
Revises: scheduler_0002
Create Date: 2026-12-01
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from eos_core.rls import POLICY

revision = "scheduler_0003"
down_revision = "scheduler_0002"
branch_labels = None
depends_on = None

TABLE = "scheduler_seeded_organisation_default"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("job", sa.String(120), primary_key=True),
        sa.Column("organisation_id", sa.String(36), primary_key=True),
        sa.Column("seeded_at", sa.DateTime(timezone=True), nullable=False),
    )
    if op.get_bind().dialect.name == "postgresql":
        op.execute(POLICY.format(table=TABLE))


def downgrade() -> None:
    op.drop_table(TABLE)
