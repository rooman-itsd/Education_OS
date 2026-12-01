import { expect, test } from "@playwright/test";
import { addUser, organisationAdmin, type DashboardUser } from "./organisation";
import { created, dayFromNow, expectBody, probe, shipped, signIn, standardPlan, waitingFor, widget, type LayoutWidget } from "./widgets";

/**
 * Coach dashboard (layout platform/identity/config/dashboards/coach.yaml, which extends the Faculty layout; the role
 * exists in the sports-college profile).
 *
 * What runs depends on what has shipped; each skip says what it waits for:
 * - always: a coach signs in and lands on their dashboard;
 * - for every widget of the layout, the inherited Faculty ones included, whose module is in
 *   apps/frontend/config/modules.enabled.yaml: the panel renders by its registered title and shows its empty
 *   state, or says its data is not available while the backend is missing (the coach holds the faculty role's
 *   permissions through `extends`);
 * - widgets of modules not enabled yet are skipped, naming the module and the sprint batch that builds it;
 *   facility-booking.bookings (upcoming bookings on the resources the coach approves) is checked by its empty state,
 *   then by a booking facility staff make on a track the coach approves;
 *   wearables.alerts is not built in v1 (see NOT_BUILT);
 * - the sports data journeys need their module enabled; each creates its own data (squad-overview and
 *   reviews-pending do not need athlete tagging, so they do not depend on the athlete-performance.athlete.registered
 *   event reaching their module).
 *
 * The sports suite is the profile's one specialized suite, so Trial includes it; facilities is not in Trial, so the
 * super admin moves the organisation to Standard first. The empty-state tests run before any data is created
 * (serial mode). Loading states are covered by the modules' unit tests, not here.
 */

const TITLE = "Coach";

const WIDGETS: LayoutWidget[] = [
  // Inherited from the Faculty layout (extends: faculty).
  {
    id: "timetable-attendance.today-classes",
    module: "academics/timetable-attendance",
    batch: "#325",
    title: "Teaching today",
    probe: "/timetable-attendance/me/teaching-schedule",
    empty: "No classes to teach today",
    unavailable: "Timetable and attendance are not available yet.",
  },
  {
    id: "timetable-attendance.attendance-to-mark",
    module: "academics/timetable-attendance",
    batch: "#325",
    title: "Attendance to mark",
    probe: "/timetable-attendance/me/attendance-to-mark",
    empty: "No attendance waiting to be marked",
    unavailable: "Timetable and attendance are not available yet.",
  },
  {
    id: "lms.assignments-to-grade",
    module: "academics/lms",
    batch: "#326",
    title: "Assignments to grade",
    probe: "/lms/me/grading-queue",
    empty: "Nothing waiting to be graded",
    unavailable: "Course data is not available yet.",
  },
  {
    id: "examinations.exam-duties",
    module: "academics/examinations",
    batch: "#325",
    title: "My exam duties",
    probe: "/examinations/me/duties",
    empty: "No upcoming exam duties.",
    unavailable: "Examinations data is not available yet.",
  },
  {
    id: "academic-management.course-roster",
    module: "academics/academic-management",
    batch: "#100",
    title: "Course roster",
    probe: "/academic-management/me/offerings",
    empty: "No courses this term",
    // No active term: academic-management answers 404 active_term_not_found, which the widget shows as nothing this term.
    emptyCode: "active_term_not_found",
    unavailable: "No courses this term",
    forbidden: "Could not load your courses",
  },
  {
    // Inherited from the Faculty layout (#421): the instructor's own upcoming bookings (MyBookingsWidget.tsx).
    id: "facility-booking.my-bookings",
    module: "facilities/facility-booking",
    batch: "#421",
    title: "My bookings",
    probe: "/facility-booking/bookings?scope=mine&from=now&status=pending,confirmed,checked_in&page_size=6",
    empty: "No upcoming bookings",
    unavailable: "Booking data is not available yet.",
  },
  // The coach's own widgets.
  {
    id: "athlete-performance.squad-overview",
    module: "sports/athlete-performance",
    batch: "#330",
    title: "Squad overview",
    probe: "/athlete-performance/reports/squad-summary",
    empty: "No athletes yet",
    unavailable: "Athlete performance data is not available yet.",
  },
  {
    id: "training-video-analysis.session-plan",
    module: "sports/training-video-analysis",
    batch: "#330",
    title: "Session plan",
    probe: "/training-video-analysis/sessions?status=scheduled&limit=1",
    empty: "No sessions scheduled",
    unavailable: "Training video data is not available yet.",
  },
  {
    id: "training-video-analysis.reviews-pending",
    module: "sports/training-video-analysis",
    batch: "#330",
    title: "Videos to review",
    probe: "/training-video-analysis/videos?annotated=false&limit=6",
    empty: "No videos waiting for review",
    unavailable: "Training video data is not available yet.",
  },
  {
    id: "facility-booking.bookings",
    module: "facilities/facility-booking",
    batch: "#331",
    title: "Upcoming bookings",
    probe: "/facility-booking/bookings?scope=managed&from=now&status=pending,confirmed,checked_in&page_size=6",
    empty: "No upcoming bookings",
    unavailable: "Booking data is not available yet.",
  },
  // An integration, not a module: listed by its folder so the skip names where it lives.
  { id: "wearables.alerts", module: "integrations/wearables", batch: "after launch" },
  {
    id: "tournament-events.calendar",
    module: "sports/tournament-events",
    batch: "#330",
    title: "Tournament calendar",
    probe: `/tournament-events/calendar?from=${dayFromNow(0)}&to=${dayFromNow(27)}`,
    empty: "Nothing on the calendar",
    unavailable: "Tournament data is not available yet.",
  },
];

