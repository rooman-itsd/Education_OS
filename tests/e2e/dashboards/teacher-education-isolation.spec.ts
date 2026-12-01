import { expect, test, type APIResponse } from "@playwright/test";
import { OPENING, SITE, seedPlacement, type Seeded } from "./field-training-data";
import { addUser, organisationAdmin, type DashboardUser } from "./organisation";
import { FRAMEWORK, LEVEL, SKILL, SUBMITTED_ITEM, seedAssessment, seedPortfolio, type Portfolio, type SkillProgress } from "./portfolio-skills-data";
import { signIn, standardPlan, widget } from "./widgets";

/**
 * Tenant isolation of the teacher-education roles (issue #327), end to end through the real APIs and the real dashboards. Two
 * organisations of the teacher-education-college profile. The first holds the data: a placement with a verified log, a portfolio
 * item awaiting review, and an assessment of the trainee. The second has a trainee, a mentor teacher, a practicum coordinator and
 * a skill-progress administrator of its own and nothing else. The checks:
 * - the first organisation's people DO see their data (the control: a refusal below is not an empty page for another reason);
 * - the second organisation's three dashboards show none of it;
 * - with the first organisation's real ids and a valid token of the second, every read is refused (404, or 403 where the role lacks
 *   the permission), carries nothing of the first organisation's data, and every write is refused and changes nothing;
 * - the second organisation's own lists and reports hold none of it.
 * Row-level security on a real PostgreSQL is covered by each module's test_rls_postgres.py; this is what a signed-in person can reach.
 */

const API = "/api/v1";
const as = (u: { token: string }) => ({ Authorization: `Bearer ${u.token}` });

let a: { trainee: DashboardUser; mentor: DashboardUser; coordinator: DashboardUser };
let b: { trainee: DashboardUser; mentor: DashboardUser; coordinator: DashboardUser; skillAdmin: DashboardUser };
let placement: Seeded;
let portfolio: Portfolio;
let progress: SkillProgress;

/** Everything of the first organisation's that must never appear in an answer to the second. */
const secrets = () => [SITE, OPENING, SUBMITTED_ITEM, SKILL, FRAMEWORK, LEVEL, placement.placementId, placement.openingId, portfolio.submitted.id, progress.assessment.id];

async function expectNoSecrets(text: string, label: string) {
  for (const secret of secrets()) expect(text, `${label} must not carry ${secret}`).not.toContain(secret);
}

async function expectRefusedWithoutLeak(response: APIResponse, label: string, allowed: number[] = [404]) {
  const text = await response.text();
  expect(allowed, `${label}: ${response.status()} ${text.slice(0, 120)}`).toContain(response.status());
  await expectNoSecrets(text, label);
}

test.describe.configure({ mode: "serial" });

test.beforeAll(async ({ request }) => {
  test.setTimeout(240_000);
  const orgA = await organisationAdmin(request, { academyType: "teacher-education-college" });
  const orgB = await organisationAdmin(request, { academyType: "teacher-education-college" });
  await standardPlan(request, orgA.organisation.id);
  await standardPlan(request, orgB.organisation.id);
  a = {
    trainee: await addUser(request, orgA, "teacher-trainee"),
    mentor: await addUser(request, orgA, "mentor-teacher"),
    coordinator: await addUser(request, orgA, "practicum-coordinator"),
  };
  b = {
    trainee: await addUser(request, orgB, "teacher-trainee"),
    mentor: await addUser(request, orgB, "mentor-teacher"),
    coordinator: await addUser(request, orgB, "practicum-coordinator"),
    skillAdmin: await addUser(request, orgB, "skill-progress-admin"),
  };
  const manager = await addUser(request, orgA, "portfolio-manager");
  const skillAdmin = await addUser(request, orgA, "skill-progress-admin");
  placement = await seedPlacement(request, { coordinator: a.coordinator, supervisor: a.mentor, trainee: a.trainee }, { start: true, log: true, verify: true });
  portfolio = await seedPortfolio(request, { manager, mentor: a.mentor, trainee: a.trainee });
  progress = await seedAssessment(request, { admin: skillAdmin, mentor: a.mentor, trainee: a.trainee });
});

test.describe("the first organisation, as the control", () => {
  test("its trainee sees the placement and the portfolio item", async ({ page }) => {
    await signIn(page, a.trainee);
    await expect(widget(page, "My placement").getByText(SITE)).toBeVisible({ timeout: 20_000 });
    await expect(widget(page, "My Portfolio").getByText(SUBMITTED_ITEM)).toBeVisible();
  });

  test("its coordinator sees the placement", async ({ page }) => {
    await signIn(page, a.coordinator);
    await expect(widget(page, "Active placements")).toContainText(SITE, { timeout: 20_000 });
  });
});

