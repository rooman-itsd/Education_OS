from __future__ import annotations

import logging
import math
import os
import re
import secrets
from datetime import UTC, datetime, timedelta

from eos_billing.application import service as billing
from eos_core import events
from eos_core.config import load_profiles
from eos_core.db import scoped, utcnow
from eos_core.entitlement import compute_entitlement
from eos_core.organisation import InvalidTimezoneError, validate_timezone
from eos_core.security import create_token
from eos_core.settings import settings
from eos_core.tenant import organisation_scope, platform_scope
from eos_identity.application import service as identity
from eos_notification.application import messages
from eos_notification.domain.errors import NotificationError
from sqlalchemy import or_, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from ..domain.models import Organisation, OrganisationModule, RegistrationToken
from . import tables

log = logging.getLogger("eos.tenancy")

AUTO_APPROVE = settings.auto_approve  # module-level so tests can flip it
clock = utcnow  # module-level so tests can move time past the retention period
EXPORT_SCHEMA_VERSION = 1
DEFAULT_RETENTION_DAYS = 30
DEFAULT_SELF_EXPORT_INTERVAL_MINUTES = 60  # an organisation administrator's own export: at most one per interval
SLUG_RE = re.compile(r"^[a-z0-9-]{3,40}$")
RESERVED = {"admin", "api", "www", "app", "platform"}
TOKEN_TTL = timedelta(hours=48)  # a verification token's life; also how its issue time is derived (expires - TTL)
RESEND_COOLDOWN = timedelta(seconds=60)  # between two verification emails for one organisation
RESEND_MAX_PER_DAY = 5  # verification emails per organisation in any 24 hours, the registration's included
# The version of the Terms of Service and Privacy Notice the public site shows at registration
# (modules/student-lifecycle/web-portal-cms, public/legal.ts LEGAL_VERSION). Change both together when either
# document changes; EOS_TERMS_VERSION overrides it on a server whose pages are ahead of its code.
DEFAULT_TERMS_VERSION = "2026-11-20"


def terms_version() -> str:
    """The Terms of Service / Privacy Notice version a registration accepts now. EOS_TERMS_VERSION."""
    return (os.environ.get("EOS_TERMS_VERSION") or DEFAULT_TERMS_VERSION).strip()[:40]


def terms_status(org: Organisation) -> dict:
    """Whether the organisation has accepted the Terms of Service / Privacy Notice in force now (DPDP, gap D17).
    False for an organisation that accepted an older version, or registered before the version was kept (null).
    The admin screens ask an organisation administrator to accept again; sign-in is never blocked on it."""
    current = terms_version()
    return {"terms_version_current": current, "terms_current": org.terms_version == current}


def organisation_view(org: Organisation, **extra) -> dict:
    """The organisation as its own administrators and the super admin read it: the record plus terms_status."""
    return {**org.to_dict(**extra), **terms_status(org)}


class TenancyError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


class ExportRateLimitedError(TenancyError):
    """The organisation exported itself less than an interval ago. 429 with code export_rate_limited."""

    code = "export_rate_limited"

    def __init__(self, retry_after: int):
        super().__init__(
            f"this organisation's export was downloaded less than {self_export_interval_minutes()} minutes ago; "
            f"retry after {retry_after} seconds",
            429,
        )
        self.retry_after = retry_after


def academy_types() -> list[dict]:
    return [
        {
            "id": p["profile"],
            "title": p["title"],
            "description": p.get("description", ""),
            "specialized_suites": p["suites"].get("specialized", []),
        }
        for p in load_profiles().values()
    ]


