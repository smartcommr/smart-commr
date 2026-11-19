import { expect, expectToast, openDemoProject, selectSeededGeo, test } from "./fixtures";

/**
 * Flow 4 — plan a DIP, add a day, submit it, approve it (MOB-13).
 *
 * The state machine is the point: a plan devices execute against must have passed
 * `draft → submitted → approved`, and only an approved plan reaches a handset
 * (W-MOB13-030). Driving it through the UI is the only check that the buttons match
 * the machine.
 */
test("plans a DIP, adds a day, submits and approves it", async ({ app }) => {
  const projectId = await openDemoProject(app);
  await app.goto(`/projects/${projectId}/dip`);

  const team = `E2E-${Date.now().toString().slice(-5)}`;
  await app.getByRole("button", { name: /new dip|create dip|add dip/i }).first().click();
  await selectSeededGeo(app);
  await app.getByLabel("Team code").fill(team);
  await app.getByRole("button", { name: /^create$|^save$|^create dip$/i }).last().click();

  // Straight into the planner for the new plan, which titles itself by round + year
  // and carries the state machine's current state as a badge.
  await app.waitForURL(/\/dip\/[0-9a-f-]+/, { timeout: 20_000 });
  await expect(app.getByRole("heading", { name: /IPD 2026/i })).toBeVisible();
  await expect(app.getByText("draft", { exact: true })).toBeVisible();

  // One day plan, through the master-detail day editor.
  await app.getByRole("button", { name: /add day/i }).click();
  await app.getByLabel("Date", { exact: true }).fill("2026-09-01");
  await app.getByLabel("Settlement/area").fill("E2E Zone A");
  await app.getByLabel("Households planned").fill("40");
  // Every day belongs to one field user (W-MOB13-070): the planner refuses to save
  // an unassigned day, so the flow has to pick somebody — whoever the project has.
  await app.getByLabel("Assigned to").click();
  await app.getByRole("option").first().click();
  await app.getByRole("button", { name: /save day plans/i }).click();
  await expectToast(app, /saved/i);

  await app.getByRole("button", { name: /submit for approval/i }).click();
  await expectToast(app, /submitted|approval/i);

  // Approval is a sign-off recorded as data — a role, a user and a timestamp, never
  // an uploaded signature image (W-MOB13-020).
  await app.getByRole("button", { name: "Sign off", exact: true }).click();
  await expectToast(app, /sign-off recorded/i);
});
