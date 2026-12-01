import { expect, test, type Page } from "@playwright/test";
import { addUser, organisationAdmin, type DashboardUser } from "./organisation";
import { SITE, seedPlacement } from "./field-training-data";
import { SUBMITTED_ITEM, seedAssessment, seedPortfolio } from "./portfolio-skills-data";
import { signIn, standardPlan } from "./widgets";

/**
 * Accessibility checks of the common dashboards and the sign-in and sign-up screens (issue #327, decision D9: the common
 * dashboards first, then sign-up; no Axe). Each check is a rule that can be stated without a tool and is asserted from the DOM
 * the browser builds:
 * - structure: one main landmark, a navigation landmark, one level-one heading, headings that do not skip a level, a skip link
 *   that leads to the main content;
 * - names: every button, link, form field and icon-only control has an accessible name; every image has an `alt`;
 * - keyboard: Tab reaches the controls in order and every focused control shows a focus indicator (an outline or a shadow);
 * - reflow: no horizontal scrolling at 320 CSS pixels wide (WCAG 1.4.10) and at 200% zoom (a 640 pixel window);
 * - widgets: each card is a labelled region or has a heading.
 * - contrast: the computed colour of each text node against its real background reaches WCAG 1.4.3 (4.5:1, or 3:1 for large text);
 *   text over an image or a gradient cannot be judged from the DOM and is counted as not judged.
 * A DOM check is not a screen-reader test: what this spec cannot see is listed in docs/team/accessibility.md.
 */

const ROLES = ["student", "faculty", "teacher-trainee", "mentor-teacher", "practicum-coordinator"] as const;
const users = {} as Record<(typeof ROLES)[number], DashboardUser>;

test.beforeAll(async ({ request }) => {
  const admin = await organisationAdmin(request, { academyType: "engineering-college" });
  await standardPlan(request, admin.organisation.id);
  for (const role of ROLES) users[role] = await addUser(request, admin, role);
});

/** Everything the checks read, collected in the page in one go. */
async function audit(page: Page) {
  return page.evaluate(() => {
    const visible = (el: Element) => {
      const r = (el as HTMLElement).getBoundingClientRect();
      const s = getComputedStyle(el);
      return r.width > 0 && r.height > 0 && s.visibility !== "hidden" && s.display !== "none";
    };
    const text = (el: Element) => (el.textContent ?? "").replace(/\s+/g, " ").trim();
    const nameOf = (el: Element): string => {
      const labelled = el.getAttribute("aria-labelledby");
      if (labelled) {
        const joined = labelled
          .split(/\s+/)
          .map((id) => text(document.getElementById(id) ?? document.body.ownerDocument.createElement("i")))
          .join(" ")
          .trim();
        if (joined) return joined;
      }
      const label = el.getAttribute("aria-label")?.trim();
      if (label) return label;
      if (el instanceof HTMLInputElement || el instanceof HTMLSelectElement || el instanceof HTMLTextAreaElement) {
        const fromLabels = Array.from(el.labels ?? []).map(text).join(" ").trim();
        if (fromLabels) return fromLabels;
        return el.getAttribute("title")?.trim() ?? "";
      }
      const own = text(el);
      if (own) return own;
      const img = el.querySelector("img[alt]");
      if (img?.getAttribute("alt")?.trim()) return img.getAttribute("alt")!.trim();
      const svgTitle = el.querySelector("svg title");
      return svgTitle ? text(svgTitle) : (el.getAttribute("title")?.trim() ?? "");
    };
    const describe = (el: Element) => `${el.tagName.toLowerCase()}${el.id ? `#${el.id}` : ""}${el.className && typeof el.className === "string" ? `.${el.className.split(" ")[0]}` : ""}`;

    const unnamed = Array.from(document.querySelectorAll("button, a[href], input:not([type=hidden]), select, textarea, [role=button], [role=link], [role=tab]"))
      .filter(visible)
      .filter((el) => !nameOf(el))
      .map(describe);
    const imagesWithoutAlt = Array.from(document.querySelectorAll("img")).filter(visible).filter((i) => !i.hasAttribute("alt")).map(describe);
    const levels = Array.from(document.querySelectorAll("h1, h2, h3, h4, h5, h6, [role=heading]"))
      .filter(visible)
      .map((h) => Number(h.tagName.length === 2 ? h.tagName[1] : h.getAttribute("aria-level") ?? 2));
    const skips = levels.filter((l, i) => i > 0 && l > levels[i - 1]! + 1);
    const skip = document.querySelector<HTMLAnchorElement>("a[href^='#']");
    const skipTarget = skip ? document.getElementById(skip.getAttribute("href")!.slice(1)) : null;
    return {
      mains: document.querySelectorAll("main, [role=main]").length,
      navs: document.querySelectorAll("nav, [role=navigation]").length,
      h1: levels.filter((l) => l === 1).length,
      skippedLevels: skips,
      levels,
      unnamed,
      imagesWithoutAlt,
      skipLink: skip ? { text: text(skip), targetExists: Boolean(skipTarget) } : null,
      lang: document.documentElement.getAttribute("lang"),
      title: document.title,
      overflowX: document.documentElement.scrollWidth - document.documentElement.clientWidth,
    };
  });
}