test.describe("the second organisation's dashboards", () => {
  test("the trainee sees none of the first organisation's placement, portfolio or progress", async ({ page }) => {
    await signIn(page, b.trainee);
    await expect(widget(page, "My placement").getByText("No placement yet", { exact: true })).toBeVisible({ timeout: 20_000 });
    await expect(widget(page, "My Portfolio")).toBeVisible();
    await page.waitForLoadState("networkidle");
    for (const text of [SITE, OPENING, SUBMITTED_ITEM, SKILL, LEVEL]) await expect(page.getByText(text)).toHaveCount(0);
  });

  test("the mentor teacher sees nothing to assess, review or verify", async ({ page }) => {
    await signIn(page, b.mentor);
    await expect(widget(page, "Reviews Pending")).toBeVisible({ timeout: 20_000 });
    await page.waitForLoadState("networkidle");
    for (const text of [SITE, OPENING, SUBMITTED_ITEM, SKILL, LEVEL]) await expect(page.getByText(text)).toHaveCount(0);
  });

  test("the practicum coordinator sees none of the first organisation's openings, placements or skill levels", async ({ page }) => {
    await signIn(page, b.coordinator);
    await expect(widget(page, "Active placements")).toBeVisible({ timeout: 20_000 });
    await page.waitForLoadState("networkidle");
    for (const text of [SITE, OPENING, SKILL, LEVEL, FRAMEWORK]) await expect(page.getByText(text)).toHaveCount(0);
  });
});

test.describe("the second organisation's token against the first organisation's ids", () => {
  test("field-training: no placement, log or opening is readable, and no write is accepted", async ({ request }) => {
    await expectRefusedWithoutLeak(await request.get(`${API}/field-training/placements/${placement.placementId}`, { headers: as(b.coordinator) }), "GET placement");
    await expectRefusedWithoutLeak(await request.get(`${API}/field-training/openings/${placement.openingId}`, { headers: as(b.coordinator) }), "GET opening");
    await expectRefusedWithoutLeak(await request.get(`${API}/field-training/placements/${placement.placementId}/logs`, { headers: as(b.mentor) }), "GET logs of the placement", [403, 404]);
    await expectRefusedWithoutLeak(
      await request.post(`${API}/field-training/placements/${placement.placementId}/complete`, { headers: as(b.coordinator), data: {} }),
      "complete placement",
    );
    await expectRefusedWithoutLeak(
      await request.post(`${API}/field-training/logs/${placement.logId}/return`, { headers: as(b.mentor), data: { reason: "not yours" } }),
      "return log",
      [403, 404, 422],
    );
    // Their own lists hold none of it.
    const list = await request.get(`${API}/field-training/placements`, { headers: as(b.coordinator) });
    expect(list.status()).toBe(200);
    await expectNoSecrets(await list.text(), "list placements");
    const mine = await request.get(`${API}/field-training/me/placements`, { headers: as(b.trainee) });
    expect(await mine.json()).toEqual([]);
    // And the first organisation's placement is untouched: still active for its own coordinator.
    const own = await request.get(`${API}/field-training/placements/${placement.placementId}`, { headers: as(a.coordinator) });
    expect(own.status()).toBe(200);
    expect(((await own.json()) as { status: string }).status).toBe("active");
  });

  test("portfolio: the item is not readable, cannot be reviewed, and stays awaiting review", async ({ request }) => {
    await expectRefusedWithoutLeak(await request.get(`${API}/portfolio/items/${portfolio.submitted.id}`, { headers: as(b.trainee) }), "GET item (trainee)");
    await expectRefusedWithoutLeak(await request.get(`${API}/portfolio/items/${portfolio.submitted.id}`, { headers: as(b.mentor) }), "GET item (mentor)");
    await expectRefusedWithoutLeak(
      await request.post(`${API}/portfolio/items/${portfolio.submitted.id}/reviews`, { headers: as(b.mentor), data: { decision: "approved" } }),
      "review item",
      [403, 404],
    );
    const mine = await request.get(`${API}/portfolio/items?scope=mine`, { headers: as(b.trainee) });
    expect(((await mine.json()) as { total: number }).total).toBe(0);
    const own = await request.get(`${API}/portfolio/items/${portfolio.submitted.id}`, { headers: as(a.trainee) });
    expect(((await own.json()) as { status: string }).status).toBe("submitted");
  });

  test("skill-progress: the assessment, the trainee's progress and the framework are not reachable, and nothing is verified or voided", async ({ request }) => {
    await expectRefusedWithoutLeak(await request.get(`${API}/skill-progress/assessments/${progress.assessment.id}`, { headers: as(b.skillAdmin) }), "GET assessment");
    await expectRefusedWithoutLeak(
      await request.post(`${API}/skill-progress/assessments/${progress.assessment.id}/verify`, { headers: as(b.skillAdmin), data: {} }),
      "verify assessment",
      [403, 404, 422],
    );
    await expectRefusedWithoutLeak(
      await request.post(`${API}/skill-progress/assessments/${progress.assessment.id}/void`, { headers: as(b.skillAdmin), data: { reason: "not yours" } }),
      "void assessment",
      [403, 404, 422],
    );
    await expectRefusedWithoutLeak(await request.get(`${API}/skill-progress/frameworks/${progress.framework.id}`, { headers: as(b.skillAdmin) }), "GET framework");
    // Another organisation's learner id: no progress, whether the answer is a refusal or an empty record.
    const learner = await request.get(`${API}/skill-progress/learners/${a.trainee.id}/progress`, { headers: as(b.coordinator) });
    expect([200, 404]).toContain(learner.status());
    await expectNoSecrets(await learner.text(), "learner progress");
    const summary = await request.get(`${API}/skill-progress/reports/framework-summary`, { headers: as(b.coordinator) });
    expect(summary.status()).toBe(200);
    await expectNoSecrets(await summary.text(), "framework summary");
    // The first organisation's assessment is still there and not void.
    const own = await request.get(`${API}/skill-progress/assessments/${progress.assessment.id}`, { headers: as(a.mentor) });
    expect(own.status()).toBe(200);
    expect(((await own.json()) as { status?: string }).status).not.toBe("void");
  });
});