def register(
    db: Session,
    *,
    organisation_name: str,
    slug: str,
    academy_type: str,
    admin: dict,
    country: str | None = None,
    accepted_terms: bool = False,
) -> tuple[Organisation, str]:
    if not settings.registration_open:
        raise TenancyError("registration is closed", 403)
    if not accepted_terms:
        raise TenancyError("terms must be accepted")
    if not SLUG_RE.match(slug) or slug in RESERVED:
        raise TenancyError("slug must be 3-40 chars of a-z, 0-9, - and not reserved")
    if academy_type not in load_profiles():
        raise TenancyError(f"unknown academy type {academy_type}")
    with platform_scope():
        if db.scalar(select(Organisation).where(Organisation.slug == slug)):
            raise TenancyError("slug already in use", 409)
    org = Organisation(
        name=organisation_name,
        slug=slug,
        academy_type=academy_type,
        country=country,
        terms_version=terms_version(),
        terms_accepted_at=clock(),
    )
    db.add(org)
    db.flush()
    with organisation_scope(org.id):
        admin_user = identity.create_user(
            db,
            organisation_id=org.id,
            email=admin["email"],
            name=admin["name"],
            password=admin["password"],
            roles=["org-admin"],
        )
        org.terms_accepted_by = admin_user.id  # the administrator who ticked the box, on the organisation's behalf
        token = secrets.token_urlsafe(32)
        issued = RegistrationToken(
            organisation_id=org.id,
            token=token,
            email=admin["email"].lower(),
            expires_at=utcnow() + TOKEN_TTL,
        )
        db.add(issued)
        db.flush()
        billing.start_trial(db, organisation_id=org.id)
        events.publish(
            db,
            "tenancy.organisation.registered",
            org.id,
            {
                "organisation_id": org.id,
                "slug": slug,
                "academy_type": academy_type,
                "admin_email": admin["email"],
                "terms_version": org.terms_version,
            },
        )
        # Recorded in this transaction, sent only after it commits. The token is passed in memory only:
        # notification never stores, logs or publishes it.
        try:
            accepted = messages.accept_in_transaction(
                db,
                template="tenancy.organisation.verify",
                recipient={"address": admin["email"]},
                variables={"organisation_name": organisation_name, "token": token, "token_id": issued.id},
                client_token=f"tenancy:verify:{issued.id}",
            )
        except NotificationError as e:
            # Refused before anything was written (503 when no transport is configured). Without the mail the
            # admin cannot verify, so the registration is not kept.
            db.rollback()
            raise TenancyError(f"verification email cannot be sent: {e.detail}", e.status) from e
    db.commit()
    _deliver_verification(accepted)
    return org, token


def resend_verification(db: Session, *, slug: str, email: str) -> None:
    """Issue a new verification token for an organisation still awaiting verification and mail it to the address
    that registered it. The verification email carries a secret that is never stored, so a mail lost to a
    provider failure (or a closed tab) cannot be re-sent as is: this is the only way to recover.

    Answers the same way whether or not anything was sent, so it cannot be used to learn which slugs and
    addresses are registered, and it cannot be used to mail anyone but the registering address. Limited per
    organisation: one mail per RESEND_COOLDOWN and RESEND_MAX_PER_DAY in 24 hours; anything beyond is dropped.
    Earlier unused tokens stop working, so only the newest mail's token verifies."""
    with platform_scope():
        org = db.scalar(select(Organisation).where(Organisation.slug == slug))
        if org is None or org.status != "pending_verification":
            return
        issued = list(
            db.scalars(
                select(RegistrationToken)
                .where(RegistrationToken.organisation_id == org.id)
                .order_by(RegistrationToken.expires_at.desc())
            )
        )
    if not issued or issued[0].email != email.strip().lower():
        return
    now = utcnow()
    issued_at = [_aware(t.expires_at) - TOKEN_TTL for t in issued]
    if issued_at[0] > now - RESEND_COOLDOWN:
        log.info("verification resend for %s dropped: cooldown", org.id)
        return
    if sum(1 for at in issued_at if at > now - timedelta(days=1)) >= RESEND_MAX_PER_DAY:
        log.info("verification resend for %s dropped: daily limit", org.id)
        return
    with organisation_scope(org.id):
        for old in issued:
            old.used = True  # only the newest token verifies
        token = secrets.token_urlsafe(32)
        fresh = RegistrationToken(
            organisation_id=org.id, token=token, email=issued[0].email, expires_at=now + TOKEN_TTL
        )
        db.add(fresh)
        db.flush()
        try:
            accepted = messages.accept_in_transaction(
                db,
                template="tenancy.organisation.verify",
                recipient={"address": fresh.email},
                variables={"organisation_name": org.name, "token": token, "token_id": fresh.id},
                client_token=f"tenancy:verify:{fresh.id}",
            )
        except NotificationError as e:
            db.rollback()  # no transport: keep the earlier token valid rather than issue one nobody receives
            raise TenancyError(f"verification email cannot be sent: {e.detail}", e.status) from e
    db.commit()
    _deliver_verification(accepted)


