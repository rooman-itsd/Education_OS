# Changelog — fees-accounts

All notable changes to this module. Follows Keep a Changelog, semver per module.

## [Unreleased]

## [0.2.0] - 2026-11-30
- Person erasure (DPDP s.12(3), gap D9; ADR-0009): consumes `identity.user.erased` and
  `student-information.person.erased` (`CONSUMERS`, registered on `eos.event_consumers`). In the event's organisation
  only, the person's invoices get "Erased person" as the name; cancel reasons, payment notes and void reasons, refund
  and concession reasons, concession documents and decision notes, cheque or DD numbers and bank names, and the typed
  descriptions of ad hoc invoices go. Numbers, amounts, dates, status, fee heads, `person_id` and the gateway
  references stay (GST and accounting records; reconciliation). Nothing is deleted; replaying changes nothing more.
- Per-person export (gap D8): `personal_data.PERSON_DATA` on the new `eos.person_data` entry point; every table is a
  key, with only the person's rows.
- Tests: 7 new (`test_person_erasure.py`).

## [0.1.0]
- Module scaffolded.
- Contracts: fee heads, fee structures with instalments and late fees, invoices (single and bulk), online
  payment through payment-sbiepay, offline payments, refunds, voids, receipts, concessions, ledger statement,
  self-service dues, collection targets and the reports behind the Finance Staff, Applicant, Student and
  Management widgets; events; permissions and roles.
- PRD (`docs/prd.md`).
- Contract 0.2.0 (agreed on #175 and #183):
  - `GET /dues` for other modules, with the new permission `fees-accounts:dues:read` (examination-staff, finance-staff);
  - `GET/PUT /settings` (`invoice_library_fines`, `invoice_staff_transport`);
  - fee structures gain `room_type` and `route_id`;
  - fee heads, structures, invoices, payments, receipts and concessions carry `organisation_id`;
  - module.yaml consumes the hostel, transport and library events.
- `docs/user-stories.md`.
- Backend (#107):
  - domain rules;
  - fee heads and structures;
  - invoices: single, bulk, and raised from hostel, transport, library and admissions events;
  - counter and online payments through payment-sbiepay, with receipts, voids and refunds;
  - concessions with a second approver;
  - statements, `/me/*` and `/dues`;
  - settings and collection targets;
  - the collections, outstanding and collection-vs-target reports;
  - the daily late-fee and overdue job.
- Alembic chain `fees_accounts_0001`: 12 tables, each with `organisation_id` and the `tenant_isolation` policy on Postgres.
- Tests: 72, including the cross-tenant leak test, the migration test, contract drift checks and regression tests from review.
- `config/env.example` lists every key with its default; `module.yaml` status is `in-progress`.
- Contract 0.2.1 (additive): `Invoice.credit`, what was paid above the amount due and should be refunded.
- Fixes from the review of #244:
  - refunds started at the payment adapter (`payment-sbiepay.payment.refunded` without a refund of ours) are recorded
    against the payment and completed, so the ledger follows the money;
  - a concession request above the invoice total is refused (`exceeds_total`), and an approved concession is capped at
    what is invoiced less earlier concessions;
  - `payment-sbiepay.payment.succeeded` in a currency other than INR is ignored; an overpayment shows as `credit`;
  - proportional allocation uses largest remainder, so no fee head share is ever negative;
  - malformed event payloads are ignored with the reason instead of raising out of `consumers.handle`;
  - the collections and collection-vs-target reports are net of refunds completed in the period;
  - ad hoc invoices refuse inactive fee heads.
- Widgets (#246): `fee-due`, `fee-dues`, `collections-today`, `outstanding-dues` and `collection-vs-target`, with loading,
  empty and error-with-retry states; 28 tests. Frontend test dependencies came in #245. The module is enabled on the
  dashboard in `apps/frontend/config/modules.enabled.yaml`.
- Audit trail (definition of done): `fees_accounts_audit_entry` (migration `fees_accounts_0002`) records every state change
  in the same transaction, for the API, consumed events and the daily job, until the audit SDK exists, as in hostel
  and helpdesk. Amounts larger than `Numeric(12, 2)` holds are refused with 422 instead of failing in the database.
