import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

import { openCommunityTool, openDemoProject, openFirstDemoCommunity, signIn } from "./fixtures";

/**
 * WCAG 2.1 AA on the capture and review screens (W-NFR-004).
 *
 * axe cannot certify accessibility — no automated tool can — but it does catch the
 * defects that are *machine-detectable*, which is exactly the class that survives
 * code review: an unlabelled control, a colour pair below 4.5:1, a table whose
 * headers are not associated with its cells. Those are the ones a screen-reader user
 * hits first, and the ones nobody notices sighted.
 *
 * The suite fails on `serious` and `critical` findings. `moderate` and `minor` are
 * reported in the run output so they are visible without blocking a release on, say,
 * a decorative landmark quibble.
 */
const TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"];
const BLOCKING = new Set(["serious", "critical"]);

async function audit(page: import("@playwright/test").Page, label: string) {
  // Let entrance animations finish first. Contrast is computed from *rendered*
  // colours, so auditing a dialog mid-fade measures half-transparent text against a
  // half-transparent backdrop and reports a violation that no user ever sees.
  await page.waitForFunction(() => document.getAnimations().every((animation) => animation.playState !== "running"), null, { timeout: 5_000 }).catch(() => {});

  const results = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  const blocking = results.violations.filter((violation) => BLOCKING.has(violation.impact ?? ""));
  const advisory = results.violations.filter((violation) => !BLOCKING.has(violation.impact ?? ""));

  if (advisory.length) {
    console.log(`· ${label}: ${advisory.length} advisory finding(s): ${advisory.map((v) => `${v.id} (${v.impact})`).join(", ")}`);
  }
  const detail = blocking
    .map((violation) => {
      const where = violation.nodes.slice(0, 3).map((node) => node.target.join(" ")).join("; ");
      return `  ✗ [${violation.impact}] ${violation.id} — ${violation.help}\n    at: ${where}\n    ${violation.helpUrl}`;
    })
    .join("\n");
  expect(blocking, `${label} has ${blocking.length} serious/critical accessibility violation(s):\n${detail}`).toEqual([]);
}

test.describe("accessibility (WCAG 2.1 AA)", () => {
  test("login", async ({ page }) => {
    await page.goto("/login");
    await audit(page, "login");
  });

  test("dashboard home", async ({ page }) => {
    await signIn(page);
    await audit(page, "dashboard home");
  });

  test("DACR framework — the doctrine page every role can reach", async ({ page }) => {
    await signIn(page);
    await page.goto("/framework");
    await expect(page.getByRole("heading", { name: /The DACR Framework/i })).toBeVisible();
    await audit(page, "framework");
  });

  test("communities list — a capture entry point", async ({ page }) => {
    await signIn(page);
    const projectId = await openDemoProject(page);
    await page.goto(`/projects/${projectId}/communities`);
    await expect(page.getByRole("button", { name: /map community/i }).first()).toBeVisible();
    await audit(page, "communities list");
  });

  test("community mapping dialog — the capture form", async ({ page }) => {
    await signIn(page);
    const projectId = await openDemoProject(page);
    await page.goto(`/projects/${projectId}/communities`);
    await page.getByRole("button", { name: /map community/i }).first().click();
    await expect(page.getByLabel(/community name/i)).toBeVisible();
    await audit(page, "community mapping dialog");
  });

  test("review console", async ({ page }) => {
    await signIn(page);
    const projectId = await openDemoProject(page);
    await page.goto(`/projects/${projectId}/review`);
    await audit(page, "review console");
  });

  test("community hub — stakeholders tab", async ({ page }) => {
    await signIn(page);
    await openFirstDemoCommunity(page);
    await openCommunityTool(page, "Mobilization", "Stakeholders");
    await audit(page, "community hub · stakeholders");
  });

  test("monitoring tracker grid", async ({ page }) => {
    await signIn(page);
    await openFirstDemoCommunity(page);
    await page.getByRole("link", { name: "Monitoring", exact: true }).click();
    await audit(page, "monitoring tracker");
  });

  test("campaign execution", async ({ page }) => {
    await signIn(page);
    const projectId = await openDemoProject(page);
    await page.goto(`/projects/${projectId}/campaign`);
    await audit(page, "campaign execution");
  });

  test("reports studio", async ({ page }) => {
    await signIn(page);
    await page.goto("/reports");
    await audit(page, "reports studio");
  });

  test("payment sheets — the financial-PII surface", async ({ page }) => {
    await signIn(page);
    await page.goto("/payments");
    await audit(page, "payment sheets");
  });
});
