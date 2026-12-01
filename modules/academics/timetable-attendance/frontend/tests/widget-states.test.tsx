import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import type { ComponentType } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DEPARTMENT_UNKNOWN, UNAVAILABLE } from "../src/api/client";
import { AttendanceSummaryWidget } from "../src/widgets/AttendanceSummaryWidget";
import { AttendanceToMarkWidget } from "../src/widgets/AttendanceToMarkWidget";
import { DepartmentAttendanceWidget } from "../src/widgets/DepartmentAttendanceWidget";
import { TeachingTodayWidget } from "../src/widgets/TeachingTodayWidget";
import { TodayWidget } from "../src/widgets/TodayWidget";
import { answer, klass, refuse } from "./helpers";

/**
 * The states every timetable-attendance dashboard widget has, asserted the same way for all five (issues #326 and #327):
 * loading, the data, a refusal (403) that shows the "no access" card and none of the data, an expired session (401), a server
 * error that offers a retry which works, and a network failure. The dashboard shell keeps showing a widget whose API refuses
 * the viewer (it is given all permissions, apps/frontend/src/App.tsx) and the widget answers with the card; the API is what
 * refuses, so these tests pin what the viewer sees, and the end-to-end journeys pin that the backend refuses
 * (tests/e2e/dashboards/faculty.spec.ts, student-exams-attendance.spec.ts).
 */

const row = {
  course_offering_id: "o1",
  course_code: "CS101",
  course_title: "Programming",
  classes_held: 3,
  attended: 2,
  excused: 0,
  percentage: 66.67,
  below_threshold: true,
};

interface Case {
  name: string;
  Widget: ComponentType<{ role: string }>;
  role: string;
  /** A 200 body, and text that only appears when the widget shows it. */
  body: unknown;
  shows: string;
  /** What the widget says when it is loading data that failed for the viewer's own reasons. */
  failureTitle: string;
}

const CASES: Case[] = [
  {
    name: "Today's classes (student)",
    Widget: TodayWidget,
    role: "student",
    body: { date: "2026-11-06", items: [klass()] },
    shows: "CS101 Programming",
    failureTitle: "Could not load today's classes",
  },
  {
    name: "My attendance (student)",
    Widget: AttendanceSummaryWidget,
    role: "student",
    body: { student_id: "u", academic_period_id: "p", threshold_percent: 75, overall_percentage: 66.67, items: [row] },
    shows: "Overall 66.7% · minimum 75%",
    failureTitle: "Could not load your attendance",
  },
  {
    name: "Teaching today (faculty)",
    Widget: TeachingTodayWidget,
    role: "faculty",
    body: { date: "2026-11-06", items: [klass()] },
    shows: "Not taken",
    failureTitle: "Could not load your classes",
  },
  {
    name: "Attendance to mark (faculty)",
    Widget: AttendanceToMarkWidget,
    role: "faculty",
    body: { items: [{ scheduled_class: klass(), marking_deadline: "2026-11-07T10:00:00+00:00" }], total: 1 },
    shows: "Not opened",
    failureTitle: "Could not load",
  },
  {
    name: "Department attendance (department admin)",
    Widget: DepartmentAttendanceWidget,
    role: "department-admin",
    body: {
      department_id: "d",
      academic_period_id: "p",
      threshold_percent: 75,
      overall_percentage: 80,
      items: [{ course_offering_id: "o1", course_code: "CS101", section_id: "s1", section_code: "A", classes_held: 4, average_percentage: 83.34, students_below_threshold: 1 }],
    },
    shows: "CS101 · Section A",
    failureTitle: "Could not load",
  },
];

beforeEach(() => localStorage.setItem("eos.token", "test-token"));
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  localStorage.clear();
});

describe.each(CASES)("$name", ({ Widget, role, body, shows, failureTitle }) => {
  it("shows a loading placeholder first, with none of the data, then the data", async () => {
    vi.stubGlobal("fetch", answer(200, body));
    render(<Widget role={role} />);
    expect(screen.getByLabelText("Loading")).toBeTruthy();
    expect(screen.queryByText(shows)).toBeNull();
    expect(await screen.findByText(shows)).toBeTruthy();
    expect(screen.queryByLabelText("Loading")).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("sends the session token and no other credential", async () => {
    const fetchMock = answer(200, body);
    vi.stubGlobal("fetch", fetchMock);
    render(<Widget role={role} />);
    await screen.findByText(shows);
    const headers = (fetchMock.mock.calls[0] as [string, RequestInit])[1].headers as Record<string, string>;
    expect(headers.Authorization).toBe("Bearer test-token");
  });

  it("on a refusal (403) shows the no-access card, no retry, and none of the data the body carried", async () => {
    // A hostile or misconfigured server could send data with a refusal: it must never reach the screen.
    vi.stubGlobal("fetch", answer(403, { detail: { code: "forbidden", message: "forbidden" }, ...(body as object) }));
    render(<Widget role={role} />);
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("You do not have access to this.");
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
    expect(screen.queryByText(shows)).toBeNull();
    expect(screen.queryByRole("list")).toBeNull();
  });

  it("on an expired session (401) asks to sign in again, with no retry and no data", async () => {
    vi.stubGlobal("fetch", refuse(401, "unauthorised"));
    render(<Widget role={role} />);
    expect((await screen.findByRole("alert")).textContent).toContain("Sign in again to see this.");
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
    expect(screen.queryByText(shows)).toBeNull();
  });

  it("on a server error says it could not load, and Try again loads the data", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({ ok: false, status: 500, statusText: "", json: async () => ({}) })
      .mockResolvedValueOnce({ ok: true, status: 200, statusText: "", json: async () => body });
    vi.stubGlobal("fetch", fetchMock);
    render(<Widget role={role} />);
    expect((await screen.findByRole("alert")).textContent).toContain(failureTitle);
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText(shows)).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("on a network failure says the data is not available yet and offers a retry", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    render(<Widget role={role} />);
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain(UNAVAILABLE);
    expect(screen.getByRole("button", { name: "Try again" })).toBeTruthy();
  });
});

describe("the department widget when the caller's department is unknown", () => {
  it("says so on a 403 department_unknown, with no retry and no data", async () => {
    vi.stubGlobal("fetch", refuse(403, "department_unknown"));
    render(<DepartmentAttendanceWidget role="department-admin" />);
    expect((await screen.findByRole("alert")).textContent).toContain(DEPARTMENT_UNKNOWN);
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
  });
});
