import { type Page } from "@playwright/test";

/**
 * The Privacy Notice an organisation user meets on their first sign-in (apps/frontend/src/privacy/PrivacyNoticeDialog.tsx, #762):
 * a modal whose backdrop covers the dashboard and intercepts every click until "I have read the Privacy Notice" is pressed. The
 * acknowledgement is stored, so only a user's first sign-in sees it. A journey that signs in and then clicks must read it first;
 * the dashboard renders behind the dialog, so the page is let settle before looking for it.
 */
export async function acknowledgePrivacyNotice(page: Page): Promise<void> {
  await page.waitForLoadState("networkidle", { timeout: 8_000 }).catch(() => undefined);
  const accept = page.getByRole("button", { name: "I have read the Privacy Notice" });
  if (await accept.isVisible()) {
    await accept.click();
    await page.getByRole("dialog").waitFor({ state: "detached", timeout: 10_000 });
  }
}
