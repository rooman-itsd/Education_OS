"""The organisation's IANA time zone (decision D1): `tenancy_organisation.timezone`, nullable. No table is created and no row
is changed: an organisation that never set one has none, and a module that needs one says so instead of assuming a zone
(there is no default). Every timestamp stays UTC; the zone only turns an organisation's wall-clock times into instants.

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
        batch.add_column(sa.Column("timezone", sa.String(64), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("tenancy_organisation") as batch:
        batch.drop_column("timezone")
