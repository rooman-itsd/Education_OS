import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { getResultsSummaryReport } from "../src/api/client";
import type { ResultsSummaryReport } from "../src/api/types";
import { widgets } from "../src/widgets";
import { percent, ResultsSummary } from "../src/widgets/ResultsSummary";

const fetchMock = vi.fn();

function respond(status: number, body: unknown) {
  fetchMock.mockResolvedValueOnce(new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }));
}

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
  localStorage.setItem("eos.token", "t0ken");
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  localStorage.clear();
});

const report = (over: Partial<ResultsSummaryReport> = {}): ResultsSummaryReport => ({
  exam_cycle_id: "c1",
  department_id: null,
  items: [
    {
      course_offering_id: "o1",
      course_code: "CS201",
      course_title: "Data Structures",
      candidates: 4,
      passed: 2,
      pass_rate: 50,
      average_percent: 53.5,
      grade_distribution: [
        { grade: "F", count: 2 },
        { grade: "P", count: 2 },
      ],
    },
  ],
  ...over,
});

describe("examinations.results-summary registration", () => {
  it("is a Department Admin panel guarded by report:read-department", () => {
    const w = widgets.find((x) => x.id === "examinations.results-summary");
    expect(w).toMatchObject({
      title: "Results summary",
      permission: "examinations:report:read-department",
      kind: "panel",
      component: ResultsSummary,
    });
  });
});

describe("getResultsSummaryReport (GET /reports/results-summary)", () => {
  it("calls the endpoint with the session token and returns the body", async () => {
    const body = report();
    respond(200, body);
    await expect(getResultsSummaryReport()).resolves.toEqual(body);
    const url = new URL(fetchMock.mock.calls[0]![0] as string, "http://localhost");
    expect(url.pathname).toBe("/api/v1/examinations/reports/results-summary");
    expect((fetchMock.mock.calls[0]![1] as RequestInit).headers).toEqual({ Authorization: "Bearer t0ken" });
  });
});

describe("percent", () => {
  it("drops a trailing .0 and keeps one decimal", () => {
    expect([percent(50), percent(66.67), percent(0), percent(100)]).toEqual(["50%", "66.7%", "0%", "100%"]);
  });
});

describe("examinations.results-summary", () => {
  it("shows loading, then each course with its candidates, pass rate and grades", async () => {
    respond(200, report());
    render(<ResultsSummary role="department-admin" />);
    expect(screen.getByLabelText("Loading").getAttribute("aria-busy")).toBe("true");
    const row = (await screen.findByText("CS201 · Data Structures")).closest("li")!;
    expect(within(row).getByText("4 candidates · 50% passed")).toBeTruthy();
    expect(within(row).getByText("F 2 · P 2")).toBeTruthy();
  });

  it("says one candidate in the singular and a course the offering model does not know as Course", async () => {
    respond(200, report({ items: [{ course_offering_id: "o2", candidates: 1, passed: 1, pass_rate: 100, grade_distribution: [] }] }));
    render(<ResultsSummary role="department-admin" />);
    const row = (await screen.findByText("Course")).closest("li")!;
    expect(within(row).getByText("1 candidate · 100% passed")).toBeTruthy();
    expect(within(row).getByText("No grades")).toBeTruthy();
  });

  it("says nothing is published yet when there are no results", async () => {
    respond(200, { exam_cycle_id: null, items: [] });
    render(<ResultsSummary role="department-admin" />);
    expect(await screen.findByText("No published results yet.")).toBeTruthy();
    expect(screen.queryByRole("list")).toBeNull();
  });

  it("says the caller has no access on a 403, with no retry", async () => {
    respond(403, { detail: { code: "forbidden", message: "no" } });
    render(<ResultsSummary role="department-admin" />);
    expect(await screen.findByText("You do not have access to this.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /try again|retry/i })).toBeNull();
  });

  it("says the data is not available yet on a 404 or a network failure, and retries", async () => {
    respond(404, { detail: { code: "x", message: "x" } });
    render(<ResultsSummary role="department-admin" />);
    expect(await screen.findByText("Examinations data is not available yet.")).toBeTruthy();
    respond(200, report());
    fireEvent.click(screen.getByRole("button", { name: /try again|retry/i }));
    await waitFor(() => expect(screen.getByText("CS201 · Data Structures")).toBeTruthy());
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });
});
