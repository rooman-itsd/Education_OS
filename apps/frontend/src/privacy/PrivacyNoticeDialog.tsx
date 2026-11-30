import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import { Button } from "@eos/ui-kit";
import { ApiError } from "../api/client";
import { acknowledgeNotice, PRIVACY_NOTICE_URL, type NoticeStatus } from "./api";

export interface PrivacyNoticeDialogProps {
  /** The version in force, from GET /identity/me/notice; the one acknowledged. */
  version: string;
  organisation?: string;
  onAccepted: (status: NoticeStatus) => void;
  /** Leave without accepting: the dialog comes back at the next sign-in. */
  onSignOut?: () => void;
}

/**
 * Shown at sign-in until the user acknowledges the Privacy Notice in force (DPDP gap D16). It closes only by
 * accepting: no close button, Escape and the backdrop do nothing, and Tab stays inside it. Signing out is the
 * other way out, and the dialog comes back next time.
 */
export function PrivacyNoticeDialog({ version, organisation, onAccepted, onSignOut }: PrivacyNoticeDialogProps) {
  const uid = useId();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const dialog = useRef<HTMLDivElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    heading.current?.focus();
  }, []);

  const keys = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      return;
    }
    if (e.key !== "Tab" || !dialog.current) return;
    const items = Array.from(dialog.current.querySelectorAll<HTMLElement>("button:not([disabled]), [href]"));
    const first = items[0];
    const last = items[items.length - 1];
    if (!first || !last) return;
    if (e.shiftKey && (document.activeElement === first || document.activeElement === heading.current)) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && document.activeElement === last) {
      e.preventDefault();
      first.focus();
    }
  };

  const accept = async () => {
    setBusy(true);
    setError(null);
    try {
      onAccepted(await acknowledgeNotice(version));
    } catch (err) {
      const code = err instanceof ApiError ? (err.body as { code?: string } | undefined)?.code : undefined;
      setError(
        code === "notice_version_changed"
          ? "The Privacy Notice has just changed. Reload the page to read the new version."
          : "Your acknowledgement could not be saved. Check your connection and try again.",
      );
      setBusy(false);
    }
  };

  return (
    <div className="eos-dialog-backdrop" style={{ alignItems: "center", padding: 16 }}>
      <div
        ref={dialog}
        className="eos-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby={`${uid}-title`}
        aria-describedby={`${uid}-text`}
        onKeyDown={keys}
      >
        <div style={{ display: "grid", gap: 12, padding: "20px 20px 16px" }}>
          <h2 ref={heading} tabIndex={-1} id={`${uid}-title`} className="eos-panel__title" style={{ outline: "none" }}>
            Privacy Notice
          </h2>
          <p id={`${uid}-text`} style={{ margin: 0, color: "var(--eos-text-2)", fontSize: "var(--eos-text-base)" }}>
            {organisation ? `${organisation} uses` : "Your institution uses"} Education OS to keep your records. Before you
            continue, read the Privacy Notice: what personal data is processed and why, how long it is kept, and your rights
            to see, correct or erase it, to withdraw consent, to nominate someone, and to complain. You can make any of these
            requests later under Your profile, Your data.
          </p>
          <p style={{ margin: 0, fontSize: "var(--eos-text-base)" }}>
            <a href={PRIVACY_NOTICE_URL} target="_blank" rel="noopener noreferrer">
              Read the Privacy Notice
            </a>{" "}
            <span style={{ color: "var(--eos-text-3)" }}>(version {version}, opens in a new tab)</span>
          </p>
          {error && (
            <p className="eos-form-error" role="alert" style={{ margin: 0 }}>
              {error}
            </p>
          )}
        </div>
        <div className="eos-dialog__foot" style={{ gap: 8, justifyContent: "flex-end", padding: "12px 16px" }}>
          {onSignOut && (
            <Button variant="ghost" onClick={onSignOut} disabled={busy}>
              Sign out
            </Button>
          )}
          <Button variant="primary" onClick={() => void accept()} disabled={busy}>
            {busy ? "Saving…" : "I have read the Privacy Notice"}
          </Button>
        </div>
      </div>
    </div>
  );
}
