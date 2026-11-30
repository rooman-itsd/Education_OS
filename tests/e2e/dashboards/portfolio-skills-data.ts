import type { APIRequestContext } from "@playwright/test";
import type { DashboardUser, OrganisationAdmin } from "./organisation";
import { created } from "./widgets";

/**
 * What the portfolio and skill-progress journeys set up through the API, as the roles of a teacher-education college would:
 * - portfolio: a portfolio manager defines the item type "Lesson plan" and names the mentor as its reviewer; the trainee
 *   makes a draft and a second item and submits it, which waits for the mentor;
 * - skill-progress: an administrator defines a framework, one skill with two levels and a rubric; the mentor is named the
 *   evaluator of an assessment of the trainee, recorded by the administrator. A recorded (submitted) assessment already counts
 *   in the trainee's progress and the cohort overview and waits to be verified by someone else: the learner, the evaluator and
 *   the recorder cannot verify it (a second administrator does).
 */
export const ITEM_TYPE = "Lesson plan";
export const DRAFT_ITEM = "Fractions lesson plan (draft)";
export const SUBMITTED_ITEM = "Ratio lesson plan";
export const FRAMEWORK = "Teaching practice standards";
export const SKILL = "Classroom management";
export const LEVEL = "Proficient";

export interface Portfolio {
  itemType: { id: string };
  draft: { id: string };
  submitted: { id: string };
}

export async function seedPortfolio(
  request: APIRequestContext,
  roles: { manager: DashboardUser; mentor: DashboardUser; trainee: DashboardUser },
): Promise<Portfolio> {
  const itemType = await created<{ id: string }>(request, roles.manager, "/portfolio/item-types", {
    name: ITEM_TYPE,
    description: "A planned lesson",
    requires_review: true,
    reviewer_person_ids: [roles.mentor.id],
  });
  const make = (title: string) =>
    created<{ id: string }>(request, roles.trainee, "/portfolio/items", {
      type_id: itemType.id,
      title,
      description: "Planned for Year 6",
      tags: ["maths"],
    });
  const draft = await make(DRAFT_ITEM);
  const submitted = await make(SUBMITTED_ITEM);
  await created(request, roles.trainee, `/portfolio/items/${submitted.id}/submit`, {});
  return { itemType, draft, submitted };
}

export interface SkillProgress {
  framework: { id: string };
  skill: { id: string };
  rubric: { id: string };
  assessment: { id: string };
}

export async function seedAssessment(
  request: APIRequestContext,
  roles: { admin: DashboardUser; mentor: DashboardUser; trainee: DashboardUser },
): Promise<SkillProgress> {
  const framework = await created<{ id: string }>(request, roles.admin, "/skill-progress/frameworks", {
    code: "TPS",
    title: FRAMEWORK,
    status: "active",
  });
  const skill = await created<{ id: string }>(request, roles.admin, "/skill-progress/skills", {
    framework_id: framework.id,
    code: "CM",
    title: SKILL,
    category: "Practice",
    level_scale: {
      type: "discrete_stages",
      levels: [
        { key: "novice", label: "Novice", rank: 1 },
        { key: "proficient", label: LEVEL, rank: 2 },
      ],
    },
  });
  const rubric = await created<{ id: string }>(request, roles.admin, "/skill-progress/rubrics", {
    skill_id: skill.id,
    title: "Classroom observation",
    criteria: [{ key: "planning", title: "Planning", max_points: 10 }],
  });
  const assessment = await created<{ id: string }>(request, roles.admin, "/skill-progress/assessments", {
    learner_id: roles.trainee.id,
    evaluator_id: roles.mentor.id,
    skill_id: skill.id,
    rubric_id: rubric.id,
    criterion_scores: [{ criterion_key: "planning", points: 8 }],
    overall_score: 8,
    level_achieved: "proficient",
    feedback: "Clear routines and calm transitions.",
  });
  return { framework, skill, rubric, assessment };
}

export type { OrganisationAdmin };
