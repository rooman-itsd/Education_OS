"""The person-to-account read model, `examinations_person_account` (student-information's `person.account-linked`): which
person a sign-in account is, so a student's own reads (`/me/exam-schedule`, `/me/results`, `/me/hall-tickets`) find the rows
kept under the person id. One row per person per organisation. The table carries organisation_id and gets the
tenant_isolation row-level-security policy on Postgres (eos_core.rls.POLICY). No row is changed.

Revision ID: ex_0010
Revises: ex_0009
Create Date: 2026-11-30
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from eos_core.rls import POLICY

revision = "ex_0010"
down_revision = "ex_0009"
branch_labels = None
depends_on = None

TABLE = "examinations_person_account"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organisation_id", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("person_id", sa.String(36), nullable=False),
        sa.Column("identity_user_id", sa.String(36), nullable=True),
        sa.Column("linked_as_of", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("organisation_id", "person_id", name="uq_examinations_person_account"),
    )
    op.create_index(f"ix_{TABLE}_organisation_id", TABLE, ["organisation_id"])
    op.create_index("ix_examinations_person_account_user", TABLE, ["organisation_id", "identity_user_id"])
    if op.get_bind().dialect.name == "postgresql":
        op.execute(POLICY.format(table=TABLE))


def downgrade() -> None:
    op.drop_table(TABLE)
