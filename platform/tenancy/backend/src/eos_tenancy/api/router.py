from __future__ import annotations

import json

from eos_core.db import get_db
from eos_core.settings import settings
from eos_identity.api.deps import Principal, require
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.orm import Session

from ..application import people, service
from ..application.service import ExportRateLimitedError, TenancyError

router = APIRouter(tags=["tenancy"])


def _err(e: TenancyError):
    return HTTPException(e.status, str(e))


class AdminUser(BaseModel):
    name: str
    email: EmailStr
    password: str = Field(min_length=8)


class RegistrationRequest(BaseModel):
    organisation_name: str = Field(min_length=2, max_length=200)
    slug: str
    academy_type: str
    country: str | None = None
    admin: AdminUser
    accepted_terms: bool = False


class Verify(BaseModel):
    token: str


class ResendVerification(BaseModel):
    slug: str = Field(min_length=1, max_length=40)
    email: str = Field(min_length=3, max_length=254)


class Toggle(BaseModel):
    enabled: bool


class StatusChange(BaseModel):
    status: str
    reason: str


class Overrides(BaseModel):
    grant_modules: list[str] = []
    revoke_modules: list[str] = []
    reason: str = ""


class PackageRequest(BaseModel):
    academy_type: str


class Approve(BaseModel):
    reason: str = ""


class Reject(BaseModel):
    reason: str = ""


class TermsAcceptance(BaseModel):
    terms_version: str | None = Field(default=None, max_length=40)


class Impersonate(BaseModel):
    user_id: str
    reason: str


class DeletionRequest(BaseModel):
    reason: str = ""
    confirm_slug: str | None = None


class PurgeRequest(BaseModel):
    force: bool = False


@router.get("/academy-types")
def academy_types():
    return service.academy_types()


@router.post("/register", status_code=201)
def register(body: RegistrationRequest, db: Session = Depends(get_db)):
    try:
        org, token = service.register(
            db,
            organisation_name=body.organisation_name,
            slug=body.slug,
            academy_type=body.academy_type,
            admin=body.admin.model_dump(),
            country=body.country,
            accepted_terms=body.accepted_terms,
        )
    except TenancyError as e:
        raise _err(e) from e
    out = org.to_dict(plan="trial")
    if settings.dev_mode:
        out["verification_token"] = token  # never in production; EOS_DEV_MODE=false removes it
    return out


@router.post("/register/resend", status_code=202)
def resend_verification(body: ResendVerification, db: Session = Depends(get_db)):
    """Mail a new verification token to the address that registered `slug`, if it is still awaiting
    verification. 202 whether or not anything was sent, so this reveals nothing about which registrations exist;
    rate-limited per organisation (see service.resend_verification)."""
    try:
        service.resend_verification(db, slug=body.slug, email=body.email)
    except TenancyError as e:
        raise _err(e) from e
    return {"status": "accepted"}


@router.post("/register/verify")
def verify(body: Verify, db: Session = Depends(get_db)):
    """Returns the organisation; status is pending_approval until a super admin approves the package."""
    try:
        return service.verify(db, body.token).to_dict()
    except TenancyError as e:
        raise _err(e) from e


@router.get("/organisation")
def organisation(
    p: Principal = Depends(require("tenancy:organisation:read", organisation=True)), db: Session = Depends(get_db)
):
    try:
        return service.organisation_view(service.get_organisation(db, p.organisation_id))
    except TenancyError as e:
        raise _err(e) from e


@router.post("/organisation/terms/accept")
def accept_terms(
    body: TermsAcceptance | None = None,
    p: Principal = Depends(require("tenancy:organisation:manage", organisation=True)),
    db: Session = Depends(get_db),
):
    """An organisation administrator accepts the Terms of Service / Privacy Notice version in force now, on the
    organisation's behalf. Not during impersonation: a super admin cannot consent for an organisation."""
    if p.impersonated_by:
        raise HTTPException(403, "the terms cannot be accepted during an impersonation session")
    try:
        org = service.accept_terms(
            db, p.organisation_id, user_id=p.user_id, version=body.terms_version if body else None
        )
    except TenancyError as e:
        raise _err(e) from e
    return service.organisation_view(org)


class OrganisationPatch(BaseModel):
    """PATCH /organisation. Only `timezone` is implemented: the contract's `name`, `logo_document_id` and `settings` are
    refused (400) until they are built, rather than accepted and ignored."""

    model_config = {"extra": "forbid"}
    timezone: str | None = None


