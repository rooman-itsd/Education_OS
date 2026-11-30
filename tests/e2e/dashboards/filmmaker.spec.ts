import { expect, test } from "@playwright/test";
import { addUser, organisationAdmin, type DashboardUser } from "./organisation";
import { created, expectBody, probe, shipped, signIn, standardPlan, waitingFor, widget, type LayoutWidget } from "./widgets";

/**
 * Filmmaker dashboard (layout platform/identity/config/dashboards/filmmaker.yaml, which extends the Student layout; the role exists in the
 * film-media-institute profile). Issue #320.
 *
 * What runs depends on what has shipped; each skip says what it waits for:
 * - always: a filmmaker signs in and lands on their dashboard;
 * - for every widget of the layout whose module is in apps/frontend/config/modules.enabled.yaml and exports it: the
 *   panel renders by its registered title and shows its empty state, or says its data is not available while the
 *   backend is missing;
 * - widgets of modules not enabled yet, or not exported yet, are skipped, naming the module and the sprint batch that
 *   builds it: projects (#339), timetable-attendance and examinations (#325), lms (#326), transport and library (#338);
 * - data journeys: an item the filmmaker asks to borrow shows in inventory-equipment.my-loans (facility staff set up
 *   the item and receive stock; the filmmaker requests the loan), and a screening scheduled two weeks out shows in
 *   productions.upcoming (a productions coordinator creates and schedules the screening).
 *
 * facilities is not in the Trial plan (platform/billing/config/plans.yaml), so the super admin moves the organisation
 * to Standard first. The empty-state tests run before any data is created (serial mode). Loading states are covered
 * by the modules' unit tests, not here.
 */

const TITLE = "Filmmaker";

const WIDGETS: LayoutWidget[] = [
  // Inherited from the Student layout (extends: student).
  {
    id: "timetable-attendance.today",
    module: "academics/timetable-attendance",
    batch: "#325",
    title: "Today's classes",
    probe: "/timetable-attendance/me/schedule",
    empty: "No classes today",
    unavailable: "Timetable and attendance are not available yet.",
  },
  {
    id: "timetable-attendance.attendance-summary",
    module: "academics/timetable-attendance",
    batch: "#325",
    title: "My attendance",
    probe: "/timetable-attendance/me/attendance-summary",
    empty: "No attendance recorded yet",
    // No active term: timetable-attendance answers 404 active_term_not_found, which the widget shows as nothing recorded yet.
    emptyCode: "active_term_not_found",
    unavailable: "Timetable and attendance are not available yet.",
  },
  {
    // Texts of UpcomingAssessments.tsx and errorMessage in examinations/frontend/src/widgets/useWidgetData.tsx.
    id: "examinations.upcoming-assessments",
    module: "academics/examinations",
    batch: "#325",
    title: "Upcoming assessments",
    probe: "/examinations/me/exam-schedule",
    empty: "No upcoming exams.",
    unavailable: "Examinations data is not available yet.",
    forbidden: "You do not have access to this.",
  },
  {
    id: "lms.course-materials",
    module: "academics/lms",
    batch: "#326",
    title: "Course materials",
    probe: "/lms/me/course-materials?limit=1",
    empty: "No new course materials",
    unavailable: "Course data is not available yet.",
  },

  {
    id: "fees-accounts.fee-dues",
    module: "finance-operations/fees-accounts",
    batch: "#107",
    title: "Fee dues",
    probe: "/fees-accounts/me/dues",
    empty: "No fees due",
    unavailable: "Fee data is not available yet.",
  },
  {
    id: "hostel.notices",
    module: "campus-life/hostel",
    batch: "#338",
    title: "Hostel notices",
    probe: "/hostel/me/notices?limit=1",
    empty: "No hostel notices right now",
    unavailable: "Could not load hostel notices",
    forbidden: "Could not load hostel notices",
  },
  {
    id: "transport.notices",
    module: "campus-life/transport",
    batch: "#338",
    title: "Transport notices",
    probe: "/transport/me/notices?limit=1",
    empty: "No transport notices right now",
    unavailable: "Transport data is not available yet.",
  },
  {
    id: "library.loans",
    module: "campus-life/library",
    batch: "#338",
    title: "Library loans",
    probe: "/library/me/loans",
    empty: "No books on loan",
    unavailable: "Library data is not available yet.",
  },
  // The filmmaker's own widgets.
  {
    id: "projects.my-projects",
    module: "practice/projects",
    batch: "#339",
    title: "My projects",
    probe: "/projects/me/projects",
    empty: "You are not on a project yet",
    unavailable: "Projects data is not available yet.",
  },
  {
    id: "projects.milestones-due",
    module: "practice/projects",
    batch: "#339",
    title: "Milestones due",
    probe: "/projects/me/milestones?within_days=14",
    empty: "Nothing due in the next two weeks",
    unavailable: "Projects data is not available yet.",
  },
  {
    // Texts of MyBookingsWidget.tsx and UpcomingBookings.tsx (facility-booking, merged in #395).
    id: "facility-booking.my-bookings",
    module: "facilities/facility-booking",
    batch: "#331",
    title: "My bookings",
    probe: "/facility-booking/bookings?scope=mine&from=now&status=pending,confirmed,checked_in&page_size=6",
    empty: "No upcoming bookings",
    unavailable: "Booking data is not available yet.",
  },
  {
    id: "inventory-equipment.my-loans",
    module: "facilities/inventory-equipment",
    batch: "#331",
    title: "My loans",
    probe: "/inventory-equipment/loans?scope=mine&open=true&page_size=50",
    empty: "Nothing on loan",
    unavailable: "Inventory data is not available yet.",
  },
  {
    // Texts of MyPortfolioWidget.tsx (practice/portfolio, merged in #413).
    id: "portfolio.my-portfolio",
    module: "practice/portfolio",
    batch: "#322",
    title: "My Portfolio",
    probe: "/portfolio/items?scope=mine&page_size=6",
    empty: "No portfolio items yet",
    unavailable: "Portfolio data is not available yet.",
  },
  {
    id: "productions.upcoming",
    module: "practice/productions",
    batch: "#318",
    title: "Upcoming productions",
    probe: "/productions/upcoming",
    empty: "Nothing coming up",
    unavailable: "Production data is not available yet.",
  },
];
const SHIPPED = WIDGETS.filter(shipped);
const byId = (id: string) => WIDGETS.find((w) => w.id === id)!;

