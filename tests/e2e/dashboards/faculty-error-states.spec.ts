import { expect, test, type Page } from "@playwright/test";
import { ASSIGNMENT, COURSE, seedScheduledClass, seedTeaching } from "./faculty-data";
import { addUser, organisationAdmin, type DashboardUser } from "./organisation";
import { signIn, standardPlan, widget } from "./widgets";

/**
 * The faculty dashboard when a widget's API fails (issue #326): the real app, the real shell and a real faculty member with real
 * teaching data, with one widget's request failed at the network. The failure is injected in the browser (`page.route`) because
 * the real backend does not fail on demand; everything else, including the data a retry then loads, is the real stack's. What is
 * asserted, for each of the five widgets that have data here:
 * - a server error (500) shows the widget's error card with "Try again" and none of its data, the other widgets keep showing
 *   theirs, and pressing "Try again" once the API answers loads the real data and clears the card;
 * - a refusal (403, a role without the permission: the shell lists the widget regardless, apps/frontend/src/App.tsx) shows the
 *   "no access" wording with no "Try again" and none of the data.
 * The backend's own refusals (a student, another faculty member, no token) are asserted in faculty.spec.ts; the widget wordings
 * for each status are unit-tested in each module's frontend tests. A 401 is not injected: the shell may react to it by signing out.
 */

interface Case {
  title: string;
  /** The API path the widget requests (the query string is ignored). */
  path: string;
  /** Text only the loaded widget shows. */
  data: string;
  /** What the widget says when the API refuses the viewer (403). */
  forbidden: string;
}

const NO_ACCESS = "You do not have access to this.";
const CASES: Case[] = [
  { title: "Teaching today", path: "/api/v1/timetable-attendance/me/teaching-schedule", data: `${COURSE.code} ${COURSE.title}`, forbidden: NO_ACCESS },
  { title: "Attendance to mark", path: "/api/v1/timetable-attendance/me/attendance-to-mark", data: `${COURSE.code} ${COURSE.title}`, forbidden: NO_ACCESS },
  { title: "Assignments to grade", path: "/api/v1/lms/me/grading-queue", data: ASSIGNMENT, forbidden: NO_ACCESS },
  { title: "My exam duties", path: "/api/v1/examinations/me/duties", data: "Invigilation", forbidden: NO_ACCESS },
  { title: "Course roster", path: "/api/v1/academic-management/me/offerings", data: `${COURSE.code} · ${COURSE.title}`, forbidden: "Could not load your courses" },
];

let faculty: DashboardUser;

test.describe.configure({ mode: "serial" });

test.beforeAll(async ({ request }) => {
  test.setTimeout(300_000);
  const admin = await organisationAdmin(request, { academyType: "engineering-college" });
  await standardPlan(request, admin.organisation.id);
  faculty = await addUser(request, admin, "faculty");
  const data = await seedTeaching(request, admin, faculty);
  await seedScheduledClass(request, admin, data);
});

/** Answers every request of the widget with `status` until the returned function is called. */
async function fail(page: Page, path: string, status: number) {
  const matches = (url: URL) => url.pathname === path;
  await page.route(matches, (route) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify({ detail: { code: status === 403 ? "forbidden" : "server_error", message: "injected by the test" } }) }));
  return () => page.unroute(matches);
}

for (const c of CASES) {
  test.describe(c.title, () => {
    test("a server error shows the error card and Try again, keeps the other widgets, and Try again loads the real data", async ({ page }) => {
      const restore = await fail(page, c.path, 500);
      await signIn(page, faculty);
      const panel = widget(page, c.title);
      await expect(panel.getByRole("alert")).toBeVisible({ timeout: 30_000 });
      await expect(panel.getByRole("button", { name: "Try again" })).toBeVisible();
      await expect(panel.getByText(c.data)).toHaveCount(0);
      // The widgets that did not fail still show what they hold.
      const other = CASES.find((o) => o.title !== c.title && o.data !== c.data)!;
      await expect(widget(page, other.title).getByText(other.data).first()).toBeVisible({ timeout: 30_000 });
      await restore();
      await panel.getByRole("button", { name: "Try again" }).click();
      await expect(panel.getByText(c.data).first()).toBeVisible({ timeout: 30_000 });
      await expect(panel.getByRole("alert")).toHaveCount(0);
    });

    test("a refusal shows the no-access wording, no Try again, and none of the data", async ({ page }) => {
      await fail(page, c.path, 403);
      await signIn(page, faculty);
      const panel = widget(page, c.title);
      await expect(panel.getByText(c.forbidden, { exact: true })).toBeVisible({ timeout: 30_000 });
      await expect(panel.getByRole("button", { name: "Try again" })).toHaveCount(0);
      await expect(panel.getByText(c.data)).toHaveCount(0);
    });
  });
}
