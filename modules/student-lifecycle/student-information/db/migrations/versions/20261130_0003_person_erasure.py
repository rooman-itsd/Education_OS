"""Erasing a person (DPDP s.12(3), gap D9): `erased_at` on `student_information_person`.

DELETE /people/{id} anonymises the row instead of deleting it, because other modules hold the person id, and sets
erased_at; no route returns an erased person again. platform/audit's audit_redact_person() reads the column to
refuse redacting the trail of a person who has not been erased. Nullable without a default, so the upgrade is
metadata-only on Postgres and no row is rewritten; the table's row-level-security policy already covers it. Batch
mode makes the same revision work on SQLite, which the module's tests use.

Revision ID: student_information_0003
Revises: student_information_0002
Create Date: 2026-11-30
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "student_information_0003"
down_revision = "student_information_0002"
branch_labels = None
depends_on = None

PERSON = "student_information_person"


def upgrade() -> None:
    with op.batch_alter_table(PERSON) as batch:
        batch.add_column(sa.Column("erased_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table(PERSON) as batch:
        batch.drop_column("erased_at")