let admin: DashboardUser;
let user: DashboardUser;
/** Facility staff: they run the catalogue and stores, so they set up the item the filmmaker borrows. */
let facilityStaff: DashboardUser;
/** Productions coordinator: creates and schedules the screening (filmmaker only reads upcoming). */
let productionsCoordinator: DashboardUser;
/** Per shipped widget id: what its GET answered the filmmaker. */
const status: Record<string, number> = {};
const ready = (id: string) => shipped(byId(id)) && status[id] === 200;

test.describe.configure({ mode: "serial" });

test.beforeAll(async ({ request }) => {
  admin = await organisationAdmin(request, { academyType: "film-media-institute" });
  await standardPlan(request, admin.organisation.id);
  user = await addUser(request, admin, "filmmaker");
  facilityStaff = await addUser(request, admin, "facility-staff");
  productionsCoordinator = await addUser(request, admin, "productions-coordinator");
  for (const w of SHIPPED) status[w.id] = await probe(request, user, w);
});

test(`a filmmaker signs in and lands on the ${TITLE} dashboard`, async ({ page }) => {
  await signIn(page, user);
  await expect(page.getByRole("region", { name: `${TITLE} dashboard` })).toBeVisible();
  await expect(page.getByText(`${user.organisation.name} · ${TITLE} dashboard`)).toBeVisible();
  await expect(page.getByText("Preview mode")).toHaveCount(0);
});

