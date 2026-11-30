import { expect, test, type Page } from "@playwright/test";
import { addUser, organisationAdmin, type DashboardUser } from "./organisation";
import {
  DRAFT_ITEM,
  FRAMEWORK,
  LEVEL,
  SKILL,
  SUBMITTED_ITEM,
  seedAssessment,
  seedPortfolio,
  type Portfolio,
} from "./portfolio-skills-data";
import { signIn, standardPlan, widget } from "./widgets";

/**
 * Portfolio and skill-progress with data, across the teacher-education roles (the empty and unavailable states of these
 * widgets are covered by each dashboard's own spec). One organisation, set up through the API:
 * - the trainee's My Portfolio lists a draft and a submitted item; the mentor, named reviewer of the item type, sees the
 *   submitted one under Reviews Pending, and once they approve it, it leaves their list and the trainee sees it approved;
 *   another mentor teacher, not a reviewer, sees nothing, and a trainee cannot review;
 * - an assessment of the trainee, recorded with the mentor as evaluator, waits under Assessments to verify and already
 *   counts in the trainee's My progress and the coordinator's Skill levels; the recorder cannot verify it, a second administrator
 *   does (which clears the evaluator's list), and voiding takes it out of the progress again; a second trainee sees none of it.
 * The tests run in order: the second half of each pair changes what the first half reads.
 */

const API = "/api/v1";
const as = (u: { token: string }) => ({ Authorization: `Bearer ${u.token}` });

/** Sign in as another user in the same page: the app keeps its session in the browser, so it is cleared first. */
async function switchTo(page: Page, user: DashboardUser) {
  await page.goto("/app");
  await page.evaluate(() => {
    localStorage.clear();
    sessionStorage.clear();
  });
  await signIn(page, user);
}

let admin: DashboardUser;
let verifier: DashboardUser;
let trainee: DashboardUser;
let otherTrainee: DashboardUser;
let mentor: DashboardUser;
let otherMentor: DashboardUser;
let coordinator: DashboardUser;
let portfolio: Portfolio;
let assessmentId: string;

test.describe.configure({ mode: "serial" });

test.beforeAll(async ({ request }) => {
  test.setTimeout(120_000);
  const org = await organisationAdmin(request, { academyType: "teacher-education-college" });
  await standardPlan(request, org.organisation.id);
  trainee = await addUser(request, org, "teacher-trainee");
  otherTrainee = await addUser(request, org, "teacher-trainee", "trainee-two");
  mentor = await addUser(request, org, "mentor-teacher");
  otherMentor = await addUser(request, org, "mentor-teacher", "mentor-two");
  coordinator = await addUser(request, org, "practicum-coordinator");
  const manager = await addUser(request, org, "portfolio-manager");
  admin = await addUser(request, org, "skill-progress-admin");
  verifier = await addUser(request, org, "skill-progress-admin", "sp-admin-two");
  portfolio = await seedPortfolio(request, { manager, mentor, trainee });
  assessmentId = (await seedAssessment(request, { admin, mentor, trainee })).assessment.id;
});

test.describe("portfolio", () => {
  test("the trainee's portfolio lists the draft and the submitted item, each with its status", async ({ page }) => {
    await signIn(page, trainee);
    const panel = widget(page, "My Portfolio");
    await expect(panel.getByText("No portfolio items yet")).toHaveCount(0);
    const draft = panel.getByRole("listitem").filter({ hasText: DRAFT_ITEM });
    const submitted = panel.getByRole("listitem").filter({ hasText: SUBMITTED_ITEM });
    await expect(draft.getByText("Draft", { exact: true })).toBeVisible();
    await expect(submitted.getByText("Submitted", { exact: true })).toBeVisible();
  });

  test("the reviewer sees the submitted item awaiting review, and not the draft", async ({ page }) => {
    await signIn(page, mentor);
    const panel = widget(page, "Reviews Pending");
    await expect(panel.getByText("No reviews pending")).toHaveCount(0);
    const row = panel.getByRole("list", { name: "Pending reviews" }).getByRole("listitem");
    await expect(row).toHaveCount(1);
    await expect(row).toContainText(SUBMITTED_ITEM);
    await expect(row.getByText("Awaiting Review", { exact: true })).toBeVisible();
    await expect(panel.getByText(DRAFT_ITEM)).toHaveCount(0);
  });

  test("another mentor teacher, who reviews no item type, sees nothing to review", async ({ page, request }) => {
    const list = await request.get(`${API}/portfolio/items?scope=managed&status=submitted,under_review`, { headers: as(otherMentor) });
    expect(list.status()).toBe(200);
    expect(((await list.json()) as { total: number }).total).toBe(0);
    await signIn(page, otherMentor);
    await expect(widget(page, "Reviews Pending").getByText("No reviews pending", { exact: true })).toBeVisible();
    const review = await request.post(`${API}/portfolio/items/${portfolio.submitted.id}/reviews`, {
      headers: as(otherMentor),
      data: { decision: "approved" },
    });
    expect([review.status(), ((await review.json()) as { detail?: { code?: string } }).detail?.code]).toEqual([403, "forbidden"]);
  });

  test("a trainee cannot review, not even their own item, and cannot read another trainee's items", async ({ request }) => {
    const own = await request.post(`${API}/portfolio/items/${portfolio.submitted.id}/reviews`, { headers: as(trainee), data: { decision: "approved" } });
    expect(own.status()).toBe(403);
    const theirs = await request.get(`${API}/portfolio/items/${portfolio.submitted.id}`, { headers: as(otherTrainee) });
    expect(theirs.status()).toBe(404);
    const mine = await request.get(`${API}/portfolio/items?scope=mine`, { headers: as(otherTrainee) });
    expect(((await mine.json()) as { total: number }).total).toBe(0);
  });

  test("approving the item takes it off the reviewer's list and shows it approved to the trainee", async ({ page, request }) => {
    const reviewed = await request.post(`${API}/portfolio/items/${portfolio.submitted.id}/reviews`, {
      headers: as(mentor),
      data: { decision: "approved", score: 9, comments: "Well sequenced." },
    });
    expect(reviewed.status(), await reviewed.text()).toBe(201);
    // A decided item cannot be reviewed again.
    const again = await request.post(`${API}/portfolio/items/${portfolio.submitted.id}/reviews`, { headers: as(mentor), data: { decision: "approved" } });
    expect(again.status()).toBe(409);
    await signIn(page, mentor);
    await expect(widget(page, "Reviews Pending").getByText("No reviews pending", { exact: true })).toBeVisible();
    await switchTo(page, trainee);
    const row = widget(page, "My Portfolio").getByRole("listitem").filter({ hasText: SUBMITTED_ITEM });
    await expect(row.getByText("Approved", { exact: true })).toBeVisible();
  });
});