def _deliver_verification(accepted: messages.Accepted) -> None:
    """Send the verification mail now that the registration is committed. A delivery problem does not fail the
    request: the organisation exists, and a retry would only meet "slug already in use". The message's own status
    records the outcome. If the process stops before this runs, the mail is never sent (its token is gone):
    durable dispatch is the outbox relay's job (#83)."""
    try:
        message = messages.deliver_accepted(accepted)
    except Exception as e:
        # The id and the exception type only: the address and the token must not reach the log.
        log.warning("verification mail %s not delivered: %s", accepted.message.id, type(e).__name__)
        return
    if message.status not in ("sent", "delivered"):
        log.warning("verification mail %s is %s, not sent", message.id, message.status)


def verify(db: Session, token: str) -> Organisation:
    with platform_scope():
        rt = db.scalar(select(RegistrationToken).where(RegistrationToken.token == token))
        if not rt or rt.used or rt.expires_at.replace(tzinfo=None) < utcnow().replace(tzinfo=None):
            raise TenancyError("invalid or expired token", 400)
        org = db.get(Organisation, rt.organisation_id)
        rt.used = True
        events.publish(
            db, "tenancy.organisation.verified", org.id, {"organisation_id": org.id, "academy_type": org.academy_type}
        )
        if AUTO_APPROVE:
            _activate(db, org, approved_by=None, reason="auto-approved")
        else:
            org.status = "pending_approval"
            events.publish(
                db,
                "tenancy.package.requested",
                org.id,
                {"organisation_id": org.id, "academy_type": org.academy_type, "kind": "registration"},
            )
        db.commit()
        return org


def _activate(db: Session, org: Organisation, *, approved_by: str | None, reason: str) -> None:
    org.status, org.status_reason = "active", reason
    events.publish(
        db,
        "tenancy.organisation.approved",
        org.id,
        {"organisation_id": org.id, "academy_type": org.academy_type, "approved_by": approved_by},
        actor=approved_by,
    )
    events.publish(db, "tenancy.organisation.activated", org.id, {"organisation_id": org.id})
    # The approval email is notification's, on tenancy.organisation.approved (its consumer mails the admins).


def approve(db: Session, organisation_id: str, *, approved_by: str, reason: str = "") -> Organisation:
    """Super admin approves the academic package: at registration, or a requested package change."""
    org = get_organisation(db, organisation_id)
    with platform_scope():
        if org.requested_academy_type:
            previous = org.academy_type
            org.academy_type, org.requested_academy_type = org.requested_academy_type, None
            events.publish(
                db,
                "tenancy.package.changed",
                org.id,
                {"organisation_id": org.id, "from": previous, "to": org.academy_type, "approved_by": approved_by},
                actor=approved_by,
            )
            _changed(db, org.id)
            # The admins' email is notification's, on tenancy.package.changed (template tenancy.package.changed).
            if org.status == "active":
                db.commit()
                return org
        if org.status != "pending_approval":
            raise TenancyError(f"organisation is {org.status}, nothing to approve", 409)
        _activate(db, org, approved_by=approved_by, reason=reason or "approved")
        db.commit()
    return org


def request_package(db: Session, organisation_id: str, academy_type: str) -> Organisation:
    """An organisation asks to switch academic package. Takes effect only when a super admin approves."""
    if academy_type not in load_profiles():
        raise TenancyError(f"unknown academy type {academy_type}")
    org = get_organisation(db, organisation_id)
    if academy_type == org.academy_type:
        raise TenancyError("already on this academic package", 409)
    with platform_scope():
        org.requested_academy_type = academy_type
        events.publish(
            db,
            "tenancy.package.requested",
            org.id,
            {"organisation_id": org.id, "academy_type": academy_type, "kind": "change"},
        )
        db.commit()
    return org


def organisation_status(db: Session, organisation_id: str) -> str | None:
    with platform_scope():
        org = db.get(Organisation, organisation_id)
    return org.status if org else None


def organisation_name(db: Session, organisation_id: str) -> str | None:
    """The display name, for a platform service that may not import tenancy. Published on the
    `eos.organisation_directory` entry point, so a process that is not the API (the event-bus relay, the
    scheduler) finds it too; platform/notification renders it into every organisation-facing template."""
    with platform_scope():
        org = db.get(Organisation, organisation_id)
    return org.name if org else None


