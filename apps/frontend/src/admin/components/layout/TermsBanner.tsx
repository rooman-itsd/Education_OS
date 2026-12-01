import React, { useState } from 'react';
import { api } from '../../../api/client';
import type { Organisation, Session } from '../../../auth/session';
import { actionFailure } from '../../lib/adminErrors';

/** Where the public site shows the Terms of Service (modules/student-lifecycle/web-portal-cms, `#/terms`). */
export const TERMS_HREF = '/#/terms';

/** Who may accept on the organisation's behalf: tenancy's POST /organisation/terms/accept needs
 *  tenancy:organisation:manage and refuses an impersonation session. */
export const canAcceptTerms = (session: Session) =>
  session.me.permissions.includes('tenancy:organisation:manage') && !session.me.impersonated_by;

/**
 * Asks an organisation administrator to accept a new Terms of Service / Privacy Notice version (DPDP, gap D17).
 * Shown while GET /tenancy/organisation says `terms_current: false`; nothing is blocked meanwhile. Accept records
 * the version in force, the time and the user through POST /tenancy/organisation/terms/accept.
 */
export const TermsBanner: React.FC<{ session: Session | null }> = ({ session }) => {
  const [accepted, setAccepted] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const organisation = session?.organisation;
  if (!session || !organisation || organisation.terms_current !== false || accepted) return null;
  const version = organisation.terms_version_current;
  const allowed = canAcceptTerms(session);

  const accept = async () => {
    setBusy(true);
    setError(null);
    try {
      const updated = await api<Organisation>('/tenancy/organisation/terms/accept', {
        method: 'POST',
        json: version ? { terms_version: version } : {},
      });
      if (updated?.terms_current === false) setError('The terms were not recorded as accepted. Reload the page and try again.');
      else setAccepted(true);
    } catch (e) {
      setError(actionFailure(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section
      aria-label="Terms of Service update"
      className="bg-[#FFFBEB] border-b border-[#FDE68A] text-[#78350F] text-[13px] px-4 sm:px-10 py-2.5 flex flex-col sm:flex-row items-center justify-center gap-2 text-center"
    >
      <p>
        The Terms of Service and Privacy Notice have changed{version ? ` (version ${version})` : ''}.{' '}
        <a href={TERMS_HREF} target="_blank" rel="noopener noreferrer" className="underline underline-offset-2 font-semibold">
          Read the Terms of Service
        </a>
        {allowed ? ` and accept them on behalf of ${organisation.name}.` : '. An organisation administrator needs to accept them.'}
      </p>
      {allowed && (
        <button
          type="button"
          onClick={() => void accept()}
          disabled={busy}
          className="shrink-0 rounded-md bg-[#B45309] text-white font-semibold px-3 py-1 hover:bg-[#92400E] disabled:opacity-60"
        >
          {busy ? 'Accepting…' : 'Accept'}
        </button>
      )}
      {error && (
        <p role="alert" className="text-[#B91C1C] font-medium">
          {error}
        </p>
      )}
    </section>
  );
};