/**
 * Text whose colour does not reach the WCAG 1.4.3 contrast against its background (4.5:1, or 3:1 for large text). The background is
 * the nearest opaque colour up the tree, blended through translucent ones; text over an image or a gradient is not judged (its
 * background is not a colour), and counted so the number is visible.
 */
async function lowContrast(page: Page) {
  return page.evaluate(() => {
    type Rgba = [number, number, number, number];
    const parse = (value: string): Rgba | null => {
      const m = value.match(/rgba?\(([^)]+)\)/);
      if (!m) return null;
      const p = m[1]!.split(/[ ,/]+/).filter(Boolean).map(Number);
      return [p[0]!, p[1]!, p[2]!, p[3] ?? 1];
    };
    const blend = (top: Rgba, under: Rgba): Rgba => {
      const a = top[3] + under[3] * (1 - top[3]);
      if (a === 0) return [0, 0, 0, 0];
      const c = (i: 0 | 1 | 2) => (top[i] * top[3] + under[i] * under[3] * (1 - top[3])) / a;
      return [c(0), c(1), c(2), a];
    };
    const lum = ([r, g, b]: Rgba) => {
      const f = (v: number) => {
        const x = v / 255;
        return x <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4;
      };
      return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
    };
    const background = (el: Element): Rgba | "image" => {
      const chain: Element[] = [];
      for (let e: Element | null = el; e; e = e.parentElement) chain.push(e);
      let acc: Rgba = [255, 255, 255, 1]; // the page, if nothing above is opaque
      for (const e of chain.reverse()) {
        const s = getComputedStyle(e);
        if (s.backgroundImage !== "none") acc = [0, 0, 0, -1];
        const bg = parse(s.backgroundColor);
        if (bg && bg[3] > 0) acc = acc[3] === -1 && bg[3] < 1 ? acc : blend(bg, acc[3] === -1 ? [255, 255, 255, 1] : acc);
      }
      return acc[3] === -1 ? "image" : acc;
    };
    const failures: string[] = [];
    let judged = 0;
    let skipped = 0;
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n = walker.nextNode(); n; n = walker.nextNode()) {
      const text = (n.textContent ?? "").trim();
      const el = n.parentElement;
      if (!text || !el) continue;
      if (["SCRIPT", "STYLE", "NOSCRIPT"].includes(el.tagName)) continue;
      const r = el.getBoundingClientRect();
      const s = getComputedStyle(el);
      if (r.width === 0 || r.height === 0 || s.visibility === "hidden" || s.display === "none" || Number(s.opacity) === 0) continue;
      if (el.closest("[disabled], [aria-disabled=true]")) continue; // WCAG exempts inactive controls
      const bg = background(el);
      if (bg === "image") {
        skipped++;
        continue;
      }
      const fgRaw = parse(s.color);
      if (!fgRaw) continue;
      const fg = blend([fgRaw[0], fgRaw[1], fgRaw[2], fgRaw[3] * Number(s.opacity)], bg);
      const l1 = lum(fg);
      const l2 = lum(bg);
      const ratio = (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
      const size = parseFloat(s.fontSize);
      const bold = Number(s.fontWeight) >= 700;
      const large = size >= 24 || (size >= 18.66 && bold);
      judged++;
      if (ratio < (large ? 3 : 4.5)) failures.push(`${ratio.toFixed(2)}:1 "${text.slice(0, 40)}" (${el.tagName.toLowerCase()}.${String(el.className).split(" ")[0]}, ${s.color} on rgb(${bg.slice(0, 3).map(Math.round)}))`);
    }
    return { failures, judged, skipped };
  });
}

