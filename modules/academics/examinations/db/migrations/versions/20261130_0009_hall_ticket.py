"""The hall ticket table, `examinations_hall_ticket` (PRD FR-8): one row per ticket of a student in an exam cycle. A partial
unique index allows one current (issued or withheld) ticket per student and cycle; a revoked ticket is kept, so issuing
again adds a row. The table carries organisation_id and gets the tenant_isolation row-level-security policy on Postgres
(eos_core.rls.POLICY). No row is changed.

Revision ID: ex_0009
Revises: ex_0008
Create Date: 2026-11-30
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from eos_core.rls import POLICY

revision = "ex_0009"
down_revision = "ex_0008"
branch_labels = None
depends_on = None

P = "examinations_"
TABLE = f"{P}hall_ticket"
CURRENT = sa.text("status in ('issued', 'withheld')")


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organisation_id", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("exam_cycle_id", sa.String(36), sa.ForeignKey(f"{P}exam_cycle.id"), nullable=False),
        sa.Column("student_id", sa.String(36), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("exam_paper_ids", sa.JSON, nullable=False),
        sa.Column("document_id", sa.String(36), nullable=True),
        sa.Column("reason", sa.String(500), nullable=True),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("issued_by", sa.String(36), nullable=True),
    )
    op.create_index(f"ix_{TABLE}_organisation_id", TABLE, ["organisation_id"])
    op.create_index(f"ix_{TABLE}_exam_cycle_id", TABLE, ["exam_cycle_id"])
    op.create_index(f"ix_{TABLE}_student", TABLE, ["organisation_id", "student_id"])
    op.create_index(
        "uq_examinations_hall_ticket_current",
        TABLE,
        ["organisation_id", "exam_cycle_id", "student_id"],
        unique=True,
        postgresql_where=CURRENT,
        sqlite_where=CURRENT,
    )
    if op.get_bind().dialect.name == "postgresql":
        op.execute(POLICY.format(table=TABLE))


def downgrade() -> None:
    op.drop_table(TABLE)
