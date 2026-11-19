import { expect, openDemoProject, test } from "./fixtures";

/**
 * Roll-ups (W-REP-012, phase 38): the Activity Report is the first card in the
 * Studio, and a weekly is *generated* from the approved activity reports in a
 * chosen scope — the dialog says live what it would be built from, and the editor's
 * facts panel lists the source reports with links.
 */
test("the Activity Report is the first card and a weekly is generated over a scope", async ({ app }) => {
  const projectId = await openDemoProject(app);
  await app.goto(`/projects/${projectId}/reporting/reports`);

  // Card order is the server's: what the field files first, then the roll-ups.
  const cards = app.getByRole("button", { name: /Activity Report|Weekly Report|Monthly Narrative Report/ });
  await expect(cards.first()).toContainText("Activity Report");
  await expect(app.getByText("Roll-up").first()).toBeVisible();

  // Pick the weekly card and open the generate dialog.
  await app.getByRole("button", { name: /^Weekly Report/ }).click();
  await app.getByRole("button", { name: /generate weekly report/i }).click();
  await expect(app.getByRole("dialog")).toContainText("Generate Weekly Report");

  // The scope block offers the four geographies plus an officer; the preview line
  // says what the current scope holds before anything is created.
  await expect(app.getByLabel("Scope")).toBeVisible();
  await expect(app.getByText(/approved activity report/i).first()).toBeVisible({ timeout: 15_000 });
  await app.getByLabel("Scope").click();
  await app.getByRole("option", { name: "Chosen communities" }).click();
  const firstCommunity = app.getByRole("dialog").getByRole("checkbox").first();
  await firstCommunity.click();
  await expect(app.getByText(/approved activity report/i).first()).toBeVisible({ timeout: 15_000 });

  await app.getByRole("button", { name: /^generate report$/i }).click();
  await app.waitForURL(/\/reporting\/reports\/weekly\/[0-9a-f-]+/);

  // The editor names the scope and the facts panel lists the source reports.
  await expect(app.getByText("Source activity reports")).toBeVisible({ timeout: 30_000 });
  await expect(app.getByText("Coverage")).toBeVisible();
  await expect(app.getByRole("heading", { name: "Activity reports rolled up" })).toBeVisible();
});