def active_organisation_ids(db: Session) -> list[str]:
    """The ids of the organisations that can sign in (status `active`), for a platform service that may not import tenancy.
    Published on the `eos.active_organisations` entry point; platform/scheduler seeds each one's default schedules from it."""
    with platform_scope():
        return list(
            db.scalars(select(Organisation.id).where(Organisation.status == "active").order_by(Organisation.created_at))
        )


def organisation_timezone(db: Session, organisation_id: str) -> str | None:
    """The organisation's IANA time zone, or None when none is set. Published on the `eos.organisation_timezone` entry
    point (eos_core.organisation), so a process that is not the API (the event-bus relay running a scheduled job's
    handler) finds it too; a module that may not import tenancy reads it through eos_core."""
    with platform_scope():
        org = db.get(Organisation, organisation_id)
    return org.timezone if org else None


def set_timezone(db: Session, organisation_id: str, timezone: str | None) -> Organisation:
    """Set (or clear, with None) the organisation's IANA time zone. 400 for a name that is not one."""
    if timezone is not None:
        try:
            timezone = validate_timezone(timezone)
        except InvalidTimezoneError as err:
            raise TenancyError(str(err), 400) from err
    org = get_organisation(db, organisation_id)
    with platform_scope():
        org.timezone = timezone
        db.commit()
    return org


def organisation_id_for_slug(db: Session, slug: str) -> str | None:
    with platform_scope():
        org = db.scalar(select(Organisation).where(Organisation.slug == slug))
    return org.id if org else None


def accept_terms(db: Session, organisation_id: str, *, user_id: str, version: str | None = None) -> Organisation:
    """An organisation administrator accepts the Terms of Service / Privacy Notice version in force now, on the
    organisation's behalf (DPDP, gap D17): the version, the time and the user are recorded on the organisation, as
    at registration, and tenancy.organisation.terms_accepted keeps the change (with the version it replaces).

    `version`, when given, is the version the administrator was shown; if the terms changed again in between it
    is refused (409 terms_version_mismatch) rather than recording consent to a text they did not see. Accepting
    the version already accepted changes nothing and publishes nothing."""
    current = terms_version()
    if version is not None and version.strip() != current:
        raise TenancyError(
            f"terms_version_mismatch: the version in force is {current}, not {version.strip()[:40]}; "
            "reload the page and read the terms again",
            409,
        )
    org = get_organisation(db, organisation_id)
    if org.terms_version == current:
        return org
    with platform_scope():
        previous = org.terms_version
        org.terms_version, org.terms_accepted_at, org.terms_accepted_by = current, clock(), user_id
        events.publish(
            db,
            "tenancy.organisation.terms_accepted",
            org.id,
            {
                "organisation_id": org.id,
                "terms_version": current,
                "previous_version": previous,
                "accepted_by": user_id,
                "accepted_at": org.terms_accepted_at.isoformat(),
            },
            actor=user_id,
        )
        db.commit()
    return org


def get_organisation(db: Session, organisation_id: str) -> Organisation:
    with platform_scope():
        org = db.get(Organisation, organisation_id)
    if not org:
        raise TenancyError("organisation not found", 404)
    return org


def entitlement(db: Session, organisation_id: str) -> dict:
    org = get_organisation(db, organisation_id)
    profile = load_profiles()[org.academy_type]
    plan = billing.current_plan(db, organisation_id)
    with organisation_scope(organisation_id):
        rows = list(db.scalars(scoped(db, select(OrganisationModule), OrganisationModule)))
    overrides = [r.module for r in rows if r.override and r.enabled]
    disabled = [r.module for r in rows if not r.enabled]
    ent = compute_entitlement(profile, plan, overrides=overrides, disabled=disabled)
    sub = billing.get_subscription(db, organisation_id)
    return {
        "organisation_id": organisation_id,
        **ent,
        "status": org.status,
        "subscription_status": sub.status if sub else None,
        "trial_ends_at": sub.trial_ends_at.isoformat() if sub and sub.trial_ends_at else None,
        "evaluated_at": utcnow().isoformat(),
    }