/**
 * Widgets the layout lists that no v1 batch builds, and why: they skip with this reason instead of waitingFor's.
 * (A local helper: widgets.ts has no notion of a widget that is not planned.)
 */
const NOT_BUILT: Record<string, string> = {
  "wearables.alerts": "not built in v1: integrations/wearables is a placeholder for after launch (docs/team/sprint-v1.0.md)",
};
const why = (w: LayoutWidget) => NOT_BUILT[w.id] ?? waitingFor(w);

const SHIPPED = WIDGETS.filter(shipped);
const byId = (id: string) => WIDGETS.find((w) => w.id === id)!;

let admin: DashboardUser;
let user: DashboardUser;
/** Facility staff: they run the resource register, so they set up the track the coach approves. */
let facilityStaff: DashboardUser;
/** Per shipped widget id: what its GET answered the coach. */
const status: Record<string, number> = {};
const ready = (id: string) => shipped(byId(id)) && status[id] === 200;

test.describe.configure({ mode: "serial" });

test.beforeAll(async ({ request }) => {
  admin = await organisationAdmin(request, { academyType: "sports-college" });
  await standardPlan(request, admin.organisation.id);
  user = await addUser(request, admin, "coach");
  facilityStaff = await addUser(request, admin, "facility-staff");
  for (const w of SHIPPED) status[w.id] = await probe(request, user, w);
});

test(`a coach signs in and lands on the ${TITLE} dashboard`, async ({ page }) => {
  await signIn(page, user);
  await expect(page.getByRole("region", { name: `${TITLE} dashboard` })).toBeVisible();
  await expect(page.getByText(`${user.organisation.name} · ${TITLE} dashboard`)).toBeVisible();
  await expect(page.getByText("Preview mode")).toHaveCount(0);
});

test.describe("coach widgets", () => {
  test("every shipped widget renders by its registered title", async ({ page }) => {
    test.skip(SHIPPED.length === 0, "none of the coach layout's modules is in apps/frontend/config/modules.enabled.yaml yet");
    await signIn(page, user);
    const dashboard = page.getByRole("region", { name: `${TITLE} dashboard` });
    for (const w of SHIPPED) await expect(dashboard.getByRole("heading", { name: w.title!, exact: true })).toBeVisible();
  });

  test("each shipped widget shows its empty state, or says its data is not available yet", async ({ page }) => {
    test.skip(SHIPPED.length === 0, "none of the coach layout's modules is in apps/frontend/config/modules.enabled.yaml yet");
    await signIn(page, user);
    for (const w of SHIPPED) await expectBody(page, w, status[w.id] ?? 0);
  });

  for (const w of WIDGETS.filter((w) => !shipped(w))) {
    test(`${w.id} renders once ${w.module} ships`, async ({ page }) => {
      test.skip(!shipped(w), why(w));
      // The shell renders an unregistered id as a "Not built yet" placeholder titled with the id itself.
      await signIn(page, user);
      await expect(page.getByRole("region", { name: `${TITLE} dashboard` })).toBeVisible();
      await expect(widget(page, w.id)).toHaveCount(0);
    });
  }
});