@router.patch("/organisation")
def update_organisation(
    body: OrganisationPatch,
    p: Principal = Depends(require("tenancy:organisation:manage", organisation=True)),
    db: Session = Depends(get_db),
):
    """Set or clear the organisation's IANA time zone (`{"timezone": "Asia/Kolkata"}`, or null to clear it)."""
    if "timezone" not in body.model_fields_set:
        raise HTTPException(400, "nothing to update: send timezone")
    try:
        return service.set_timezone(db, p.organisation_id, body.timezone).to_dict()
    except TenancyError as e:
        raise _err(e) from e


@router.get("/organisation/entitlement")
def entitlement(
    p: Principal = Depends(require("tenancy:organisation:read", organisation=True)), db: Session = Depends(get_db)
):
    return service.entitlement(db, p.organisation_id)


def _export_download(doc: dict) -> Response:
    filename = f"{doc['organisation']['slug']}-export-{doc['exported_at'][:10]}.json"
    return Response(
        content=json.dumps(doc, ensure_ascii=False),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/organisation/export")
def own_export(
    p: Principal = Depends(require("tenancy:organisation:export", organisation=True)), db: Session = Depends(get_db)
):
    """The caller's own organisation as one JSON document (DPDP data export), as a download: the super admin's
    export, for this organisation only. At most once per TENANCY_SELF_EXPORT_INTERVAL_MINUTES (default 60)."""
    try:
        doc = service.export_own_organisation(db, p.organisation_id, actor=p.user_id)
    except ExportRateLimitedError as e:
        return JSONResponse(
            {"detail": str(e), "code": e.code, "retry_after": e.retry_after},
            status_code=429,
            headers={"Retry-After": str(e.retry_after)},
        )
    except TenancyError as e:
        raise _err(e) from e
    return _export_download(doc)


@router.put("/organisation/modules/{module:path}")
def toggle(
    module: str,
    body: Toggle,
    p: Principal = Depends(require("tenancy:organisation:manage")),
    db: Session = Depends(get_db),
):
    try:
        return service.toggle_module(db, p.organisation_id, module, body.enabled)
    except TenancyError as e:
        raise _err(e) from e


@router.put("/organisation/academy-package")
def request_package(
    body: PackageRequest, p: Principal = Depends(require("tenancy:organisation:manage")), db: Session = Depends(get_db)
):
    try:
        return service.request_package(db, p.organisation_id, body.academy_type).to_dict()
    except TenancyError as e:
        raise _err(e) from e


@router.post("/admin/organisations/{org_id}/approve")
def admin_approve(
    org_id: str,
    body: Approve,
    p: Principal = Depends(require("platform:organisations:manage")),
    db: Session = Depends(get_db),
):
    """Approve the organisation's academic package (registration or a requested change)."""
    try:
        return service.approve(db, org_id, approved_by=p.user_id, reason=body.reason).to_dict()
    except TenancyError as e:
        raise _err(e) from e


@router.post("/admin/organisations/{org_id}/reject")
def admin_reject(
    org_id: str,
    body: Reject,
    p: Principal = Depends(require("platform:organisations:manage")),
    db: Session = Depends(get_db),
):
    """Reject an organisation's registration awaiting approval: it is archived and the admin is emailed the reason."""
    try:
        return service.reject(db, org_id, rejected_by=p.user_id, reason=body.reason).to_dict()
    except TenancyError as e:
        raise _err(e) from e


@router.get("/admin/organisations")
def admin_list(
    status_: str | None = Query(default=None, alias="status"),
    plan: str | None = None,
    academy_type: str | None = None,
    p: Principal = Depends(require("platform:organisations:read")),
    db: Session = Depends(get_db),
):
    return service.list_organisations(db, status=status_, plan=plan, academy_type=academy_type)


@router.get("/admin/organisations/{org_id}")
def admin_get(
    org_id: str, p: Principal = Depends(require("platform:organisations:read")), db: Session = Depends(get_db)
):
    try:
        org = service.get_organisation(db, org_id)
        return service.organisation_view(org, entitlement=service.entitlement(db, org_id))
    except TenancyError as e:
        raise _err(e) from e


@router.put("/admin/organisations/{org_id}/status")
def admin_status(
    org_id: str,
    body: StatusChange,
    p: Principal = Depends(require("platform:organisations:manage")),
    db: Session = Depends(get_db),
):
    try:
        return service.set_status(db, org_id, body.status, body.reason).to_dict()
    except TenancyError as e:
        raise _err(e) from e


@router.put("/admin/organisations/{org_id}/overrides")
def admin_overrides(
    org_id: str,
    body: Overrides,
    p: Principal = Depends(require("platform:entitlements:manage")),
    db: Session = Depends(get_db),
):
    try:
        return service.set_overrides(db, org_id, body.grant_modules, body.revoke_modules, body.reason)
    except TenancyError as e:
        raise _err(e) from e


@router.post("/admin/organisations/{org_id}/impersonate", status_code=201)
def admin_impersonate(
    org_id: str,
    body: Impersonate,
    p: Principal = Depends(require("platform:organisations:impersonate")),
    db: Session = Depends(get_db),
):
    try:
        return service.impersonate(
            db, organisation_id=org_id, user_id=body.user_id, super_admin_id=p.user_id, reason=body.reason
        )
    except TenancyError as e:
        raise _err(e) from e


@router.get("/admin/organisations/{org_id}/export")
def admin_export(
    org_id: str,
    p: Principal = Depends(require("platform:organisation:export")),
    db: Session = Depends(get_db),
):
    """Everything held about the organisation as one JSON document (DPDP data export), as a download."""
    try:
        doc = service.export_organisation(db, org_id, actor=p.user_id)
    except TenancyError as e:
        raise _err(e) from e
    return _export_download(doc)


@router.delete("/admin/organisations/{org_id}")
def admin_delete(
    org_id: str,
    body: DeletionRequest | None = None,
    p: Principal = Depends(require("platform:organisation:delete")),
    db: Session = Depends(get_db),
):
    """Archive the organisation and start the retention period; its rows are purged after delete_after."""
    body = body or DeletionRequest()
    try:
        return service.request_deletion(
            db, org_id, requested_by=p.user_id, reason=body.reason, confirm_slug=body.confirm_slug
        ).to_dict()
    except TenancyError as e:
        raise _err(e) from e


@router.post("/admin/organisations/{org_id}/restore")
def admin_restore(
    org_id: str,
    p: Principal = Depends(require("platform:organisation:delete")),
    db: Session = Depends(get_db),
):
    """Cancel a pending deletion: the organisation gets its previous status back."""
    try:
        return service.restore_organisation(db, org_id, actor=p.user_id).to_dict()
    except TenancyError as e:
        raise _err(e) from e


@router.post("/admin/organisations/{org_id}/purge")
def admin_purge(
    org_id: str,
    body: PurgeRequest | None = None,
    p: Principal = Depends(require("platform:organisation:delete")),
    db: Session = Depends(get_db),
):
    """Delete every row of the organisation for good, once the retention period has passed (or with force)."""
    try:
        return service.purge_organisation(db, org_id, actor=p.user_id, force=bool(body and body.force))
    except TenancyError as e:
        raise _err(e) from e


# ---- per-person export (DPDP s.11, gap D8; ADR-0009) ----


def _person_download(doc: dict) -> Response:
    who = doc["person"]["person_id"] or doc["person"]["user_id"]
    filename = f"person-{who}-export-{doc['exported_at'][:10]}.json"
    return Response(
        content=json.dumps(doc, ensure_ascii=False),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/organisation/people/export")
def person_export(
    person_id: str | None = Query(default=None, max_length=64),
    user_id: str | None = Query(default=None, max_length=64),
    p: Principal = Depends(require("tenancy:person:export", organisation=True)),
    db: Session = Depends(get_db),
):
    """Everything own organisation holds about one person (DPDP s.11), named by person id, user id or both."""
    try:
        doc = people.export_person(db, p.organisation_id, person_id=person_id, user_id=user_id, actor=p.user_id)
    except TenancyError as e:
        raise _err(e) from e
    return _person_download(doc)


@router.get("/admin/organisations/{org_id}/people/export")
def admin_person_export(
    org_id: str,
    person_id: str | None = Query(default=None, max_length=64),
    user_id: str | None = Query(default=None, max_length=64),
    p: Principal = Depends(require("platform:organisation:export")),
    db: Session = Depends(get_db),
):
    """The same document for any organisation, for a super admin answering a request through the operator."""
    try:
        doc = people.export_person(db, org_id, person_id=person_id, user_id=user_id, actor=p.user_id)
    except TenancyError as e:
        raise _err(e) from e
    return _person_download(doc)
