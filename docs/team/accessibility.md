# Accessibility checks: what is tested, what is not

Issue #327 asks for WCAG 2.1 AA on the common dashboards and the sign-in and sign-up flow. This page lists what the automated
checks in `tests/e2e/dashboards/accessibility.spec.ts` assert, and what they cannot see. Passing them is not a claim of full
WCAG conformance.

## Automated checks (Playwright, asserted from the DOM the browser builds)

Run on the dashboards of five roles: `student`, `faculty`, `teacher-trainee`, `mentor-teacher`, `practicum-coordinator`.

| Rule | WCAG | How it is checked |
|---|---|---|
| One main landmark, a navigation landmark, one level-one heading, no skipped heading level, page language and title | 1.3.1, 2.4.2, 3.1.1 | landmark and heading counts |
| A skip link that is the first Tab stop and moves focus into the main content | 2.4.1 | Tab, Enter, active element |
| Every button, link, field and image has an accessible name or alt text | 1.1.1, 4.1.2 | accessible-name computation |
| Tab reaches the controls and each focused control shows an indicator | 2.1.1, 2.4.7 | Tab loop, outline or shadow |
| Text contrast 4.5:1 (3:1 for large text) | 1.4.3 | computed colours; text over images or gradients is not judged |
| No horizontal scrolling at 320 CSS pixels and at a 640 pixel window (200% zoom) | 1.4.10 | scroll width |
| The Privacy Notice shown on first sign-in is a named dialog, takes focus, keeps Tab inside, ignores Escape | 2.1.2, 4.1.2 | Tab loop inside the dialog |
| Sign-in and organisation sign-up: labelled fields, announced errors, keyboard-only use, reflow | 3.3.1, 3.3.2 | as above |
| The Hindi sign-in screen passes the structure, name, contrast and reflow checks | 3.1.1 | as above |

The teacher-trainee, mentor-teacher and practicum-coordinator dashboards are audited twice: empty, as a new organisation's user meets them, and
populated (a placement with verified hours, a portfolio item, an assessment) for structure, names, keyboard focus, contrast and the two reflow widths.

The dashboards are audited after the Privacy Notice is acknowledged. A user meets it on their first sign-in only, and while it is
open it correctly holds keyboard focus, so a keyboard check taken behind it would test the dialog, not the dashboard.

The checks are tested themselves ("the checks themselves" in the spec): a page with a known defect is flagged and a sound page passes.

## Not covered by these checks

- Screen-reader behaviour (NVDA, JAWS, VoiceOver, TalkBack): reading order, live-region announcements, widget semantics.
  No screen-reader test has been run.
- Text over images and gradients (contrast cannot be judged from the DOM).
- Dashboards other than the five above, and states the checks do not reach: populated student and faculty dashboards, the error and
  permission-denied states of individual widgets (their texts are unit-tested, not audited here), dialogs other than the Privacy Notice.
- Pointer target size (2.5.8), motion and animation, text spacing (1.4.12), and colour as the only means of conveying information.
- Hindi: the interface strings are present, but no native Hindi reviewer has checked them. Hindi must not be called complete
  until they have.
- The live site: these checks run against a locally started stack, not the deployed application.

## Pending, and not decided yet

| Item | Status |
|---|---|
| Screen-reader testing (NVDA, JAWS, VoiceOver, TalkBack) | Pending. The DOM assertions above are not equivalent to a test with a screen reader, and no screen-reader session has been run. |
| Native Hindi review of the interface strings | Pending. English and Hindi are the supported languages; Hindi is not to be called complete until a native reviewer has checked it. |
| A regional language beyond Hindi | Deferred by decision of 1 Dec 2026. Hindi stays the only non-English language: no further language, no empty dictionary in the language switcher, and the localisation code stays in `apps/frontend/src/i18n` (not moved to `packages/ui-kit`). Whether and which regional language to add is a future product decision, to be made after native-language review exists. |
| Live-site checks of each role | Pending. These checks ran against a locally started stack. |