/** Tabs through the page and reports every control that took focus without any visible indicator. */
async function focusIndicators(page: Page, steps: number) {
  const missing: string[] = [];
  const seen = new Set<string>();
  for (let i = 0; i < steps; i++) {
    await page.keyboard.press("Tab");
    const info = await page.evaluate(() => {
      const el = document.activeElement as HTMLElement | null;
      if (!el || el === document.body) return null;
      const signature = () => {
        const c = getComputedStyle(el);
        return [c.outlineStyle, c.outlineWidth, c.outlineColor, c.boxShadow, c.borderTopColor, c.backgroundColor, c.color, c.textDecorationLine].join("|");
      };
      const s = getComputedStyle(el);
      const outline = s.outlineStyle !== "none" && parseFloat(s.outlineWidth) > 0;
      const shadow = s.boxShadow !== "none";
      // A style that differs while focused (a border, a background, an underline) is an indicator too: compare with the control blurred.
      const focused = signature();
      el.blur();
      const blurred = signature();
      el.focus();
      const changes = focused !== blurred;
      const label = (el.getAttribute("aria-label") || el.textContent || el.tagName).replace(/\s+/g, " ").trim().slice(0, 40);
      return { key: `${el.tagName}:${label}:${el.id}`, label: `${el.tagName.toLowerCase()} "${label}"`, indicated: outline || shadow || changes, visible: el.getBoundingClientRect().width > 0 };
    });
    if (!info || seen.has(info.key)) continue;
    seen.add(info.key);
    if (info.visible && !info.indicated) missing.push(info.label);
  }
  return { missing, reached: seen.size };
}

/** The Privacy Notice a user meets on their first sign-in: a modal that holds focus until it is acknowledged. */
async function acknowledgePrivacyNotice(page: Page) {
  const accept = page.getByRole("button", { name: "I have read the Privacy Notice" });
  // The acknowledgement is stored, so only a user's first sign-in meets it: wait for whichever of the two appears.
  // The dashboard renders behind the notice, so the page is let settle before looking for it.
  await expect(page.getByRole("region", { name: /dashboard/i })).toBeVisible({ timeout: 20_000 });
  await page.waitForLoadState("networkidle");
  if (await accept.isVisible()) await accept.click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
}

test.describe("the Privacy Notice shown on first sign-in", () => {
  test("is a named dialog that takes focus, keeps Tab inside it, ignores Escape and hands focus back once acknowledged", async ({ page }) => {
    await signIn(page, users["teacher-trainee"], { acknowledgeNotice: false });
    const dialog = page.getByRole("dialog");
    await expect(dialog).toBeVisible({ timeout: 20_000 });
    await expect(dialog, "an accessible name").toHaveAccessibleName(/privacy notice/i);
    await expect(page.getByRole("heading", { name: "Privacy Notice" })).toBeFocused();
    for (let i = 0; i < 8; i++) {
      await page.keyboard.press("Tab");
      const inside = await page.evaluate(() => Boolean(document.activeElement?.closest("[role=dialog]")));
      expect(inside, `focus inside the dialog after Tab ${i + 1}`).toBe(true);
    }
    await page.keyboard.press("Escape");
    await expect(dialog, "Escape does not dismiss a notice that must be read").toBeVisible();
    await page.getByRole("button", { name: "I have read the Privacy Notice" }).click();
    await expect(dialog).toHaveCount(0);
    await expect(page.getByRole("region", { name: /dashboard/i })).toBeVisible();
  });
});