def toggle_module(db: Session, organisation_id: str, module: str, enabled: bool) -> dict:
    org = get_organisation(db, organisation_id)
    profile = load_profiles()[org.academy_type]
    plan = billing.current_plan(db, organisation_id)
    if enabled and module not in compute_entitlement(profile, plan)["modules"]:
        raise TenancyError("module is not in the current plan; upgrade to unlock it", 402)
    with organisation_scope(organisation_id):
        row = db.scalar(
            scoped(db, select(OrganisationModule), OrganisationModule).where(OrganisationModule.module == module)
        )
        if not row:
            row = OrganisationModule(organisation_id=organisation_id, module=module)
            db.add(row)
        row.enabled = enabled
        _changed(db, organisation_id)
    db.commit()
    return entitlement(db, organisation_id)


def _changed(db: Session, organisation_id: str) -> None:
    events.publish(db, "tenancy.entitlement.changed", organisation_id, {"organisation_id": organisation_id})


# ---- super admin ----


def list_organisations(
    db: Session, *, status: str | None = None, plan: str | None = None, academy_type: str | None = None
) -> list[dict]:
    with platform_scope():
        q = select(Organisation).order_by(Organisation.created_at.desc())
        if status:
            q = q.where(Organisation.status == status)
        if academy_type:
            q = q.where(Organisation.academy_type == academy_type)
        orgs = list(db.scalars(q))
        out = []
        for o in orgs:
            sub = billing.get_subscription(db, o.id)
            if plan and (not sub or sub.plan_id != plan):
                continue
            out.append(
                o.to_dict(
                    plan=sub.plan_id if sub else None,
                    trial_ends_at=sub.trial_ends_at.isoformat() if sub and sub.trial_ends_at else None,
                )
            )
        return out


def set_status(db: Session, organisation_id: str, status: str, reason: str) -> Organisation:
    from ..domain.models import STATUSES

    if status not in STATUSES:
        raise TenancyError(f"status must be one of {STATUSES}")
    org = get_organisation(db, organisation_id)
    with platform_scope():
        prev_status = org.status
        org.status, org.status_reason = status, reason
        name = {"active": "activated", "suspended": "suspended", "archived": "archived"}.get(status, "status_changed")
        events.publish(
            db,
            f"tenancy.organisation.{name}",
            org.id,
            # previous_status lets a consumer tell a refused registration (pending_* -> archived/suspended) from
            # an active organisation being suspended or closed, and a reactivation from a first activation.
            {"organisation_id": org.id, "reason": reason, "previous_status": prev_status},
        )
        # The admins' email is notification's, chosen from this event and previous_status: rejected (from pending_*),
        # suspended or closed (from active), reactivated (back to active).
        db.commit()
    return org


def reject(db: Session, organisation_id: str, *, rejected_by: str, reason: str = "") -> Organisation:  # noqa: ARG001
    """Super admin refuses a registration awaiting approval: the organisation is archived (closed for good,
    as the admin console's approval queue does through PUT /status) and the registering address is told why."""
    org = get_organisation(db, organisation_id)
    if org.status != "pending_approval":
        raise TenancyError(f"organisation is {org.status}, nothing to reject", 409)
    return set_status(db, organisation_id, "archived", reason=reason or "registration rejected")


def set_overrides(db: Session, organisation_id: str, grant: list[str], revoke: list[str], reason: str) -> dict:
    get_organisation(db, organisation_id)
    with organisation_scope(organisation_id):
        for module, on in [(m, True) for m in grant] + [(m, False) for m in revoke]:
            row = db.scalar(
                scoped(db, select(OrganisationModule), OrganisationModule).where(OrganisationModule.module == module)
            )
            if not row:
                row = OrganisationModule(organisation_id=organisation_id, module=module)
                db.add(row)
            row.override, row.enabled, row.reason = on, on, reason
        _changed(db, organisation_id)
    db.commit()
    return entitlement(db, organisation_id)


def impersonate(db: Session, *, organisation_id: str, user_id: str, super_admin_id: str, reason: str) -> dict:
    org = get_organisation(db, organisation_id)
    user = identity.get_user(db, user_id)
    if not user or user.organisation_id != org.id:
        raise TenancyError("user is not in that organisation", 404)
    events.publish(
        db,
        "tenancy.impersonation.started",
        org.id,
        {"organisation_id": org.id, "user_id": user_id, "super_admin_id": super_admin_id, "reason": reason},
        actor=super_admin_id,
    )
    db.commit()
    token = create_token(
        user_id=user.id,
        organisation_id=org.id,
        roles=identity.person_roles(user.roles),  # no person may carry `service`, impersonated or not
        impersonated_by=super_admin_id,
        ttl_minutes=60,
    )
    return {"token": token, "expires_in_minutes": 60}


