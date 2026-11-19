import { expect, openDemoProject, test } from "./fixtures";

/**
 * Flows 8–11 — the surfaces where the review gate and the PII gate are the product.
 *
 *   * the campaign dashboard reads **approved** tallies only (REP-07 / §7.5);
 *   * an approved weekly report reaches the official pool and exports as a PDF;
 *   * a payment sheet masks account numbers for a role that lacks `manage_payments`
 *     — and the masking is the API's decision, not a CSS class over real digits
 *     (W-REP-006).
 *
 * The demo instance is seeded with all three, which is the point: these assert what
 * a freshly-installed instance shows a manager on day one.
 */
test("campaign dashboard shows approved tally actuals against the plan", async ({ app }) => {
  const projectId = await openDemoProject(app);
  await app.goto(`/projects/${projectId}/campaign`);

  // Seeded tallies are materialized from approved submissions, so real coverage
  // figures must be on screen — an empty table here would mean the review gate ate
  // them, and a table of unapproved ones would be far worse.
  await expect(app.getByText("Coverage")).toBeVisible();
  await expect(app.getByText(/no approved tally yet/i)).toHaveCount(0);
  await expect(app.getByText(/^\d+(\.\d+)?%$/).first()).toBeVisible();

  // Plan vs actual is where those approved actuals meet the DIP day targets.
  await app.getByRole("tab", { name: /plan vs actual/i }).click();
  await expect(app.getByText("Planned").first()).toBeVisible();
  await expect(app.getByText("Variance").first()).toBeVisible();
});

test("the tally report consolidates approved tallies and offers the paper-shaped Excel", async ({ app }) => {
  const projectId = await openDemoProject(app);
  await app.goto(`/projects/${projectId}/reporting/campaign`);
  await app.getByRole("tab", { name: /tally report/i }).click();

  // The scope line counts approved tallies only (§7.5) and the paper's blocks render.
  await expect(app.getByTestId("tally-report-scope")).toContainText(/approved tall/);
  await expect(app.getByText("Households visited")).toBeVisible();
  await expect(app.getByText("Revisit strategy")).toBeVisible();
  await expect(app.getByText("Vaccine accountability")).toBeVisible();

  // The Excel goes through the authenticated download (never an <a href>, W-SYS-001).
  const download = app.waitForEvent("download");
  await app.getByRole("button", { name: /export excel/i }).click();
  const file = await download;
  expect(file.suggestedFilename()).toMatch(/^tally-report-.*\.xlsx$/);
});

test("an approved weekly report is in the official pool and exports as a PDF", async ({ app }) => {
  await app.goto("/reports");
  await app.getByRole("tab", { name: /official pool/i }).click();

  // The pool is approved-only by default (§7.5) and the seeded weekly is in it.
  await expect(app.getByText("Approved", { exact: true }).first()).toBeVisible();
  // Scope to the table: "Weekly Report" is also a summary chip above it.
  await app.locator("table").getByText("Weekly Report").first().click();
  await app.waitForURL(/\/reports\/weekly\/[0-9a-f-]+/);
  await expect(app.getByText(/figures|facts/i).first()).toBeVisible();

  // The PDF is approved-only (§7.5) — download it and check it is really a PDF.
  // Since phase 36 the export is a menu (Word / PDF, plus the enhanced variants).
  await app.getByRole("button", { name: /export/i }).first().click();
  const download = app.waitForEvent("download", { timeout: 30_000 });
  await app.getByRole("menuitem", { name: /^PDF$/ }).click();
  const file = await download;
  expect(file.suggestedFilename()).toMatch(/\.pdf$/i);
});

test("a payment sheet masks financial PII for a role without manage_payments", async ({ app, browser }) => {
  await app.goto("/payments");
  await app.getByText(/ward stakeholder dialogue|caregiver sensitization|town announcer/i).first().click();
  await app.waitForURL(/\/payments\/[0-9a-f-]+/);

  // The demo user holds `manage_payments`, so account numbers are readable and the
  // masking banner is absent.
  await expect(app.getByText(/masked for your role/i)).toHaveCount(0);
  const sheetUrl = app.url();

  // A report author may read the sheet, but not the account numbers (W-REP-006).
  const context = await browser.newContext();
  const reader = await context.newPage();
  await signInAs(reader, "e2e.reader@commr.local", "E2eReader!2026");
  await reader.goto(sheetUrl);

  await expect(reader.getByText(/masked for your role/i)).toBeVisible();
  // Masking is the API's decision: the digits must not be in the page at all.
  await expect(reader.locator("body")).not.toContainText(/\b\d{10}\b/);
  await context.close();
});

async function signInAs(page: import("@playwright/test").Page, email: string, password: string) {
  await page.goto("/login");
  await page.getByLabel(/email/i).fill(email);
  await page.getByLabel(/password/i).fill(password);
  await page.getByRole("button", { name: /sign in/i }).click();
  await expect(page.getByRole("navigation").first()).toBeVisible({ timeout: 20_000 });
}
