import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { TERMS_HREF, TermsBanner } from "../../src/admin/components/layout/TermsBanner";
import type { Session } from "../../src/auth/session";

const ORG = { id: "o1", name: "Riverside Sports College", slug: "riverside", academy_type: "sports-college", status: "active" };

function session({ current = false, permissions = ["tenancy:organisation:read", "tenancy:organisation:manage"], impersonated = false } = {}): Session {
  return {
    me: {
      id: "u1",
      organisation_id: "o1",
      email: "admin@riverside.example.com",
      name: "Asha Admin",
      roles: ["org-admin"],
      is_super_admin: false,
      permissions,
      impersonated_by: impersonated ? "sa-1" : null,
    },
    organisation: { ...ORG, terms_version: "2026-11-20", terms_version_current: "2027-02-01", terms_current: current },
    entitlement: null,
    trialEndsAt: null,
    subscriptionStatus: null,
  };
}

const respond = (status: number, body: unknown) =>
  Promise.resolve({ ok: status < 400, status, statusText: "", json: async () => body } as Response);

function mockAccept(status = 200, body: unknown = { ...ORG, terms_version: "2027-02-01", terms_version_current: "2027-02-01", terms_current: true }) {
  const f = vi.fn((_url: string, _init?: RequestInit) => respond(status, body));
  vi.stubGlobal("fetch", f);
  return f;
}

const banner = () => screen.queryByRole("region", { name: "Terms of Service update" });

beforeEach(() => localStorage.setItem("eos.token", "org-admin-token"));
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  localStorage.clear();
});

describe("TermsBanner", () => {
  it("shows nothing while the organisation's accepted version is current, or with no organisation", () => {
    render(<TermsBanner session={session({ current: true })} />);
    expect(banner()).toBeNull();
    cleanup();
    render(<TermsBanner session={{ ...session(), organisation: null }} />);
    expect(banner()).toBeNull();
    cleanup();
    render(<TermsBanner session={null} />);
    expect(banner()).toBeNull();
  });

  it("asks the administrator to read the new version, with a link to the public terms page", () => {
    render(<TermsBanner session={session()} />);
    expect(banner()).toBeTruthy();
    expect(screen.getByText(/have changed \(version 2027-02-01\)/)).toBeTruthy();
    const link = screen.getByRole("link", { name: "Read the Terms of Service" }) as HTMLAnchorElement;
    expect(link.getAttribute("href")).toBe(TERMS_HREF);
    expect(TERMS_HREF).toBe("/#/terms");
    expect(screen.getByRole("button", { name: "Accept" })).toBeTruthy();
  });

  it("Accept posts the version shown to /tenancy/organisation/terms/accept with the session token, then hides", async () => {
    const f = mockAccept();
    render(<TermsBanner session={session()} />);
    fireEvent.click(screen.getByRole("button", { name: "Accept" }));
    await waitFor(() => expect(banner()).toBeNull());
    expect(f).toHaveBeenCalledTimes(1);
    const [url, init] = f.mock.calls[0]!;
    expect(String(url)).toMatch(/\/tenancy\/organisation\/terms\/accept$/);
    expect(init?.method).toBe("POST");
    expect(JSON.parse(String(init?.body))).toEqual({ terms_version: "2027-02-01" });
    expect((init?.headers as Record<string, string>).Authorization).toBe("Bearer org-admin-token");
  });

  it("keeps the banner and says why when the API refuses", async () => {
    mockAccept(409, { detail: "terms_version_mismatch: the version in force is 2027-03-01, not 2027-02-01; reload the page and read the terms again" });
    render(<TermsBanner session={session()} />);
    fireEvent.click(screen.getByRole("button", { name: "Accept" }));
    expect((await screen.findByRole("alert")).textContent).toMatch(/terms_version_mismatch/);
    expect(banner()).toBeTruthy();
    expect((screen.getByRole("button", { name: "Accept" }) as HTMLButtonElement).disabled).toBe(false);
  });

  it("offers no Accept button to a user without tenancy:organisation:manage or to an impersonation session", () => {
    render(<TermsBanner session={session({ permissions: ["tenancy:organisation:read"] })} />);
    expect(banner()).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Accept" })).toBeNull();
    expect(screen.getByText(/An organisation administrator needs to accept them/)).toBeTruthy();
    cleanup();
    render(<TermsBanner session={session({ impersonated: true })} />);
    expect(screen.queryByRole("button", { name: "Accept" })).toBeNull();
  });
});