# ---- export and deletion with retention (DPDP, ADR-0005 "exports and deletion must work per organisation") ----


def retention_days() -> int:
    """How long an archived organisation's rows are kept before a purge may run. EOS_ORGANISATION_RETENTION_DAYS."""
    return int(os.environ.get("EOS_ORGANISATION_RETENTION_DAYS", str(DEFAULT_RETENTION_DAYS)))


def _aware(moment: datetime) -> datetime:
    """SQLite hands timezone-aware columns back naive; everything stored here is UTC."""
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def self_export_interval_minutes() -> int:
    """How often an organisation administrator may download the organisation's own export.
    TENANCY_SELF_EXPORT_INTERVAL_MINUTES, default 60."""
    raw = os.environ.get("TENANCY_SELF_EXPORT_INTERVAL_MINUTES", str(DEFAULT_SELF_EXPORT_INTERVAL_MINUTES))
    return max(0, int(raw))


def export_own_organisation(db: Session, organisation_id: str, *, actor: str) -> dict:
    """The organisation administrator's own export (DPDP, gap D12): the same document as the super admin's
    export_organisation, for the caller's organisation only, at most once per self_export_interval_minutes().

    The slot is claimed with one conditional UPDATE, so two requests at the same moment cannot both pass (on
    PostgreSQL the second waits for the first's row lock, then finds the new time). The claim commits with the
    export and its event; if the export fails, it is rolled back and the slot stays free."""
    org = get_organisation(db, organisation_id)
    now = clock()
    window = timedelta(minutes=self_export_interval_minutes())
    with platform_scope():
        claimed = db.execute(
            update(Organisation)
            .where(Organisation.id == org.id)
            .where(or_(Organisation.last_self_export_at.is_(None), Organisation.last_self_export_at <= now - window))
            .values(last_self_export_at=now)
            .execution_options(synchronize_session=False)
        ).rowcount
        if not claimed:
            last = db.scalar(select(Organisation.last_self_export_at).where(Organisation.id == org.id))
            db.rollback()
            wait = (_aware(last) + window - now).total_seconds() if last else 1
            raise ExportRateLimitedError(max(1, math.ceil(wait)))
    return export_organisation(db, organisation_id, actor=actor, self_service=True)


def export_organisation(db: Session, organisation_id: str, *, actor: str, self_service: bool = False) -> dict:
    """Everything the platform holds about one organisation: its record and, for every table that carries
    organisation_id (known models and any other table in the database), its rows as column -> JSON-safe value.
    Secrets (password hashes, tokens) are redacted. `files` lists document references; the files themselves follow
    once platform/documents exists. Runs in platform scope and leaves an audit event in the outbox, whose
    self_service tells the organisation administrator's own export from a super admin's."""
    org = get_organisation(db, organisation_id)
    with platform_scope():
        exported: dict[str, list[dict]] = {}
        references: list[dict] = []
        for table in [tables.organisation_row_table(), *tables.organisation_tables(db)]:
            rows = tables.export_rows(db, table, organisation_id)
            exported[table.name] = rows
            references += tables.file_references(table.name, rows)
        exported_at = clock()
        events.publish(
            db,
            "tenancy.organisation.exported",
            org.id,
            {
                "organisation_id": org.id,
                "actor": actor,
                "self_service": self_service,
                "tables": len(exported),
                "rows": sum(len(r) for r in exported.values()),
            },
            actor=actor,
        )
        db.commit()
    return {
        "schema_version": EXPORT_SCHEMA_VERSION,
        "exported_at": exported_at.isoformat(),
        "exported_by": actor,
        "organisation": org.to_dict(),
        "row_counts": {name: len(rows) for name, rows in exported.items()},
        "tables": exported,
        "files": {
            "note": "platform/documents is not built yet: these are references only; the files follow once it exists.",
            "references": references,
        },
    }


def _has_paid_invoices(db: Session, organisation_id: str) -> bool:
    return any(i["status"] == "paid" for i in billing.list_invoices(db, organisation_id))


