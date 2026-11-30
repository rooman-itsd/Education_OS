"""The person-status read model, `examinations_person_status` (student-information's `person.created` and `person.status-changed`):
a student's status as received, the source of the eligibility input "student status" (PRD FR-7). One row per person per
organisation. The table carries organisation_id and gets the tenant_isolation row-level-security policy on Postgres
(eos_core.rls.POLICY). No row is changed.

Revision ID: ex_0011
Revises: ex_0010
Create Date: 2026-11-30
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from eos_core.rls import POLICY

revision = "ex_0011"
down_revision = "ex_0010"
branch_labels = None
depends_on = None

TABLE = "examinations_person_status"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organisation_id", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("person_id", sa.String(36), nullable=False),
        sa.Column("status", sa.String(40), nullable=False),
        sa.Column("status_as_of", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("organisation_id", "person_id", name="uq_examinations_person_status"),
    )
    op.create_index(f"ix_{TABLE}_organisation_id", TABLE, ["organisation_id"])
    if op.get_bind().dialect.name == "postgresql":
        op.execute(POLICY.format(table=TABLE))


def downgrade() -> None:
    op.drop_table(TABLE)
