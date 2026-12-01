"""Moderation is completed explicitly (approved direction L): `examinations_exam_paper.moderation_completed_at` and
`moderation_completed_by`, both nullable. A paper in `moderation` is locked only after the assigned moderator completes it; until
then it is still being moderated. No row is changed: a paper already in `moderation` has no completion and must be completed
before it can be locked, and a paper already `locked` is untouched. Downgrade drops the two columns.

Revision ID: ex_0013
Revises: ex_0012
Create Date: 2026-12-01
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "ex_0013"
down_revision = "ex_0012"
branch_labels = None
depends_on = None

TABLE = "examinations_exam_paper"


def upgrade() -> None:
    op.add_column(TABLE, sa.Column("moderation_completed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(TABLE, sa.Column("moderation_completed_by", sa.String(36), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table(TABLE) as batch:
        batch.drop_column("moderation_completed_by")
        batch.drop_column("moderation_completed_at")
