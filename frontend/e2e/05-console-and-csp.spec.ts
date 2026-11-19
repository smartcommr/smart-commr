import { expect, test } from "@playwright/test";

import { signIn } from "./fixtures";

/**
 * The browser's own complaints, treated as test failures.
 *
 * This spec exists because of what the first e2e run turned up: the SPA shell's
 * theme guard was being **blocked by our own Content-Security-Policy** in every
 * production build, and nothing noticed — Vite's dev server does not send Django's
 * headers, so the flash-of-light only happened where nobody was looking. A CSP
 * violation is a security control either doing its job or misconfigured; both are
 * worth a red test rather than a line in a console nobody reads.
 */
const IGNORABLE = [
  /Failed to load resource: the server responded with a status of 401/, // expected: the pre-login probe
  /Failed to load resource: the server responded with a status of 403/, // expected: permission-gated probes
];

test("the app boots with no CSP violations and no console errors", async ({ page }) => {
  const errors: string[] = [];
  page.on("console", (message) => {
    if (message.type() !== "error") return;
    const text = message.text();
    if (!IGNORABLE.some((pattern) => pattern.test(text))) errors.push(text);
  });
  page.on("pageerror", (error) => errors.push(`pageerror: ${error.message}`));

  await signIn(page);
  await page.goto("/projects");
  await expect(page.getByRole("heading", { name: /projects/i }).first()).toBeVisible();
  await page.goto("/reports");
  await page.goto("/settings/integrations");

  expect(errors, `Unexpected browser console errors:\n${errors.join("\n")}`).toEqual([]);
});

test("the theme guard runs — it is allowed by hash, not blocked", async ({ page }) => {
  // The guard is what keeps a dark-theme instance from flashing white on load; if
  // the CSP blocks it the class is never applied before the bundle mounts.
  await page.addInitScript(() => window.localStorage.setItem("smartcommr-theme", "dark"));
  await page.goto("/login");

  await expect(page.locator("html")).toHaveClass(/dark/);
});
