import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setToken } from "../src/api/client";
import { loadNotice } from "../src/privacy/api";
import { PrivacyNoticeDialog } from "../src/privacy/PrivacyNoticeDialog";
import { YourData } from "../src/privacy/ProfilePage";

/** DPDP gap D16: the Privacy Notice at sign-in and the Your data requests, against platform/identity's routes. */

type Handler = (init?: RequestInit) => { status: number; body?: unknown };

function stubApi(routes: Record<string, Handler>) {
  const fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input).replace(/^.*\/api\/v1/, "");
    const key = `${init?.method ?? "GET"} ${url}`;
    const handler = routes[key];
    const { status, body } = handler ? handler(init) : { status: 404, body: { detail: "Not Found" } };
    return new Response(body === undefined ? null : JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetch);
  return fetch;
}

const sent = (fetch: ReturnType<typeof stubApi>, key: string) =>
  fetch.mock.calls.filter(([input, init]) => `${init?.method ?? "GET"} ${String(input).replace(/^.*\/api\/v1/, "")}` === key);

beforeEach(() => setToken("token-of-a-student"));
afterEach(() => {
  cleanup();
  setToken(null);
  vi.unstubAllGlobals();
});

describe("the Privacy Notice dialog", () => {
  it("links the notice and closes only by accepting, which records the version shown", async () => {
    const fetch = stubApi({
      "POST /identity/me/notice/acknowledge": () => ({ status: 200, body: { version: "2026-11-20", acknowledged: true, acknowledged_at: "2026-11-30T10:00:00+00:00" } }),
    });
    const onAccepted = vi.fn();
    render(<PrivacyNoticeDialog version="2026-11-20" organisation="Rooman College" onAccepted={onAccepted} onSignOut={() => {}} />);

    const dialog = screen.getByRole("dialog", { name: "Privacy Notice" });
    expect(dialog.getAttribute("aria-modal")).toBe("true");
    expect(screen.getByText(/Rooman College uses Education OS/)).toBeTruthy();
    const link = screen.getByRole("link", { name: "Read the Privacy Notice" });
    expect(link.getAttribute("href")).toBe("/#/privacy");
    expect(screen.getByText(/version 2026-11-20/)).toBeTruthy();
    // no close button, and Escape leaves it open
    expect(screen.queryByRole("button", { name: /close|cancel|dismiss/i })).toBeNull();
    fireEvent.keyDown(dialog, { key: "Escape" });
    expect(screen.getByRole("dialog")).toBeTruthy();
    expect(onAccepted).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "I have read the Privacy Notice" }));
    await waitFor(() => expect(onAccepted).toHaveBeenCalledWith(expect.objectContaining({ acknowledged: true })));
    const init = sent(fetch, "POST /identity/me/notice/acknowledge")[0]?.[1] as RequestInit;
    expect(JSON.parse(String(init.body))).toEqual({ version: "2026-11-20" });
    expect((init.headers as Record<string, string>).Authorization).toBe("Bearer token-of-a-student");
  });

  it("stays open with a message when the notice changed meanwhile", async () => {
    stubApi({
      "POST /identity/me/notice/acknowledge": () => ({ status: 409, body: { detail: "changed", code: "notice_version_changed" } }),
    });
    const onAccepted = vi.fn();
    render(<PrivacyNoticeDialog version="2026-11-20" onAccepted={onAccepted} />);
    fireEvent.click(screen.getByRole("button", { name: "I have read the Privacy Notice" }));
    expect((await screen.findByRole("alert")).textContent).toMatch(/has just changed/);
    expect(onAccepted).not.toHaveBeenCalled();
    expect(screen.getByRole("dialog")).toBeTruthy();
  });

  it("offers signing out as the only other way out", () => {
    stubApi({});
    const onSignOut = vi.fn();
    render(<PrivacyNoticeDialog version="2026-11-20" onAccepted={() => {}} onSignOut={onSignOut} />);
    fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
    expect(onSignOut).toHaveBeenCalledTimes(1);
  });
});

describe("whether to show it", () => {
  it("asks when the version in force is not acknowledged", async () => {
    stubApi({ "GET /identity/me/notice": () => ({ status: 200, body: { version: "2026-11-20", acknowledged: false, acknowledged_at: null } }) });
    expect(await loadNotice()).toEqual({ version: "2026-11-20", acknowledged: false, acknowledged_at: null });
  });

  it("shows nothing while the API has no such route (404), on any other failure, or with no version", async () => {
    stubApi({});
    expect(await loadNotice()).toBeNull();
    stubApi({ "GET /identity/me/notice": () => ({ status: 403, body: { detail: "requires identity:self:privacy" } }) });
    expect(await loadNotice()).toBeNull();
    vi.stubGlobal("fetch", vi.fn(async () => Promise.reject(new TypeError("offline"))));
    expect(await loadNotice()).toBeNull();
    stubApi({ "GET /identity/me/notice": () => ({ status: 200, body: { version: null, acknowledged: false, acknowledged_at: null } }) });
    expect(await loadNotice()).toBeNull();
  });
});

describe("Your data", () => {
  it("files a request and lists it as open", async () => {
    const fetch = stubApi({
      "GET /identity/me/notice": () => ({ status: 200, body: { version: "2026-11-20", acknowledged: true, acknowledged_at: "2026-11-30T10:00:00+00:00" } }),
      "GET /identity/me/data-requests": () => ({ status: 200, body: [] }),
      "POST /identity/me/data-requests": (init) => ({
        status: 201,
        body: { id: "r1", ...JSON.parse(String(init?.body)), status: "open", created_at: "2026-11-30T10:05:00+00:00", closed_at: null, resolution_note: null },
      }),
    });
    render(<YourData />);
    expect(await screen.findByText("No requests yet")).toBeTruthy();
    expect(screen.getByText(/version 2026-11-20, read on/)).toBeTruthy();

    fireEvent.change(screen.getByLabelText(/What do you want to do/), { target: { value: "nominate" } });
    fireEvent.click(screen.getByRole("button", { name: "File request" }));
    expect((await screen.findByRole("alert")).textContent).toMatch(/who you nominate/);
    expect(sent(fetch, "POST /identity/me/data-requests")).toHaveLength(0);

    fireEvent.change(screen.getByLabelText(/Details/), { target: { value: "My mother, Asha Rao, 98450 00000" } });
    fireEvent.click(screen.getByRole("button", { name: "File request" }));
    expect(await screen.findByText(/Request filed/)).toBeTruthy();
    const init = sent(fetch, "POST /identity/me/data-requests")[0]?.[1] as RequestInit;
    expect(JSON.parse(String(init.body))).toEqual({ type: "nominate", details: "My mother, Asha Rao, 98450 00000" });
    const list = within(screen.getByRole("list"));
    expect(list.getByText("Nominate someone")).toBeTruthy();
    expect(list.getByText("Open")).toBeTruthy();
  });
});
