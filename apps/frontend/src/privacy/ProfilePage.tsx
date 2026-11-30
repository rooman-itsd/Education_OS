import { useCallback, useEffect, useId, useState, type FormEvent } from "react";
import { Badge, Button, EmptyState, ErrorState, PageHero, Panel, PanelBody, PanelHeader, SkeletonLines } from "@eos/ui-kit";
import { ApiError } from "../api/client";
import {
  DATA_REQUEST_TYPES,
  dataRequestLabel,
  fileDataRequest,
  loadNotice,
  ownDataRequests,
  PRIVACY_NOTICE_URL,
  type DataRequest,
  type DataRequestType,
  type NoticeStatus,
} from "./api";

const day = (iso: string | null) =>
  iso ? new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" }) : "";

export interface ProfilePageProps {
  name: string;
  email: string;
  role: string;
  organisation: string;
}

/** Your profile: who you are signed in as, and Your data (the Privacy Notice and requests about your data). */
export function ProfilePage({ name, email, role, organisation }: ProfilePageProps) {
  return (
    <div className="eos-dashboard">
      <PageHero eyebrow={organisation} title="Your profile" subtitle={`${name} · ${role}`} />
      <Panel lift={false}>
        <PanelHeader title="Account" subtitle="Your organisation's administrator keeps these details. Ask them, or file a correction request below." />
        <PanelBody>
          <dl style={{ display: "grid", gridTemplateColumns: "max-content 1fr", gap: "6px 16px", margin: 0 }}>
            <dt>Name</dt>
            <dd style={{ margin: 0 }}>{name}</dd>
            <dt>Email</dt>
            <dd style={{ margin: 0 }}>{email}</dd>
            <dt>Role</dt>
            <dd style={{ margin: 0 }}>{role}</dd>
            <dt>Organisation</dt>
            <dd style={{ margin: 0 }}>{organisation}</dd>
          </dl>
        </PanelBody>
      </Panel>
      <YourData />
    </div>
  );
}

/**
 * Your data (DPDP gap D16): the Privacy Notice you acknowledged, a form to file a request with the organisation
 * (see, correct or erase your data, withdraw consent, nominate someone), and the requests you filed with their status.
 */
export function YourData() {
  const uid = useId();
  const [notice, setNotice] = useState<NoticeStatus | null>(null);
  const [requests, setRequests] = useState<DataRequest[] | null>(null);
  const [loadError, setLoadError] = useState(false);
  const [type, setType] = useState<DataRequestType>("access");
  const [details, setDetails] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [filed, setFiled] = useState<DataRequest | null>(null);

  const load = useCallback(async () => {
    setLoadError(false);
    setNotice(await loadNotice());
    try {
      setRequests(await ownDataRequests());
    } catch {
      setLoadError(true);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const chosen = DATA_REQUEST_TYPES.find((t) => t.id === type);
  const needsDetails = type === "nominate";

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (needsDetails && !details.trim()) {
      setError("Say who you nominate and how to reach them.");
      return;
    }
    setBusy(true);
    setError(null);
    setFiled(null);
    try {
      const req = await fileDataRequest(type, details.trim());
      setFiled(req);
      setDetails("");
      setRequests((r) => [req, ...(r ?? [])]);
    } catch (err) {
      setError(err instanceof ApiError && err.status === 404 ? "Requests cannot be filed here yet. Contact your institution's Grievance Officer." : "Your request could not be filed. Try again.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Panel lift={false} aria-labelledby={`${uid}-title`}>
      <PanelHeader id={`${uid}-title`} title="Your data" subtitle="Your rights over the personal data your organisation keeps in Education OS." />
      <PanelBody>
        <div style={{ display: "grid", gap: 16 }}>
          <p style={{ margin: 0 }}>
            <a href={PRIVACY_NOTICE_URL} target="_blank" rel="noopener noreferrer">
              Privacy Notice
            </a>
            {notice?.acknowledged ? ` · version ${notice.version}, read on ${day(notice.acknowledged_at)}` : notice?.version ? ` · version ${notice.version}` : null}
          </p>

          <form onSubmit={(e) => void submit(e)} style={{ display: "grid", gap: 12 }} aria-labelledby={`${uid}-form`}>
            <h3 id={`${uid}-form`} className="eos-panel__title" style={{ fontSize: "var(--eos-text-md)" }}>
              Make a request
            </h3>
            <label className="eos-field">
              What do you want to do?
              <select className="eos-select" value={type} onChange={(e) => setType(e.target.value as DataRequestType)}>
                {DATA_REQUEST_TYPES.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.label}
                  </option>
                ))}
              </select>
              {chosen && <span className="eos-field__hint">{chosen.hint}</span>}
            </label>
            <label className="eos-field">
              Details {needsDetails ? <span className="eos-field__hint">(required)</span> : <span className="eos-field__hint">(optional)</span>}
              <textarea className="eos-input" style={{ height: "auto", padding: "8px 12px" }} rows={4} maxLength={2000} value={details} onChange={(e) => setDetails(e.target.value)} />
            </label>
            {error && (
              <p className="eos-form-error" role="alert">
                {error}
              </p>
            )}
            {filed && (
              <p role="status" style={{ margin: 0 }}>
                Request filed. Your organisation's Grievance Officer will answer it; its status is below.
              </p>
            )}
            <div>
              <Button variant="primary" type="submit" disabled={busy}>
                {busy ? "Filing…" : "File request"}
              </Button>
            </div>
          </form>

          <div>
            <h3 className="eos-panel__title" style={{ fontSize: "var(--eos-text-md)", marginBottom: 8 }}>
              Your requests
            </h3>
            {loadError ? (
              <ErrorState onRetry={() => void load()}>Your requests could not be loaded.</ErrorState>
            ) : requests === null ? (
              <SkeletonLines lines={2} />
            ) : requests.length === 0 ? (
              <EmptyState title="No requests yet" />
            ) : (
              <ul className="eos-list eos-list--divided">
                {requests.map((r) => (
                  <li key={r.id} style={{ padding: "10px 0", display: "grid", gap: 4 }}>
                    <span style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                      <span className="eos-row__title">{dataRequestLabel(r.type)}</span>
                      <Badge tone={r.status === "open" ? "warning" : "success"}>{r.status === "open" ? "Open" : "Closed"}</Badge>
                    </span>
                    <span className="eos-row__meta">
                      Filed {day(r.created_at)}
                      {r.closed_at ? ` · closed ${day(r.closed_at)}` : ""}
                    </span>
                    {r.resolution_note && <span className="eos-row__meta" style={{ whiteSpace: "normal" }}>{r.resolution_note}</span>}
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      </PanelBody>
    </Panel>
  );
}