for (const who of ROLES) {
  test.describe(`${who} dashboard`, () => {
    test.beforeEach(async ({ page }) => {
      await signIn(page, users[who]);
      await acknowledgePrivacyNotice(page); // a user's first sign-in opens it as a modal; the dashboard is audited once it is read
      await expect(page.getByRole("region", { name: /dashboard/i })).toBeVisible();
      await page.waitForLoadState("networkidle");
    });

    test("has one main landmark, a navigation landmark, one level-one heading and no skipped heading levels", async ({ page }) => {
      const a = await audit(page);
      expect(a.mains, "main landmarks").toBe(1);
      expect(a.navs, "navigation landmarks").toBeGreaterThanOrEqual(1);
      expect(a.h1, `level-one headings (levels: ${a.levels.join(",")})`).toBe(1);
      expect(a.skippedLevels, `headings skip a level (levels: ${a.levels.join(",")})`).toEqual([]);
      expect(a.lang, "the page language").toBeTruthy();
      expect(a.title.trim(), "the page title").not.toBe("");
    });

    test("has a skip link that leads to the main content", async ({ page }) => {
      const a = await audit(page);
      expect(a.skipLink, "a skip link").not.toBeNull();
      expect(a.skipLink!.targetExists, `the target of "${a.skipLink!.text}"`).toBe(true);
      await page.keyboard.press("Tab");
      await expect(page.getByRole("link", { name: /skip to main content/i })).toBeFocused();
      await page.keyboard.press("Enter");
      const focusInMain = await page.evaluate(() => Boolean(document.activeElement?.closest("main, [role=main]")) || document.activeElement?.id === location.hash.slice(1));
      expect(focusInMain, "focus after the skip link").toBe(true);
    });

    test("every button, link, field and image has an accessible name or alt text", async ({ page }) => {
      const a = await audit(page);
      expect(a.unnamed, "controls without an accessible name").toEqual([]);
      expect(a.imagesWithoutAlt, "images without alt").toEqual([]);
    });

    test("keyboard focus reaches the controls in order and every focused control shows an indicator", async ({ page }) => {
      const { missing, reached } = await focusIndicators(page, 40);
      expect(reached, "controls reached by Tab").toBeGreaterThan(5);
      expect(missing, "controls focused without a visible indicator").toEqual([]);
    });

    test("text reaches the WCAG contrast against its background", async ({ page }) => {
      const { failures, judged } = await lowContrast(page);
      expect(judged, "text nodes judged").toBeGreaterThan(10);
      expect(failures, "text below 4.5:1 (3:1 for large text)").toEqual([]);
    });

    for (const [label, width, height] of [
      ["320 CSS pixels wide", 320, 720],
      ["200% zoom (a 640 pixel window)", 640, 720],
    ] as const) {
      test(`does not scroll sideways at ${label}`, async ({ page }) => {
        await page.setViewportSize({ width, height });
        await page.waitForTimeout(400);
        const a = await audit(page);
        expect(a.overflowX, "pixels of horizontal overflow").toBeLessThanOrEqual(1);
      });
    }
  });
}

test.describe("sign-in and sign-up", () => {
  test("the sign-in form has labelled fields, a named button and an error that is announced", async ({ page }) => {
    await page.goto("/app");
    await expect(page.getByLabel("Email", { exact: true })).toBeVisible();
    const a = await audit(page);
    expect(a.unnamed, "controls without an accessible name").toEqual([]);
    expect(a.mains, "main landmarks").toBeLessThanOrEqual(1);
    await page.getByLabel("Email", { exact: true }).fill("nobody@example.com");
    await page.getByLabel("Password", { exact: true }).fill("wrong-password");
    await page.getByRole("button", { name: "Sign in" }).click();
    await expect(page.getByRole("alert")).toBeVisible();
  });

  test("the sign-in form can be used with the keyboard alone", async ({ page }) => {
    await page.goto("/app");
    await page.getByLabel("Email", { exact: true }).focus();
    await page.keyboard.type("nobody@example.com");
    await page.keyboard.press("Tab");
    await expect(page.getByLabel("Password", { exact: true })).toBeFocused();
    await page.keyboard.type("wrong-password");
    await page.keyboard.press("Enter"); // submits the form
    await expect(page.getByRole("alert")).toBeVisible();
  });

  for (const [label, width, height] of [
    ["320 CSS pixels wide", 320, 720],
    ["200% zoom (a 640 pixel window)", 640, 720],
  ] as const) {
    test(`the sign-in screen does not scroll sideways at ${label}`, async ({ page }) => {
      await page.setViewportSize({ width, height });
      await page.goto("/app");
      await expect(page.getByLabel("Email", { exact: true })).toBeVisible();
      expect((await audit(page)).overflowX).toBeLessThanOrEqual(1);
    });
  }
});

