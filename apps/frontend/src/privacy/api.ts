/**
 * The Privacy Notice acknowledgement and data requests of platform/identity (DPDP gap D16, #148):
 * `GET /identity/me/notice`, `POST /identity/me/notice/acknowledge`, `GET`/`POST /identity/me/data-requests`.
 */
import { api } from "../api/client";

/** Where the public site serves the Privacy Notice (modules/student-lifecycle/web-portal-cms, `#/privacy`). */
export const PRIVACY_NOTICE_URL = "/#/privacy";

export interface NoticeStatus {
  /** The version in force; null when the API has none configured. */
  version: string | null;
  acknowledged: boolean;
  acknowledged_at: string | null;
}

export type DataRequestType = "withdraw_consent" | "nominate" | "access" | "correction" | "erasure" | "other";

export interface DataRequest {
  id: string;
  type: DataRequestType;
  details: string;
  status: "open" | "closed";
  created_at: string;
  closed_at: string | null;
  resolution_note: string | null;
}

/** What each request asks for, in the order the form offers them. */
export const DATA_REQUEST_TYPES: { id: DataRequestType; label: string; hint: string }[] = [
  { id: "access", label: "See the personal data held about me", hint: "A summary of your data, how it is used and who it was shared with." },
  { id: "correction", label: "Correct or update my data", hint: "Say what is wrong and what it should be." },
  { id: "withdraw_consent", label: "Withdraw my consent", hint: "Say which use of your data you no longer agree to." },
  { id: "nominate", label: "Nominate someone", hint: "Who may exercise your rights if you cannot: their name and how to reach them." },
  { id: "erasure", label: "Erase my data", hint: "Data the organisation must keep by law is kept; it tells you what and why." },
  { id: "other", label: "Something else", hint: "Any other question or complaint about your personal data." },
];

export const dataRequestLabel = (type: DataRequestType) => DATA_REQUEST_TYPES.find((t) => t.id === type)?.label ?? type;

/**
 * The notice status, or null when there is nothing to ask: any refusal or failure, including 404 while the API
 * has no such route yet (identity before D16), and a version of null. Never blocks the shell.
 */
export async function loadNotice(): Promise<NoticeStatus | null> {
  try {
    const status = await api<NoticeStatus>("/identity/me/notice");
    return status && typeof status.version === "string" && status.version ? status : null;
  } catch {
    return null;
  }
}

export function acknowledgeNotice(version: string): Promise<NoticeStatus> {
  return api<NoticeStatus>("/identity/me/notice/acknowledge", { method: "POST", json: { version } });
}

export function fileDataRequest(type: DataRequestType, details: string): Promise<DataRequest> {
  return api<DataRequest>("/identity/me/data-requests", { method: "POST", json: { type, details } });
}

export function ownDataRequests(): Promise<DataRequest[]> {
  return api<DataRequest[]>("/identity/me/data-requests");
}
