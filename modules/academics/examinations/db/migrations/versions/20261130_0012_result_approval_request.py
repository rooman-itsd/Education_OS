"""Results approval goes through platform/workflow (approved direction A): the result row records the workflow request it was
submitted in, `approval_set_id` (the `examinations.result_set` id) and `approval_request_id`. Both are nullable and no row is
changed: `approved` and `published` results keep their status, approver and audit trail, and a `department_approved` row (a
partial approval of the retired module-owned flow) is left as it is and can be submitted to workflow like a computed one. The
new status `pending_approval` needs no schema change (status is a string).

Revision ID: ex_0012
Revises: ex_0011
Create Date: 2026-11-30
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "ex_0012"
down_revision = "ex_0011"
branch_labels = None
depends_on = None

TABLE = "examinations_result"
INDEX = "ix_examinations_result_approval_set_id"


def upgrade() -> None:
    op.add_column(TABLE, sa.Column("approval_set_id", sa.String(36), nullable=True))
    op.add_column(TABLE, sa.Column("approval_request_id", sa.String(36), nullable=True))
    op.create_index(INDEX, TABLE, ["approval_set_id"])


def downgrade() -> None:
    op.drop_index(INDEX, table_name=TABLE)
    with op.batch_alter_table(TABLE) as batch:
        batch.drop_column("approval_request_id")
        batch.drop_column("approval_set_id")