test.describe("skill progress", () => {
  test("the evaluator sees the recorded assessment waiting to be verified", async ({ page }) => {
    await signIn(page, mentor);
    const panel = widget(page, "Assessments to verify");
    await expect(panel.getByText("Nothing to verify")).toHaveCount(0);
    await expect(panel.getByText("1 assessment waiting", { exact: true })).toBeVisible();
    const row = panel.getByRole("list", { name: "Assessments to verify" }).getByRole("listitem");
    await expect(row).toContainText(SKILL);
    await expect(row.getByText(LEVEL, { exact: true })).toBeVisible();
  });

  test("a recorded assessment already counts: the progress of the trainee and the cohort overview show the level", async ({ page }) => {
    await signIn(page, trainee);
    const mine = widget(page, "My progress");
    await expect(mine.getByText("1 skill assessed", { exact: true })).toBeVisible();
    const skill = mine.getByRole("list", { name: "My skills" }).getByRole("listitem").filter({ hasText: SKILL });
    await expect(skill.getByText(LEVEL, { exact: true })).toBeVisible();
    await switchTo(page, coordinator);
    const overview = widget(page, "Skill levels");
    await expect(overview.getByText("No assessments yet")).toHaveCount(0);
    const framework = overview.getByRole("list", { name: "Skill levels by framework" }).getByRole("listitem").filter({ hasText: FRAMEWORK });
    await expect(framework).toContainText(`${LEVEL} 1`);
    await expect(framework.getByText("1 learner", { exact: true })).toBeVisible();
  });

  test("a second trainee sees nothing of it, and a trainee records and verifies nothing", async ({ page, request }) => {
    const theirs = await request.get(`${API}/skill-progress/me/progress`, { headers: as(otherTrainee) });
    expect(((await theirs.json()) as { current_skills?: unknown[] }).current_skills ?? []).toEqual([]);
    const read = await request.get(`${API}/skill-progress/assessments/${assessmentId}`, { headers: as(otherTrainee) });
    expect([403, 404]).toContain(read.status());
    const record = await request.post(`${API}/skill-progress/assessments`, {
      headers: as(trainee),
      data: { learner_id: trainee.id, evaluator_id: mentor.id, skill_id: assessmentId, rubric_id: assessmentId, criterion_scores: [], overall_score: 1, level_achieved: "proficient" },
    });
    expect(record.status()).toBe(403);
    for (const who of [trainee, otherTrainee]) {
      expect((await request.post(`${API}/skill-progress/assessments/${assessmentId}/verify`, { headers: as(who), data: {} })).status(), who.email).toBe(403);
    }
    await signIn(page, otherTrainee);
    await expect(widget(page, "My progress").getByText("No assessments yet", { exact: true })).toBeVisible();
  });

  test("the recorder cannot verify their own recording; a second administrator does, which clears the list of the evaluator", async ({ page, request }) => {
    const own = await request.post(`${API}/skill-progress/assessments/${assessmentId}/verify`, { headers: as(admin), data: {} });
    expect(own.status()).toBe(400);
    const verified = await request.post(`${API}/skill-progress/assessments/${assessmentId}/verify`, { headers: as(verifier), data: {} });
    expect(verified.status(), await verified.text()).toBe(200);
    expect(((await verified.json()) as { status: string }).status).toBe("verified");
    // Verified already: a second verification is refused, not a second state change.
    expect((await request.post(`${API}/skill-progress/assessments/${assessmentId}/verify`, { headers: as(verifier), data: {} })).status()).toBeGreaterThanOrEqual(400);
    await signIn(page, mentor);
    await expect(widget(page, "Assessments to verify").getByText("Nothing to verify", { exact: true })).toBeVisible();
    await switchTo(page, trainee); // verified, it still counts
    await expect(widget(page, "My progress").getByText("1 skill assessed", { exact: true })).toBeVisible();
  });

  test("voiding the assessment takes it out of the progress and the overview, and the record stays", async ({ page, request }) => {
    const voided = await request.post(`${API}/skill-progress/assessments/${assessmentId}/void`, { headers: as(verifier), data: {} });
    expect(voided.status(), await voided.text()).toBe(200);
    await signIn(page, trainee);
    await expect(widget(page, "My progress").getByText("No assessments yet", { exact: true })).toBeVisible();
    await switchTo(page, coordinator);
    await expect(widget(page, "Skill levels").getByText("No assessments yet", { exact: true })).toBeVisible();
    const kept = await request.get(`${API}/skill-progress/assessments/${assessmentId}`, { headers: as(verifier) });
    expect(((await kept.json()) as { status: string }).status).toBe("voided");
  });
});
