"""Privacy Notice acknowledgements and data requests (DPDP gap D16): who acknowledged which notice version when, and
the register of withdrawal-of-consent, nomination, access, correction and erasure requests. Both tables carry
organisation_id and, on Postgres, the tenant_isolation row-level-security policy.

Revision ID: identity_0003
Revises: identity_0002
Create Date: 2026-11-30
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from eos_core.rls import POLICY

revision = "identity_0003"
down_revision = "identity_0002"
branch_labels = None
depends_on = None


def enable_rls(table: str) -> None:
    """Tenant isolation on Postgres: the app sets app.organisation_id per request (eos_core.rls.POLICY)."""
    if op.get_bind().dialect.name == "postgresql":
        op.execute(POLICY.format(table=table))


def upgrade() -> None:
    op.create_table(
        "identity_notice_acknowledgement",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organisation_id", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("user_id", sa.String(36), nullable=False),
        sa.Column("version", sa.String(40), nullable=False),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("organisation_id", "user_id", "version", name="uq_identity_notice_ack"),
    )
    op.create_index(
        "ix_identity_notice_acknowledgement_organisation_id", "identity_notice_acknowledgement", ["organisation_id"]
    )
    op.create_index("ix_identity_notice_acknowledgement_user_id", "identity_notice_acknowledgement", ["user_id"])
    enable_rls("identity_notice_acknowledgement")

    op.create_table(
        "identity_data_request",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organisation_id", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("user_id", sa.String(36), nullable=False),
        sa.Column("type", sa.String(30), nullable=False),
        sa.Column("details", sa.Text, nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_by", sa.String(36), nullable=True),
        sa.Column("resolution_note", sa.Text, nullable=True),
    )
    op.create_index("ix_identity_data_request_organisation_id", "identity_data_request", ["organisation_id"])
    op.create_index("ix_identity_data_request_user_id", "identity_data_request", ["user_id"])
    op.create_index("ix_identity_data_request_org_status", "identity_data_request", ["organisation_id", "status"])
    enable_rls("identity_data_request")


def downgrade() -> None:
    op.drop_table("identity_data_request")
    op.drop_table("identity_notice_acknowledgement")