// Backend-dependent: these need their module's API to create the data through, so nothing here is faked. Each needs
// its module in both modules.enabled.yaml files; written as the finance-staff data journeys are written.
test.describe("with sports data", () => {
  test("athlete-performance.squad-overview counts the coach's athletes and their latest results", async ({ page, request }) => {
    const w = byId("athlete-performance.squad-overview");
    test.skip(!shipped(w), waitingFor(w));
    test.skip(!ready(w.id), `the athlete-performance API answered ${status[w.id]} to the coach role`);
    const discipline = await created<{ id: string }>(request, admin, "/athlete-performance/disciplines", {
      name: "Athletics",
      category: "individual",
      active: true,
    });
    const metric = await created<{ id: string }>(request, admin, "/athlete-performance/metrics", {
      name: "100 m sprint",
      unit: "s",
      direction: "lower_is_better",
      discipline_id: discipline.id,
    });
    const athleteA = await created<{ id: string }>(request, user, "/athlete-performance/athletes", {
      full_name: "Asha Verma",
      primary_discipline_id: discipline.id,
      coach_id: user.id,
      squad: "Sprints",
      status: "active",
    });
    const athleteB = await created<{ id: string }>(request, user, "/athlete-performance/athletes", {
      full_name: "Rohit Nair",
      primary_discipline_id: discipline.id,
      coach_id: user.id,
      squad: "Sprints",
      status: "active",
    });
    for (const athlete of [athleteA, athleteB]) {
      await created(request, user, "/athlete-performance/results", {
        athlete_id: athlete.id,
        metric_id: metric.id,
        value: 11.6,
        recorded_at: new Date().toISOString(),
        context: "training",
      });
    }
    await signIn(page, user);
    const panel = widget(page, "Squad overview");
    await expect(panel.getByText("No athletes yet")).toHaveCount(0);
    await expect(panel.locator("dl > div").filter({ hasText: "Athletes" })).toHaveText("Athletes2", { timeout: 20_000 }); // wait for the widget to load, do not race it
    await expect(panel.getByText("Asha Verma")).toBeVisible();
    await expect(panel.getByText("Rohit Nair")).toBeVisible();
    await expect(panel.getByText(/100 m sprint 11\.6 s/)).toHaveCount(2);
  });

  test("training-video-analysis.reviews-pending lists a video not annotated yet", async ({ page, request }) => {
    const w = byId("training-video-analysis.reviews-pending");
    test.skip(!shipped(w), waitingFor(w));
    test.skip(!ready(w.id), `the training-video-analysis API answered ${status[w.id]} to the coach role`);
    await created(request, user, "/training-video-analysis/videos", {
      title: "Block starts, lane 4",
      video_url: "https://videos.example.com/e2e.mp4",
      duration_seconds: 95,
      uploader_id: user.id,
      recorded_at: new Date().toISOString(),
    });
    await signIn(page, user);
    const panel = widget(page, "Videos to review");
    await expect(panel.getByText("No videos waiting for review")).toHaveCount(0);
    await expect(panel.getByText("Block starts, lane 4")).toBeVisible();
    await expect(panel.getByText("1:35")).toBeVisible();
  });

  test("tournament-events.calendar shows a published tournament in the next four weeks", async ({ page, request }) => {
    const w = byId("tournament-events.calendar");
    test.skip(!shipped(w), waitingFor(w));
    test.skip(!ready(w.id), `the tournament-events API answered ${status[w.id]} to the coach role`);
    // org-admin does not itself hold tournament-events:tournament:write/:publish (tournament-events' permissions.yaml
    // grants those only to tournament-events-admin, and platform/identity/config/dashboards/org-admin.yaml does not
    // list it in module_roles), so a dedicated tournament-events-admin user creates and publishes the tournament.
    const tournamentAdmin = await addUser(request, admin, "tournament-events-admin");
    const tournament = await created<{ id: string }>(request, tournamentAdmin, "/tournament-events/tournaments", {
      name: "State Athletics Championship",
      discipline: "Athletics",
      level: "state",
      format: "heats_and_finals",
      start_date: dayFromNow(7),
      end_date: dayFromNow(8),
      venue: "City stadium",
      hosting: "away",
    });
    await created(request, tournamentAdmin, `/tournament-events/tournaments/${tournament.id}/publish`, {});
    await signIn(page, user);
    const panel = widget(page, "Tournament calendar");
    await expect(panel.getByText("Nothing on the calendar")).toHaveCount(0);
    await expect(panel.getByText("State Athletics Championship")).toBeVisible();
    await expect(panel.getByText("City stadium", { exact: false })).toBeVisible();
  });
});

test.describe("with facility data", () => {
  test("facility-booking.bookings lists a booking later today on a track the coach approves", async ({ page, request }) => {
    const w = byId("facility-booking.bookings");
    test.skip(!shipped(w), waitingFor(w));
    test.skip(!ready(w.id), `the facility-booking API answered ${status[w.id]} to the coach role`);
    // As in facility-staff.spec.ts: the default slot grid is 30 minutes and "today" is the organisation's date in
    // FACILITY_BOOKING_TIMEZONE (UTC by default; the API inherits this process's environment), so book the next free
    // half hour, unless that runs past midnight in that zone. The coach sees bookings on the resources whose
    // approvers list them (scope=managed).
    const zone = process.env.FACILITY_BOOKING_TIMEZONE || "UTC";
    const day = (d: Date) => d.toLocaleDateString("en-CA", { timeZone: zone }); // YYYY-MM-DD
    const slot = 30 * 60_000;
    const start = new Date(Math.ceil((Date.now() + 5 * 60_000) / slot) * slot);
    const end = new Date(start.getTime() + slot);
    test.skip(day(end) !== day(new Date()), `too close to midnight in ${zone}`);
    const type = await created<{ id: string }>(request, facilityStaff, "/facility-booking/resource-types", { name: "Track" });
    const resource = await created<{ id: string }>(request, facilityStaff, "/facility-booking/resources", {
      name: "Athletics track",
      type_id: type.id,
      capacity: 30,
      approver_user_ids: [user.id],
    });
    await created(request, facilityStaff, "/facility-booking/bookings", {
      resource_id: resource.id,
      start_at: start.toISOString(),
      end_at: end.toISOString(),
      title: "Sprint session",
    });
    await signIn(page, user);
    const panel = widget(page, "Upcoming bookings");
    await expect(panel.getByText("No upcoming bookings")).toHaveCount(0);
    await expect(panel.getByText("Athletics track · Sprint session")).toBeVisible();
  });
});