test.describe("filmmaker widgets", () => {
  test("every shipped widget renders by its registered title", async ({ page }) => {
    test.skip(SHIPPED.length === 0, "none of the filmmaker layout's modules is in apps/frontend/config/modules.enabled.yaml yet");
    await signIn(page, user);
    const dashboard = page.getByRole("region", { name: `${TITLE} dashboard` });
    for (const w of SHIPPED) await expect(dashboard.getByRole("heading", { name: w.title!, exact: true })).toBeVisible();
  });

  test("each shipped widget shows its empty state, or says its data is not available yet", async ({ page }) => {
    test.skip(SHIPPED.length === 0, "none of the filmmaker layout's modules is in apps/frontend/config/modules.enabled.yaml yet");
    await signIn(page, user);
    for (const w of SHIPPED) await expectBody(page, w, status[w.id] ?? 0);
  });

  for (const w of WIDGETS.filter((w) => !shipped(w))) {
    test(`${w.id} renders once ${w.module} ships`, async ({ page }) => {
      test.skip(!shipped(w), waitingFor(w));
      // The shell renders an unregistered id as a "Not built yet" placeholder titled with the id itself.
      await signIn(page, user);
      await expect(page.getByRole("region", { name: `${TITLE} dashboard` })).toBeVisible();
      await expect(widget(page, w.id)).toHaveCount(0);
    });
  }
});

test.describe("with facilities data", () => {
  test("inventory-equipment.my-loans lists an item the filmmaker asks to borrow", async ({ page, request }) => {
    const w = byId("inventory-equipment.my-loans");
    test.skip(!shipped(w), waitingFor(w));
    test.skip(!ready(w.id), `the inventory-equipment API answered ${status[w.id]} to the filmmaker role`);
    // Facility staff (item:manage, stock:manage) set up the catalogue and receive stock, as in production-manager.spec.ts.
    // The item is loanable by default and not consumable (consumables are refused with consumable_not_loanable); the
    // category sets no borrower_role_ids, so any role holding loan:request may borrow (check_loan_line in
    // inventory-equipment's domain/rules.py), and no rule requires approval, so the loan is approved at once.
    const category = await created<{ id: string }>(request, facilityStaff, "/inventory-equipment/categories", { name: "Camera gear" });
    const location = await created<{ id: string }>(request, facilityStaff, "/inventory-equipment/locations", { name: "Camera store" });
    const item = await created<{ id: string }>(request, facilityStaff, "/inventory-equipment/items", {
      name: "Tripod",
      category_id: category.id,
      tracking: "quantity",
    });
    await created(request, facilityStaff, "/inventory-equipment/movements", {
      kind: "receipt",
      item_id: item.id,
      quantity: 2,
      to_location_id: location.id,
    });
    // A week ahead: within the default max_loan_days of 14.
    const due = new Date(Date.now() + 7 * 86_400_000);
    await created(request, user, "/inventory-equipment/loans", { lines: [{ item_id: item.id, quantity: 1 }], due_at: due.toISOString() });
    await signIn(page, user);
    const panel = widget(page, "My loans");
    await expect(panel.getByText("Nothing on loan")).toHaveCount(0);
    await expect(panel.getByText("Tripod", { exact: true })).toBeVisible();
    // MyLoansWidget's shortDate: "9 Nov" in the browser's (here the host's) time zone.
    await expect(panel.getByText(`Due ${due.toLocaleDateString("en-GB", { day: "numeric", month: "short" })}`)).toBeVisible();
    await expect(panel.getByText("Ready to collect")).toBeVisible();
  });
});

test.describe("with productions data", () => {
  test("productions.upcoming shows a scheduled screening", async ({ page, request }) => {
    const w = byId("productions.upcoming");
    test.skip(!shipped(w), waitingFor(w));
    test.skip(!ready(w.id), `the productions API answered ${status[w.id]} to the filmmaker role`);
    // A productions coordinator creates and schedules the screening two weeks out at 19:00 in this host's time zone.
    const screening = await created<{ id: string }>(request, productionsCoordinator, "/productions/productions", {
      title: "Student short showcase",
      kind: "screening",
    });
    const starts = new Date(Date.now() + 14 * 86_400_000);
    starts.setHours(19, 0, 0, 0);
    await created(request, productionsCoordinator, `/productions/productions/${screening.id}/schedule`, {
      starts_at: starts.toISOString(),
      ends_at: new Date(starts.getTime() + 2 * 60 * 60_000).toISOString(),
      venue: "Screening room",
    });
    await signIn(page, user);
    const panel = widget(page, "Upcoming productions");
    await expect(panel.getByText("Nothing coming up")).toHaveCount(0);
    const row = panel.getByRole("list", { name: "Coming up" }).getByRole("listitem").filter({ hasText: "Student short showcase" });
    await expect(row).toContainText("Screening · Screening room · 19:00");
  });
});