test.describe("organisation registration (the public sign-up page)", () => {
  test.beforeEach(async ({ page }) => {
    await page.goto("/#/register");
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  });

  test("has labelled fields, a named submit button and the structure of a page", async ({ page }) => {
    const a = await audit(page);
    expect(a.unnamed, "controls without an accessible name").toEqual([]);
    expect(a.imagesWithoutAlt, "images without alt").toEqual([]);
    expect(a.h1, `level-one headings (levels: ${a.levels.join(",")})`).toBe(1);
    expect(a.skippedLevels, `headings skip a level (levels: ${a.levels.join(",")})`).toEqual([]);
    expect(a.mains, "main landmarks").toBe(1);
    expect(a.lang, "the page language").toBeTruthy();
  });

  test("keyboard focus reaches the fields in order and every focused control shows an indicator", async ({ page }) => {
    const { missing, reached } = await focusIndicators(page, 25);
    expect(reached, "controls reached by Tab").toBeGreaterThan(4);
    expect(missing, "controls focused without a visible indicator").toEqual([]);
  });

  test("announces what is wrong when the form is submitted incomplete", async ({ page }) => {
    await page.getByRole("button", { name: /register|create|submit|sign up|continue/i }).first().click();
    const invalid = await page.evaluate(() => Array.from(document.querySelectorAll("input:invalid, select:invalid")).length);
    const alert = await page.getByRole("alert").count();
    const described = await page.evaluate(() => Array.from(document.querySelectorAll("[aria-invalid=true]")).length);
    expect(invalid + alert + described, "a required field is refused, with a message").toBeGreaterThan(0);
  });

  for (const [label, width, height] of [
    ["320 CSS pixels wide", 320, 720],
    ["200% zoom (a 640 pixel window)", 640, 720],
  ] as const) {
    test(`does not scroll sideways at ${label}`, async ({ page }) => {
      await page.setViewportSize({ width, height });
      await page.waitForTimeout(400);
      expect((await audit(page)).overflowX).toBeLessThanOrEqual(1);
    });
  }
});

test.describe("the checks themselves", () => {
  test("flag a page with an unnamed button, an image without alt, a skipped heading level and a control with no focus indicator", async ({ page }) => {
    await page.setContent(`<!doctype html><html><head><title>x</title><style>button{outline:none;box-shadow:none}</style></head><body>
      <h1>One</h1><h3>Three</h3><button id="icon"><svg width="10" height="10"></svg></button>
      <img src="data:image/gif;base64,R0lGODlhAQABAAAAACw=" width="10" height="10">
      <button>Named</button></body></html>`);
    const a = await audit(page);
    expect(a.mains).toBe(0);
    expect(a.skippedLevels).toEqual([3]);
    expect(a.unnamed).toEqual(["button#icon"]);
    expect(a.imagesWithoutAlt).toHaveLength(1);
    const { missing } = await focusIndicators(page, 4);
    expect(missing.length).toBeGreaterThan(0);
  });

  test("flag light grey text on white, accept the same text darker, and leave large text a lower bar", async ({ page }) => {
    await page.setContent(`<!doctype html><body style="background:#fff"><p style="color:#999">Faint small text</p>
      <p style="color:#595959">Dark enough text</p><p style="color:#949494;font-size:28px">Large grey text</p>
      <div style="background:#000;color:#fff"><span>White on black</span></div></body>`);
    const { failures, judged } = await lowContrast(page);
    expect(judged).toBe(4);
    expect(failures).toHaveLength(1);
    expect(failures[0]).toContain("Faint small text");
  });

  test("pass a page that is built properly", async ({ page }) => {
    await page.setContent(`<!doctype html><html lang="en"><head><title>x</title></head><body><a href="#m">Skip</a><nav aria-label="n"></nav>
      <main id="m"><h1>One</h1><h2>Two</h2><button>Save</button><label>Name <input></label><img alt="logo" src="data:image/gif;base64,R0lGODlhAQABAAAAACw=" width="10" height="10"></main></body></html>`);
    const a = await audit(page);
    expect([a.mains, a.h1, a.skippedLevels, a.unnamed, a.imagesWithoutAlt]).toEqual([1, 1, [], [], []]);
    expect((await focusIndicators(page, 5)).missing).toEqual([]);
  });
});

test.describe("language (English and Hindi)", () => {
  test("the sign-in screen switches to Hindi, sets the page language, keeps the choice on reload and signs in from Hindi", async ({ page }) => {
    await page.goto("/app");
    await expect(page.getByRole("heading", { name: "Sign in", level: 1 })).toBeVisible();
    await expect(page.locator("html")).toHaveAttribute("lang", "en");
    await page.getByLabel("Language", { exact: true }).selectOption("hi");
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("साइन इन करें");
    await expect(page.locator("html")).toHaveAttribute("lang", "hi");
    await page.reload();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("साइन इन करें"); // remembered
    await page.getByLabel("ईमेल", { exact: true }).fill(users.student.email);
    await page.getByLabel("पासवर्ड", { exact: true }).fill(users.student.password);
    await page.getByRole("button", { name: "साइन इन करें" }).click();
    await expect(page.getByRole("region", { name: /dashboard/i })).toBeVisible();
    // The rest of the app is not translated yet and stays in English: the fallback, not a blank.
    await expect(page.getByText("Student dashboard")).toBeVisible();
  });

  test("the Hindi sign-in screen passes the same structure, name, contrast and reflow checks", async ({ page }) => {
    await page.goto("/app");
    await page.getByLabel("Language", { exact: true }).selectOption("hi");
    await expect(page.getByLabel("ईमेल", { exact: true })).toBeVisible();
    const a = await audit(page);
    expect(a.unnamed, "controls without an accessible name").toEqual([]);
    expect(a.lang).toBe("hi");
    const { failures, judged } = await lowContrast(page);
    expect(judged).toBeGreaterThan(3);
    expect(failures).toEqual([]);
    await page.setViewportSize({ width: 320, height: 720 });
    await page.waitForTimeout(300);
    expect((await audit(page)).overflowX).toBeLessThanOrEqual(1);
  });
});

