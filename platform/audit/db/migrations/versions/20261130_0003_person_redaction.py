"""Redacting one erased person's audit trail (DPDP s.12(3), gaps D9 and D19; ADR-0009).

The organisation purge already tombstones a purged organisation's trail through audit_redact_organisation()
(audit_0002). This adds the same for one person, with the same mechanism and nothing new for the trigger:

- audit_redact_person(org, person), SECURITY DEFINER (owned by the migrating owner, search_path pinned), executable
  by eos_app. It tombstones (before and after NULL, redacted true; actor, action, entity, summary, context and time
  kept, which is the only change the trigger allows, and only as the owner) every record of the organisation, and every
  platform-level copy about the organisation, whose entity_id is the person's id or whose before or after payload holds
  the id as a value at any depth. The records of the erasure itself (audit person.redacted, identity user.erased,
  student-information person.erased; ids only) are left alone, so the trail still shows that the erasure happened.
- It refuses (insufficient_privilege) unless the id is an erased person of that organisation: an identity_user with
  status 'erased', or a student_information_person with erased_at set. Each table is consulted only if it exists, so
  the function installs and works whichever modules a deployment has. So the application role cannot use it to blank
  the trail of anyone who has not been erased.
- On PostgreSQL row-level security still applies inside the function (FORCE ROW LEVEL SECURITY binds the owner too):
  audit calls it in a session that begins in platform scope, which sees the organisation's records and the
  platform-level copies.

Revision ID: audit_0003
Revises: audit_0002
Create Date: 2026-11-30
"""

from __future__ import annotations

from alembic import op

revision = "audit_0003"
down_revision = "audit_0002"
branch_labels = None
depends_on = None

FUNCTION = """
CREATE OR REPLACE FUNCTION audit_redact_person(org varchar, person varchar) RETURNS integer
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
  erased boolean := false;
  needle jsonb;
  redacted_count integer;
BEGIN
  IF org IS NULL OR org = '' OR person IS NULL OR person = '' THEN
    RAISE EXCEPTION 'an organisation and a person are required' USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF to_regclass('public.identity_user') IS NOT NULL THEN
    EXECUTE 'SELECT EXISTS (SELECT 1 FROM public.identity_user WHERE id = $1 AND organisation_id = $2'
            ' AND status = ''erased'')' INTO erased USING person, org;
  END IF;
  IF NOT erased AND EXISTS (
       SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = 'student_information_person' AND column_name = 'erased_at') THEN
    EXECUTE 'SELECT EXISTS (SELECT 1 FROM public.student_information_person WHERE id = $1 AND organisation_id = $2'
            ' AND erased_at IS NOT NULL)' INTO erased USING person, org;
  END IF;
  IF NOT erased THEN
    RAISE EXCEPTION 'person % is not erased in organisation %: only an erased person''s trail is redacted', person, org
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  needle := jsonb_build_object('p', person);
  UPDATE public.audit_record SET before = NULL, after = NULL, redacted = true
   WHERE redacted = false
     AND NOT (module = 'audit' AND action = 'person.redacted')
     AND NOT (module = 'identity' AND action = 'user.erased')
     AND NOT (module = 'student-information' AND action = 'person.erased')
     AND (organisation_id = org
          OR (organisation_id IS NULL AND context::jsonb ->> 'organisation_id' = org))
     AND (entity_id = person
          OR (before IS NOT NULL AND jsonb_path_exists(before::jsonb, '$.** ? (@ == $p)', needle))
          OR (after IS NOT NULL AND jsonb_path_exists(after::jsonb, '$.** ? (@ == $p)', needle)));
  GET DIAGNOSTICS redacted_count = ROW_COUNT;
  RETURN redacted_count;
END
$$;

REVOKE ALL ON FUNCTION audit_redact_person(varchar, varchar) FROM PUBLIC;
"""

APP_GRANT = """
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'eos_app') THEN
    GRANT EXECUTE ON FUNCTION audit_redact_person(varchar, varchar) TO eos_app;
  END IF;
END
$$;
"""


def _postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    if not _postgres():
        return  # SQLite has no roles or functions; eos_audit.application.service.redact_person does the same there
    op.execute(FUNCTION)
    op.execute(APP_GRANT)


def downgrade() -> None:
    if not _postgres():
        return
    op.execute("DROP FUNCTION IF EXISTS audit_redact_person(varchar, varchar)")
