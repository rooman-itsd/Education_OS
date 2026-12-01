import { expect, test, type Page } from "@playwright/test";
import { randomUUID } from "node:crypto";
import { readFileSync } from "node:fs";
import { COURSE, STUDENTS, VENUE, get, post, seedTeaching, type TeachingData } from "./faculty-data";
import { addUser, organisationAdmin, organisationWithUser, type DashboardUser, type OrganisationAdmin } from "./organisation";
import { standardPlan } from "./widgets";
import { acknowledgePrivacyNotice } from "./privacy-notice";

/**
 * Examination Staff dashboard (issue #5; layout platform/identity/config/dashboards/examination-staff.yaml).
 *
 * What runs depends on what has shipped; each skip says what it waits for:
 * - always: an examination-staff user signs in and lands on their dashboard;
 * - once examinations is in apps/frontend/config/modules.enabled.yaml (widgets: PR #216): the three
 *   examination widgets render;
 * - while the examinations backend is not mounted: each widget says its data is not available yet;
 * - once the examinations backend exists (Shivani): the data journeys marked fixme below;
 * - once enrolment-registration is enabled: its widget shows candidates registered through its API.
 *
 * Loading states are covered by the module's unit tests, not here. Permission-based hiding is not
 * tested: apps/frontend/src/App.tsx passes permissions="all" to the dashboard for now.
 */

const WIDGETS = [
  { id: "examinations.schedule", title: "Exam schedule" },
  { id: "examinations.hall-tickets-issued", title: "Hall tickets issued" },
  { id: "examinations.results-pending", title: "Results pending" },
] as const;