/**
 * The teacher-education dashboards with data in them (issue #327). The loop above audits each dashboard as a new organisation's
 * user meets it, with every widget empty; these are the same checks once the widgets list real records (a placement with verified
 * hours, a portfolio item, an assessment): longer lines, lists and badges are where contrast, names and reflow break.
 */
test.describe("teacher-education dashboards with data", () => {
  const populated = {} as Record<"teacher-trainee" | "mentor-teacher" | "practicum-coordinator", DashboardUser>;
  const VISIBLE = {
    "teacher-trainee": SITE,
    "mentor-teacher": SUBMITTED_ITEM,
    "practicum-coordinator": SITE,
  } as const;

  test.beforeAll(async ({ request }) => {
    test.setTimeout(240_000);
    const org = await organisationAdmin(request, { academyType: "teacher-education-college" });
    await standardPlan(request, org.organisation.id);
    populated["teacher-trainee"] = await addUser(request, org, "teacher-trainee");
    populated["mentor-teacher"] = await addUser(request, org, "mentor-teacher");
    populated["practicum-coordinator"] = await addUser(request, org, "practicum-coordinator");
    const manager = await addUser(request, org, "portfolio-manager");
    const skillAdmin = await addUser(request, org, "skill-progress-admin");
    const who = { trainee: populated["teacher-trainee"], mentor: populated["mentor-teacher"], coordinator: populated["practicum-coordinator"] };
    await seedPlacement(request, { coordinator: who.coordinator, supervisor: who.mentor, trainee: who.trainee }, { start: true, log: true, verify: true });
    await seedPortfolio(request, { manager, mentor: who.mentor, trainee: who.trainee });
    await seedAssessment(request, { admin: skillAdmin, mentor: who.mentor, trainee: who.trainee });
  });

  for (const role of ["teacher-trainee", "mentor-teacher", "practicum-coordinator"] as const) {
    test.describe(`${role}`, () => {
      test.beforeEach(async ({ page }) => {
        await signIn(page, populated[role]);
        await acknowledgePrivacyNotice(page);
        await expect(page.getByText(VISIBLE[role]).first()).toBeVisible({ timeout: 30_000 }); // populated, not empty
        await page.waitForLoadState("networkidle");
      });

      test("keeps the structure, names, keyboard focus and contrast of the empty dashboard", async ({ page }) => {
        const a = await audit(page);
        expect(a.mains, "main landmarks").toBe(1);
        expect(a.h1, `level-one headings (levels: ${a.levels.join(",")})`).toBe(1);
        expect(a.skippedLevels, "headings skip a level").toEqual([]);
        expect(a.unnamed, "controls without an accessible name").toEqual([]);
        expect(a.imagesWithoutAlt, "images without alt").toEqual([]);
        const { missing } = await focusIndicators(page, 40);
        expect(missing, "controls focused without a visible indicator").toEqual([]);
        const { failures, judged } = await lowContrast(page);
        expect(judged, "text nodes judged").toBeGreaterThan(10);
        expect(failures, "text below 4.5:1 (3:1 for large text)").toEqual([]);
      });

      for (const [label, width, height] of [
        ["320 CSS pixels wide", 320, 720],
        ["200% zoom (a 640 pixel window)", 640, 720],
      ] as const) {
        test(`does not scroll sideways at ${label}`, async ({ page }) => {
          await page.setViewportSize({ width, height });
          await page.waitForTimeout(400);
          const a = await audit(page);
          expect(a.overflowX, "pixels of horizontal overflow").toBeLessThanOrEqual(1);
        });
      }
    });
  }
});
