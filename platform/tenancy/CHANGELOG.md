# Changelog — tenancy

All notable changes to this module. Follows Keep a Changelog, semver per module.

## [Unreleased]
- Per-person export (DPDP s.11, gap D8, #148; ADR-0009). `GET /organisation/people/export?person_id=&user_id=`
  (new key `tenancy:person:export`, org-admin) and `GET /admin/organisations/{id}/people/export` (super admin,
  `platform:organisation:export`) return one JSON document about one person, named by the student-information person
  id, the identity user id or both: each module's contribution from the new `eos.person_data` entry point (and its
  `resolve`, which maps a person to the linked account and back), the person's `identity_user` row with secrets
  redacted, and every other organisation table's rows whose subject column (`person_id`, `student_id`, `user_id`,
  `identity_user_id`, `applicant_user_id`, ...) holds one of the ids. A failing contributor is listed in `incomplete`.
  Reads in a session that begins in the organisation's scope (row-level security applies). Event
  `tenancy.person.exported` (ids and counts). Contract 0.7.0 (additive; #757 and #760 take 0.5.0 and 0.6.0).
- Organisation administrators download their own organisation's export (DPDP, gap D12). `GET /organisation/export`
  returns the super admin's export document (same code path and format, `schema_version` 1) for the caller's
  organisation only, taken from the token. New key `tenancy:organisation:export`, granted to `org-admin`. At most
  one per organisation per `TENANCY_SELF_EXPORT_INTERVAL_MINUTES` (default 60), whichever administrator asks;
  more is refused with 429, `{"code": "export_rate_limited", "retry_after": <seconds>}` and `Retry-After`. A
  super admin's export does not count; a failed export does not use the slot. `tenancy.organisation.exported`
  carries the administrator as actor and a new `self_service` flag (false for a super admin's export). Files stay
  document references, as in the super admin's export. Migration `tenancy_0005` adds `last_self_export_at` to
  `tenancy_organisation`. Contract 0.5.0 (additive).
- `active_organisation_ids` is published on the `eos.active_organisations` entry point (the ids of organisations with status `active`), for platform/scheduler's default schedules. Test: `test_organisation_timezone.py`.
- The organisation's IANA time zone (decision D1): migration `tenancy_0004` adds `tenancy_organisation.timezone` (nullable, no default, no row
  changed). `PATCH /organisation` (permission `tenancy:organisation:manage`) sets or clears it with `{"timezone": "Asia/Kolkata"}`; any name
  that is not an IANA zone is a 400, and the contract's `name`, `logo_document_id` and `settings` are refused until they are built. It is
  returned as `Organisation.timezone` and published to other modules on the `eos.organisation_timezone` entry point
  (`eos_core.organisation`), so a module that may not import tenancy, including a handler in the event-bus relay, can read it. Tests:
  `test_organisation_timezone.py`.

- Consent at registration is recorded (DPDP, #148). `POST /register` already refused `accepted_terms: false`; the
  organisation now also keeps which version of the Terms of Service and Privacy Notice was accepted
  (`terms_version`, from `EOS_TERMS_VERSION`, default `2026-11-20`), when (`terms_accepted_at`) and by which user
  (`terms_accepted_by`, the first administrator). The three fields are on the organisation's responses and in its
  export; `tenancy.organisation.registered` carries `terms_version`. Migration `tenancy_0003` adds the columns
  (nullable: organisations registered before stay null). Contract 0.4.0 (additive).
- A new terms version is accepted again (DPDP, gap D17). `GET /organisation` (and `GET /admin/organisations/{id}`)
  now carry `terms_version_current` (the version in force, `EOS_TERMS_VERSION`) and `terms_current` (whether the
  organisation's `terms_version` equals it; false for organisations registered before versions were kept).
  `POST /organisation/terms/accept` (`tenancy:organisation:manage`, so org-admin) records the version, time and
  user, as at registration, and publishes the new event `tenancy.organisation.terms_accepted` with the version it
  replaces. An optional `terms_version` in the body must be the version in force (409 `terms_version_mismatch`),
  accepting the current version again changes nothing, and an impersonation session cannot accept. Sign-in is not
  blocked; the admin console shows a banner. Contract 0.6.0 (additive).
- `POST /register/resend` (public): mails a new verification token to the registering address while the
  organisation is `pending_verification`, and makes earlier unused tokens stop working (#316 follow-up). The
  verification email's token is never stored, so a mail lost to an SMTP failure or a closed tab could not be
  re-sent, and the organisation stayed stuck with its slug taken. Always answers 202 (no enumeration of slugs or
  addresses), at most one mail a minute and five a day per organisation, and never mails any other address.
- The approval no longer also calls the `eos_core.notify` stub: notification already mails the admins on
  `tenancy.organisation.approved`, and the stub only logged a second copy with the recipient's address.
- Status-change events (`tenancy.organisation.activated|suspended|archived` from `PUT /status` and reject)
  carry `previous_status`, so notification can tell a refused registration from a suspension or closure.
  Contract 0.3.0 (additive).
- Purge keeps append-only tables (#317 follow-up). It deleted the organisation's rows from every table with
  `organisation_id`, audit_record included, which the audit trigger refuses once records exist (and the API's role
  no longer holds DELETE on it). Tables the connected role may not DELETE from (PostgreSQL grants) are now left
  alone and listed under `kept` in the response and in `tenancy.organisation.purged`; their module erases on that
  event (audit tombstones the organisation's payloads). Nothing changes where every table is deletable.
- Super Admin dashboard widgets (#346): `tenancy.approval-queue` (registrations awaiting approval and package
  changes, oldest first), `tenancy.organisations-by-status` (a count per status) and `tenancy.recent-registrations`
  (the five newest), all on `platform:organisations:read` from `GET /admin/organisations`. Frontend only; no
  contract change.
- The registration verification mail goes through `platform/notification` (template
  `tenancy.organisation.verify`) instead of the `eos_core.notify` stub (#316). It is recorded in the
  registration's transaction and sent only after that commits, so a failed registration sends nothing. If
  notification refuses it (503 when no mail transport is configured), the registration is refused with the same
  status and nothing is kept. A delivery failure after the commit does not fail the request.
- `organisation_name(db, organisation_id)`, published on the `eos.organisation_directory` entry point, so a
  platform service that may not import tenancy can render an organisation's display name (#316).
  platform/notification needs it for every organisation-facing template. An entry point rather than a hook
  wired by `apps/backend`, because the event-bus relay and the scheduler run as their own processes and never
  execute the API's lifespan.
- Organisation export and deletion with retention (contract 0.2.0, DPDP): `GET /admin/organisations/{id}/export`
  downloads one JSON document with the organisation record and, for every table that carries `organisation_id`
  (found by reflection, so modules need no code) its rows, plus document references; `DELETE
  /admin/organisations/{id}` archives the organisation and sets `delete_after` (`EOS_ORGANISATION_RETENTION_DAYS`,
  default 30; an active organisation with paid invoices needs `confirm_slug`); `POST .../restore` cancels;
  `POST .../purge` deletes every row after retention (or with `force`). Keys `platform:organisation:export` and
  `platform:organisation:delete` for super-admin; events `tenancy.organisation.exported`, `.deletion_requested`,
  `.restored`, `.purged`. Migration `tenancy_0002` adds `delete_after`, `deletion_requested_by`,
  `deletion_requested_at`, `status_before_deletion` to `tenancy_organisation`.
- TODO: schedule the purge once platform/scheduler (#357) is in; until then the super admin runs `POST .../purge`
  after `delete_after`.
- Purge: a foreign-key block is a 409 `purge_blocked` naming the table (was a 500); the `purged` event carries
  `requested_by` and `requested_at`; export also redacts columns ending in `_token`, `_hash`, `_secret`.
- Module scaffolded.
