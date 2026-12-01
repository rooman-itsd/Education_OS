# Changelog — identity

All notable changes to this module. Follows Keep a Changelog, semver per module.

## [Unreleased]
- Privacy Notice acknowledgement and data requests (DPDP gap D16 of the November 2026 pass, #148). API 0.3.0,
  additive: `GET /me/notice` and `POST /me/notice/acknowledge` record, per user, the version, time and user of the
  notice in force (idempotent per version; a new version asks again; a stale version is `409
  notice_version_changed`); `POST`/`GET /me/data-requests` file and list one's own requests (withdraw consent,
  nominate, access, correction, erasure, other) with status `open`; `GET /data-requests` and
  `POST /data-requests/{id}/close` let the organisation's admins list and close them with a note (`409
  already_closed`). The version comes from the new `hooks.notice_version`, wired by apps/backend to tenancy's
  `terms_version`. New tables `identity_notice_acknowledgement` and `identity_data_request` (organisation_id, RLS;
  migration `identity_0003`). New keys `identity:self:privacy` (granted to `member`), `identity:data-request:read`
  and `:manage` (`org-admin`); events `identity.notice.acknowledged`, `identity.data_request.submitted` and
  `.closed` (ids only), audited. Erasing a user clears the details of their requests.
- Users can be corrected, disabled, enabled and erased (DPDP s.12 correction and erasure, offboarding; gap D10 of the
  November 2026 DPDP pass, #148). API 0.2.0, additive: `PATCH /users/{user_id}` (name, email, roles, with the role
  rules of `POST /users` and the plan's `users` limit for a learner made staff), `POST /users/{user_id}/disable` and
  `/enable` (the plan limit again on enable), and `DELETE /users/{user_id}`, which anonymises the row into a tombstone
  instead of deleting it, so other modules' ids and the audit trail keep their meaning. New key
  `identity:user:erase`, granted to `org-admin`. The organisation's last active admin can never be disabled, erased
  or lose `org-admin` (`409 last_admin`). New events `identity.user.updated`, `.disabled`, `.enabled` and `.erased`
  (ids and field names only), all audited. `GET /users` leaves erased users out. How long a disabled user's tokens
  stay valid, and what to do in Keycloak, is in the README.
- The Research Lead layout (agriculture-college) also holds `projects-guide`. It lists `projects.to-review`, whose
  request needs `projects:guidance:read`, and `projects-coordinator` alone does not grant it, so the widget answered
  403. Every other layout with that widget already held the role (found by the e2e journey in #537).
- The Coach layout names `training-video-analysis.session-plan` and the Athlete layout
  `training-video-analysis.training-schedule`, in place of the athlete-performance ids that module never built:
  training plans and sessions belong to training-video-analysis (#330).
- Plan user limit. `create_user` refuses the person who would take the organisation past its plan's `users`
  limit with `PlanLimitReachedError`, before anything is written; `POST /users` answers `409` with
  `{"code": "plan_limit_reached", "limit": "users", "allowed", "used"}`. The limit comes through the new
  `hooks.user_limit(db, organisation_id)` (None, the default, is no limit), which apps/backend wires to
  billing's `user_limit`, so identity imports nothing. New `count_staff_users(db, organisation_id)`, the
  figure the limit and billing's usage count. On Postgres the count and the insert run under a
  per-organisation advisory lock (`lock_user_seats`, `pg_advisory_xact_lock`), so two requests at the limit
  minus one cannot both pass (review of PR 363).
- Second review of PR 363: the plan's `users` limit counts staff accounts only. New `is_learner(roles)`: a
  person is a learner when any role is `student` or `applicant`, or extends one through its dashboard layout
  (`eos_core.config.expand_roles`, e.g. `law-student`). Learners are not counted by `count_staff_users`
  (formerly `count_active_users`) and `create_user` never refuses one on the limit, so the 26th student on
  the trial plan (25 users) is admitted. The test file is now `tests/test_identity_plan_limits.py` (billing
  has its own `test_plan_limits.py`).
- The Support Staff, Organisation Admin and Management layouts list the roles of the support modules
  (knowledge-base, incident-management, sla-management, amc-vendor-support) that each module's catalogue names as its
  default for that profile role. Support staff hold `knowledge-base-author` and `amc-vendor-support-coordinator`
  instead of the two read-only roles (they keep every key those held and gain article writing and vendor calls);
  the Organisation Admin layout holds the editor, contract-manager, incident viewer and SLA admin roles; Management
  holds the four viewers. Roles of a module that is not built yet grant nothing, so the lists cost nothing until it
  ships.
- Every dashboard layout lists the module roles its profile role holds in `module_roles` (`projects-member`,
  `portfolio-learner`, `lms-instructor`, `field-training-coordinator`, ...), and the base `student` and `faculty`
  layouts list the roles of lms, library, transport, timetable-attendance and examinations. 221 of 278
  role/widget pairs are now backed (was 85); the 57 left are modules whose catalogue grants no role or no fitting
  role, listed in `apps/backend/tests/test_role_inheritance.py`. The dashboards README documents `module_roles`.
- An academy role now holds the permissions of the role its dashboard layout `extends` (`student` or `faculty`),
  through `eos_core.config.permissions_for`, so `current_principal`, every `require(...)` guard and `/auth/me`
  report them: a research scholar holds `fees-accounts:self:read`, a research supervisor
  `academic-management:roster:read`. Previously every academy role was refused by every module whose catalogue named
  only the common roles. The dashboards README says so, and a layout may not extend a privileged role.
- Sign in through the organisation's Keycloak realm (ADR-0006, #76). `eos_core.security.decode_token` also
  accepts RS256 tokens whose issuer is `<EOS_OIDC_ISSUER_BASE>/realms/<slug>`, verified against the realm's
  cached JWKS with audience `EOS_OIDC_CLIENT_ID`; this service maps them to a user by the new
  `identity_user.oidc_subject` column (migration `identity_0002`, unique per organisation), linking the
  subject on first sight by the token's verified email. New public routes: `GET /auth/oidc/config?slug=`
  (what the sign-in page needs for the PKCE code flow; 404 when the organisation has no realm) and
  `POST /auth/oidc/callback` (redeems the code, verifies the id token and answers like `/auth/login` with
  the platform's own token; 403 `no_account` for a person identity does not know). Password login stays;
  the super admin never uses OIDC. Realm setup for a pilot organisation: README and
  `tools/scripts/keycloak-realm.sh`. Event `identity.user.oidc_linked`.
  Review of #365: a realm must be in `EOS_OIDC_REALMS` before any key fetch (removing a slug stops its
  tokens at once); only access tokens (`typ: Bearer`) are bearer tokens and the callback accepts only an ID
  token (`typ: ID`), `azp` must be our client when present; the JWKS fetch runs outside the cache lock with
  `EOS_OIDC_JWKS_TIMEOUT` (2 s), at most one unknown-`kid` refetch per realm per 60 s, failures remembered
  for 30 s, at most four fetches at once.
- No person may hold the `service` role. `create_user` refuses it before writing anything, so every way a
  role is assigned (`POST /users`, tenancy's registration, the super-admin seed) is covered, and `POST /users`
  answers 403. `current_principal` also drops it from any token, so a row or token that already carries it
  grants nothing. `service` is the catalogue holder of keys meant for no person, such as
  `notification:message:send`.
- Module scaffolded.
