import { expect, test } from "@playwright/test";
import { COURSE, STUDENTS, VENUE, get, post, seedScheduledClass, seedTeaching, type ScheduledClassData, type TeachingData } from "./faculty-data";
import { addUser, organisationAdmin, organisationWithUser, type DashboardUser } from "./organisation";
import { signIn, standardPlan, widget } from "./widgets";

/**
 * Student dashboard, real data (issues #325 and #326): the student's exam and attendance widgets read what the real examinations
 * and timetable-attendance APIs hold for them. Everything is created through the real APIs and the sign-in is a real student
 * account; nothing is mocked. The data (`seedTeaching`, `seedScheduledClass`): a term, a course and an offering, two registered
 * students, an exam cycle with one paper and a session, and a class held today; then the steps in `beforeAll`: an eligibility
 * run, one student made eligible by the controller, and the instructor taking attendance (one present, one absent).
 *
 * The students' person id is their identity user id here, which is how the module reads them while no account link event has
 * been delivered (docs/reviewer-decisions.md section 20 of examinations).
 */

const EX = "/api/v1/examinations";
const TA = "/api/v1/timetable-attendance";
const bearer = (who: { token: string }) => ({ Authorization: `Bearer ${who.token}` });

let data: TeachingData;
let classData: ScheduledClassData;
let outsider: DashboardUser;

test.describe.configure({ mode: "serial" });

test.beforeAll(async ({ request }) => {
  test.setTimeout(300_000);
  const admin = await organisationAdmin(request, { academyType: "engineering-college" });
  await standardPlan(request, admin.organisation.id);
  const faculty = await addUser(request, admin, "faculty");
  data = await seedTeaching(request, admin, faculty);
  classData = await seedScheduledClass(request, admin, data);
  const staff = await addUser(request, admin, "examination-staff", "exam-student-journey");
  const [first, second] = data.students as [DashboardUser, DashboardUser];

  // The exam's course code reaches examinations through an event; wait until the paper carries it.
  await expect
    .poll(async () => (await get<{ course_code?: string }>(request, staff, `${EX}/papers/${data.paper.id}`)).course_code, { timeout: 60_000 })
    .toBe(COURSE.code);
  // Candidates come from the registrations the enrolment events delivered.
  const cycles = await get<{ items: { id: string }[] }>(request, staff, `${EX}/exam-cycles`);
  const cycleId = cycles.items[0]!.id;
  await expect
    .poll(async () => {
      await post(request, staff, `${EX}/exam-cycles/${cycleId}/eligibility-runs`);
      return (await get<{ total: number }>(request, staff, `${EX}/candidates?exam_cycle_id=${cycleId}`)).total;
    }, { timeout: 90_000 })
    .toBe(STUDENTS.length);
  // The controller sets the first student eligible (a mandatory reason); the second stays pending (a manual review).
  const candidates = await get<{ items: { id: string; student_id: string }[] }>(request, staff, `${EX}/candidates?exam_cycle_id=${cycleId}`);
  const mine = candidates.items.find((c) => c.student_id === first.id)!;
  const set = await request.patch(`${EX}/candidates/${mine.id}`, {
    headers: bearer(staff),
    data: { eligibility_status: "eligible", reason: "attendance verified by the controller" },
  });
  expect(set.status(), await set.text()).toBe(200);

  // The instructor takes attendance: the first student present, the second absent, then closes the session.
  const url = `${TA}/scheduled-classes/${classData.scheduledClass.id}/attendance-session`;
  const opened = await request.post(url, { headers: bearer(faculty) });
  expect(opened.status(), await opened.text()).toBe(201);
  const session = (await opened.json()) as { id: string };
  const marked = await request.put(`${TA}/attendance-sessions/${session.id}/records`, {
    headers: bearer(faculty),
    data: { records: [{ student_id: first.id, status: "present" }, { student_id: second.id, status: "absent" }] },
  });
  expect(marked.status(), await marked.text()).toBe(200);
  const closed = await request.post(`${TA}/attendance-sessions/${session.id}/close`, { headers: bearer(faculty) });
  expect(closed.status(), await closed.text()).toBe(200);

  // A student of another organisation, with none of this data.
  outsider = await organisationWithUser(request, { academyType: "engineering-college", role: "student" });
});

test("the eligible student sees the exam with its course, component and status", async ({ page }) => {
  await signIn(page, data.students[0]!);
  const panel = widget(page, "Upcoming assessments");
  await expect(panel.getByText(`${COURSE.code} · END`)).toBeVisible({ timeout: 20_000 });
  await expect(panel.getByText("Eligible", { exact: true })).toBeVisible();
  await expect(panel.getByText("No upcoming exams.")).toHaveCount(0);
});

test("the other student's own status is pending, not the first student's", async ({ page }) => {
  await signIn(page, data.students[1]!);
  const panel = widget(page, "Upcoming assessments");
  await expect(panel.getByText(`${COURSE.code} · END`)).toBeVisible({ timeout: 20_000 });
  await expect(panel.getByText("Eligibility pending", { exact: true })).toBeVisible();
  await expect(panel.getByText("Eligible", { exact: true })).toHaveCount(0);
});

test("my attendance shows each student their own record, from the class the instructor closed", async ({ page }) => {
  await signIn(page, data.students[0]!);
  const mine = widget(page, "My attendance");
  await expect(mine.getByText("1 of 1 attended")).toBeVisible({ timeout: 20_000 });
  await expect(mine.getByText(/Overall 100%/)).toBeVisible();
  await expect(mine.getByText("No attendance recorded yet")).toHaveCount(0);
});

test("the absent student sees theirs: none attended, and below the minimum", async ({ page }) => {
  await signIn(page, data.students[1]!);
  const mine = widget(page, "My attendance");
  await expect(mine.getByText("0 of 1 attended")).toBeVisible({ timeout: 20_000 });
  await expect(mine.getByText(/short/)).toBeVisible();
  await expect(mine.getByText("1 of 1 attended")).toHaveCount(0);
});

test("today's classes lists the class the student is registered in, with its room", async ({ page }) => {
  await signIn(page, data.students[0]!);
  const today = widget(page, "Today's classes");
  await expect(today).toContainText(COURSE.title, { timeout: 20_000 });
  await expect(today).toContainText(VENUE);
  await expect(today.getByText("No classes today")).toHaveCount(0);
});

test("a student of another organisation sees none of it", async ({ page }) => {
  await signIn(page, outsider);
  await expect(widget(page, "Upcoming assessments").getByText("No upcoming exams.")).toBeVisible({ timeout: 20_000 });
  await expect(widget(page, "My attendance").getByText("No attendance recorded yet")).toBeVisible();
  await expect(widget(page, "Today's classes").getByText("No classes today")).toBeVisible();
  await expect(page.getByText(COURSE.code)).toHaveCount(0);
});

test("a student cannot call the staff operations behind these widgets", async ({ request }) => {
  const student = bearer(data.students[0]!);
  for (const [method, path] of [
    ["POST", `${EX}/exam-cycles/${randomId()}/eligibility-runs`],
    ["GET", `${EX}/candidates`],
    ["POST", `${TA}/scheduled-classes/${classData.scheduledClass.id}/attendance-session`],
  ] as const) {
    const r = await request.fetch(path, { method, headers: student });
    expect(r.status(), `${method} ${path}`).toBe(403);
  }
  expect((await request.get(`${EX}/me/exam-schedule`)).status()).toBe(401);
});

function randomId(): string {
  return crypto.randomUUID();
}