const enabledModules = readFileSync(new URL("../../../apps/frontend/config/modules.enabled.yaml", import.meta.url), "utf8");
/** Whether the shell registers a module's widgets (a listed, uncommented entry). */
const enabled = (module: string) =>
  enabledModules.split("\n").some((line) => line.replace(/#.*/, "").trim() === `- ${module}`);
const examinationsEnabled = enabled("academics/examinations");

let user: DashboardUser;
let backendLive = false;

test.describe.configure({ mode: "serial" });

test.beforeAll(async ({ request }) => {
  user = await organisationWithUser(request, { academyType: "sports-college", role: "examination-staff" });
  // The examinations API answers once its backend is mounted; until then the route does not exist.
  const probe = await request.get("/api/v1/examinations/sessions?limit=1", {
    headers: { Authorization: `Bearer ${user.token}` },
  });
  backendLive = probe.status() !== 404;
});

async function signIn(page: Page, who: DashboardUser = user) {
  await page.goto("/app"); // the dashboard app lives at /app; / is the public site
  // exact: the organisation field's hint also says "email"
  await page.getByLabel("Email", { exact: true }).fill(who.email);
  await page.getByLabel("Password", { exact: true }).fill(who.password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await acknowledgePrivacyNotice(page);
}

/** The panel a widget renders in, found by its heading. */
const widget = (page: Page, title: string) =>
  page.locator(".eos-widget").filter({ has: page.getByRole("heading", { name: title, exact: true }) });

test("an examination staff member signs in and lands on the Examination Staff dashboard", async ({ page }) => {
  await signIn(page);
  await expect(page.getByRole("region", { name: "Examination Staff dashboard" })).toBeVisible();
  await expect(page.getByText(`${user.organisation.name} · Examination Staff dashboard`)).toBeVisible();
  await expect(page.getByText("Preview mode")).toHaveCount(0);
});

test.describe("examination widgets", () => {
  test.skip(!examinationsEnabled, "examinations is not in apps/frontend/config/modules.enabled.yaml yet (widgets: PR #216)");

  test("the three examination widgets render", async ({ page }) => {
    await signIn(page);
    const dashboard = page.getByRole("region", { name: "Examination Staff dashboard" });
    for (const w of WIDGETS) await expect(dashboard.getByRole("heading", { name: w.title, exact: true })).toBeVisible();
  });

  test("each widget says its data is not available while the examinations backend is missing", async ({ page }) => {
    test.skip(backendLive, "the examinations backend is live; the data journeys below apply instead");
    await signIn(page);
    for (const w of WIDGETS) {
      // The UI kit's ErrorState: the message, and a retry because the service may come back.
      const alert = widget(page, w.title).getByRole("alert");
      await expect(alert).toContainText("Examinations data is not available yet.");
      await expect(alert.getByRole("button", { name: "Try again" })).toBeVisible();
    }
  });
});

// Data journeys: everything is created through the real APIs (seedTeaching: term, course, offering, registered students, an exam
// cycle with one paper and a session; then the steps below), signed in as a real examination-staff user. Nothing is faked.
const EX = "/api/v1/examinations";

test.describe("with examinations data", () => {
  let admin: OrganisationAdmin;
  let staff: DashboardUser;
  let data: TeachingData;
  let cycleId: string;

  test.beforeAll(async ({ request }) => {
    test.setTimeout(240_000);
    admin = await organisationAdmin(request, { academyType: "engineering-college" });
    await standardPlan(request, admin.organisation.id);
    const faculty = await addUser(request, admin, "faculty");
    data = await seedTeaching(request, admin, faculty);
    staff = await addUser(request, admin, "examination-staff", "exam-journey");
    const cycles = await get<{ items: { id: string }[] }>(request, staff, `${EX}/exam-cycles`);
    cycleId = cycles.items[0]!.id;
    // The offering's course code and title reach examinations through an event; wait until the paper carries them.
    await expect
      .poll(async () => (await get<{ course_code?: string }>(request, staff, `${EX}/papers/${data.paper.id}`)).course_code, { timeout: 60_000 })
      .toBe(COURSE.code);
  });

  test("examinations.schedule lists the upcoming session with its paper, venue, candidates and invigilators", async ({ page }) => {
    await signIn(page, staff);
    const panel = widget(page, "Exam schedule");
    await expect(panel.getByText(`${COURSE.code} · ${COURSE.title}`)).toBeVisible();
    await expect(panel.getByText(VENUE)).toBeVisible();
    // the faculty member holds the one invigilation duty the session asks for, so it is not short
    await expect(panel.locator("dt", { hasText: "Invigilators" }).locator("xpath=following-sibling::dd")).toHaveText("1/1");
    await expect(panel.getByText("short")).toHaveCount(0);
    await expect(panel.getByText("No upcoming exam sessions.")).toHaveCount(0);
  });

  test("examinations.hall-tickets-issued shows the counts and the withheld reason for the cycle", async ({ page, request }) => {
    test.setTimeout(180_000);
    await post(request, staff, `${EX}/exam-cycles/${cycleId}/status`, { status: "scheduled" });
    // candidates come from the registrations the enrolment events delivered; the eligibility inputs without a source are
    // a manual review, so the controller sets both eligible (a mandatory reason), as the product does today
    await expect
      .poll(async () => {
        await post(request, staff, `${EX}/exam-cycles/${cycleId}/eligibility-runs`);
        return (await get<{ total: number }>(request, staff, `${EX}/candidates?exam_cycle_id=${cycleId}`)).total;
      }, { timeout: 90_000 })
      .toBe(STUDENTS.length);
    const candidates = await get<{ items: { id: string }[] }>(request, staff, `${EX}/candidates?exam_cycle_id=${cycleId}`);
    for (const c of candidates.items) {
      const r = await request.patch(`${EX}/candidates/${c.id}`, {
        headers: { Authorization: `Bearer ${staff.token}` },
        data: { eligibility_status: "eligible", reason: "attendance verified by the controller" },
      });
      expect(r.status(), await r.text()).toBe(200);
    }
    await post(request, staff, `${EX}/exam-cycles/${cycleId}/hall-tickets`);
    const tickets = await get<{ items: { id: string }[] }>(request, staff, `${EX}/hall-tickets?exam_cycle_id=${cycleId}`);
    expect(tickets.items).toHaveLength(STUDENTS.length);
    await post(request, staff, `${EX}/hall-tickets/${tickets.items[0]!.id}/withhold`, { reason: "Library dues outstanding" });

    await signIn(page, staff);
    const panel = widget(page, "Hall tickets issued");
    const count = (label: string) => panel.locator("dt", { hasText: new RegExp(`^${label}$`) }).locator("xpath=following-sibling::dd");
    await expect(count("Eligible")).toHaveText("2");
    await expect(count("Issued")).toHaveText("1");
    await expect(count("Not issued")).toHaveText("0");
    await expect(count("Withheld")).toHaveText("1");
    await expect(count("Revoked")).toHaveText("0");
    await expect(panel.getByRole("list", { name: "Withheld reasons" })).toContainText("Library dues outstanding");
  });

  test("examinations.results-pending shows the paper in the stage it has reached", async ({ page, request }) => {
    test.setTimeout(180_000);
    await post(request, staff, `${EX}/exam-cycles/${cycleId}/status`, { status: "in_progress" });
    await post(request, staff, `${EX}/exam-cycles/${cycleId}/status`, { status: "evaluation" });
    await post(request, staff, `${EX}/papers/${data.paper.id}/marks-entry`);

    await signIn(page, staff);
    const panel = widget(page, "Results pending");
    const stage = (label: string) => panel.locator("li", { has: page.locator(".eos-exam__stage-label", { hasText: new RegExp(`^${label}$`) }) });
    await expect(stage("Marks entry")).toContainText("1");
    await expect(stage("Marks entry")).toContainText("paper");
    for (const other of ["Moderation", "Awaiting lock", "Awaiting computation", "Awaiting approval", "Awaiting publication"]) {
      await expect(stage(other)).toContainText("none");
    }
  });

  test("another organisation's examination staff see none of it", async ({ page }) => {
    // `user` belongs to a different organisation with no examinations data at all (set up in beforeAll above)
    test.skip(!backendLive, "needs the examinations backend");
    await signIn(page, user);
    await expect(widget(page, "Exam schedule").getByText("No upcoming exam sessions.")).toBeVisible();
    await expect(widget(page, "Hall tickets issued").getByText("No exam cycle is scheduled or in progress.")).toBeVisible();
    await expect(widget(page, "Exam schedule").getByText(COURSE.code)).toHaveCount(0);
  });
});

test.describe("enrolment-registration.registered-candidates", () => {
  test.skip(!enabled("student-lifecycle/enrolment-registration"), "enrolment-registration is not in apps/frontend/config/modules.enabled.yaml");

  test("shows the candidates registered through the enrolment API", async ({ page, request }) => {
    // One user who lands on the Examination Staff dashboard (first role) and may also register students.
    const staff = await organisationWithUser(request, {
      academyType: "sports-college",
      role: "examination-staff",
      extraRoles: ["registration-staff"],
    });
    const api = "/api/v1/enrolment-registration";
    const headers = { Authorization: `Bearer ${staff.token}` };
    const term = randomUUID();
    const offering = randomUUID();
    const day = 24 * 3600 * 1000;
    const window = await request.put(`${api}/terms/${term}/registration-window`, {
      headers,
      data: { opens_at: new Date(Date.now() - day).toISOString(), closes_at: new Date(Date.now() + day).toISOString() },
    });
    expect(window.ok(), await window.text()).toBeTruthy();
    for (const name of ["Asha Rao", "Ben Okafor"]) {
      const enrolment = await request.post(`${api}/programme-enrolments`, {
        headers,
        data: { person_id: randomUUID(), student_name: name, programme_id: randomUUID(), start_academic_period_id: term },
      });
      expect(enrolment.ok(), await enrolment.text()).toBeTruthy();
      const registration = await request.post(`${api}/registrations`, {
        headers,
        data: {
          programme_enrolment_id: (await enrolment.json()).id,
          course_offering_id: offering,
          section_id: randomUUID(),
          academic_period_id: term,
        },
      });
      expect(registration.ok(), await registration.text()).toBeTruthy();
    }

    await signIn(page, staff);
    const panel = widget(page, "Registered candidates");
    // No academic-management events reach this module without the event relay: every term, offering id shown.
    await expect(panel.getByLabel("Registered candidates summary")).toHaveText("2 registered · all terms");
    const row = panel.getByRole("list", { name: "Busiest course offerings" }).getByRole("listitem");
    await expect(row).toHaveCount(1);
    await expect(row).toContainText(`Course offering ${offering.slice(0, 8)}`);
    await expect(row).toContainText("2 registered");
  });
});