def request_deletion(
    db: Session, organisation_id: str, *, requested_by: str, reason: str = "", confirm_slug: str | None = None
) -> Organisation:
    """Archive the organisation and start the retention clock. Its users cannot sign in from now on (identity
    refuses any status but active). An active organisation with paid invoices is refused unless confirm_slug
    names it, so a paying customer is never archived by a slip."""
    org = get_organisation(db, organisation_id)
    if org.delete_after is not None:
        raise TenancyError(f"deletion already requested; rows are purged after {org.delete_after.isoformat()}", 409)
    if org.status == "active" and _has_paid_invoices(db, org.id) and confirm_slug != org.slug:
        raise TenancyError(
            "organisation is active with paid invoices; repeat the request with confirm_slug set to its slug", 409
        )
    now = clock()
    with platform_scope():
        org.status_before_deletion, org.status = org.status, "archived"
        org.status_reason = reason or "deletion requested"
        org.delete_after = now + timedelta(days=retention_days())
        org.deletion_requested_by, org.deletion_requested_at = requested_by, now
        payload = {
            "organisation_id": org.id,
            "reason": org.status_reason,
            "delete_after": org.delete_after.isoformat(),
            "requested_by": requested_by,
        }
        events.publish(db, "tenancy.organisation.archived", org.id, payload, actor=requested_by)
        events.publish(db, "tenancy.organisation.deletion_requested", org.id, payload, actor=requested_by)
        # The admins' email is notification's, on the archive carrying delete_after (tenancy.organisation.deletion_scheduled).
        db.commit()
    return org


def restore_organisation(db: Session, organisation_id: str, *, actor: str) -> Organisation:
    """Undo a deletion request before the purge runs: the previous status comes back, the clock stops."""
    org = get_organisation(db, organisation_id)
    if org.delete_after is None:
        raise TenancyError("no deletion is pending for this organisation", 409)
    with platform_scope():
        org.status = org.status_before_deletion or "active"
        org.status_reason = "restored"
        org.delete_after = org.deletion_requested_by = org.deletion_requested_at = org.status_before_deletion = None
        events.publish(
            db,
            "tenancy.organisation.restored",
            org.id,
            {"organisation_id": org.id, "status": org.status, "restored_by": actor},
            actor=actor,
        )
        if org.status == "active":
            events.publish(db, "tenancy.organisation.activated", org.id, {"organisation_id": org.id})
        db.commit()
    return org


def purge_organisation(db: Session, organisation_id: str, *, actor: str, force: bool = False) -> dict:
    """Delete every row of the organisation in every table that carries organisation_id, then the organisation
    itself. Only after delete_after has passed, or with force. Irreversible; the outbox keeps one platform-level
    event recording what was removed (counts, no personal data)."""
    org = get_organisation(db, organisation_id)
    if org.delete_after is None:
        raise TenancyError("deletion has not been requested for this organisation", 409)
    now = clock()
    if not force and now < _aware(org.delete_after):
        raise TenancyError(f"retention runs until {org.delete_after.isoformat()}; pass force to purge now", 409)
    slug = org.slug
    requested_by = org.deletion_requested_by
    requested_at = _aware(org.deletion_requested_at).isoformat() if org.deletion_requested_at else None
    with platform_scope():
        found = tables.organisation_tables(db)
        kept = tables.append_only(db, found)
        try:
            counts = tables.delete_rows(db, [t for t in found if t not in kept], org.id)
            db.execute(tables.organisation_row_table().delete().where(tables.organisation_row_table().c.id == org.id))
        except tables.PurgeBlockedError as e:
            db.rollback()
            raise TenancyError(
                f"purge_blocked: foreign keys block deleting rows from {', '.join(e.tables)}", 409
            ) from e
        except SQLAlchemyError as e:
            db.rollback()
            raise TenancyError(
                "purge_blocked: the database refused the delete (" + type(e).__name__ + "); nothing was deleted", 409
            ) from e
        except Exception:
            db.rollback()
            raise
        db.expunge(org)
        result = {
            "organisation_id": organisation_id,
            "slug": slug,
            "purged_at": now.isoformat(),
            "forced": force,
            "rows_deleted": {name: n for name, n in sorted(counts.items()) if n},
            # Append-only tables (no DELETE for the API's role) keep their rows; their module erases on the event
            "kept": sorted(t.name for t in kept),
        }
        # The tenant no longer exists, so this one record is the platform's, not the organisation's.
        events.publish(
            db,
            "tenancy.organisation.purged",
            None,
            {**result, "purged_by": actor, "requested_by": requested_by, "requested_at": requested_at},
            actor=actor,
        )
        db.commit()
    return result
