from __future__ import annotations

from datetime import UTC, datetime

from eos_core.db import Base, TenantMixin, TimestampMixin, new_id
from sqlalchemy import JSON, Boolean, DateTime, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column


class User(Base, TenantMixin, TimestampMixin):
    """A person who can sign in. organisation_id is NULL only for super admins (platform operators)."""

    __tablename__ = "identity_user"
    __table_args__ = (
        UniqueConstraint("organisation_id", "email", name="uq_identity_user_org_email"),
        # ADR-0006: one realm subject maps to one user of the organisation whose slug is the realm.
        Index("ix_identity_user_org_oidc_subject", "organisation_id", "oidc_subject", unique=True),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    email: Mapped[str] = mapped_column(String(254), index=True)
    name: Mapped[str] = mapped_column(String(200))
    password_hash: Mapped[str] = mapped_column(String(300))
    roles: Mapped[list] = mapped_column(JSON, default=list)
    is_super_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(20), default="active")  # active | disabled
    # The `sub` Keycloak issues for this person in the organisation's realm; set at first OIDC sign-in by
    # verified email, then the lookup key. NULL for users who have never signed in through the provider.
    oidc_subject: Mapped[str | None] = mapped_column(String(255), nullable=True)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "organisation_id": self.organisation_id,
            "email": self.email,
            "name": self.name,
            "roles": list(self.roles or []),
            "is_super_admin": self.is_super_admin,
            "status": self.status,
            "oidc_linked": self.oidc_subject is not None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


def _iso(at: datetime | None) -> str | None:
    """ISO 8601 in UTC with the offset: the column is stored with a time zone, but SQLite reads it back naive."""
    if at is None:
        return None
    return (at if at.tzinfo else at.replace(tzinfo=UTC)).isoformat()


class NoticeAcknowledgement(Base, TenantMixin, TimestampMixin):
    """A user acknowledged one version of the Privacy Notice (DPDP gap D16): who, which version, when. One row per
    user and version; a new version needs a new row, so everyone is asked again when the notice changes."""

    __tablename__ = "identity_notice_acknowledgement"
    __table_args__ = (UniqueConstraint("organisation_id", "user_id", "version", name="uq_identity_notice_ack"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    version: Mapped[str] = mapped_column(String(40))
    acknowledged_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    def to_dict(self) -> dict:
        return {"version": self.version, "acknowledged": True, "acknowledged_at": _iso(self.acknowledged_at)}


class DataRequest(Base, TenantMixin, TimestampMixin):
    """A data principal's request to the organisation (DPDP s.6(4) withdrawal of consent, s.11 access, s.12
    correction and erasure, s.14 nomination): a register the Grievance Officer and admins work through, not an
    action. Closed with a note on what was done."""

    __tablename__ = "identity_data_request"
    __table_args__ = (Index("ix_identity_data_request_org_status", "organisation_id", "status"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    type: Mapped[str] = mapped_column(String(30))
    details: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="open")  # open | closed
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    resolution_note: Mapped[str | None] = mapped_column(Text, nullable=True)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "organisation_id": self.organisation_id,
            "user_id": self.user_id,
            "type": self.type,
            "details": self.details or "",
            "status": self.status,
            "created_at": _iso(self.created_at),
            "closed_at": _iso(self.closed_at),
            "closed_by": self.closed_by,
            "resolution_note": self.resolution_note,
        }
