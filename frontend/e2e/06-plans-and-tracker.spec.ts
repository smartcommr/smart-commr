import { expect, expectToast, openCommunityTool, openFirstDemoCommunity, test } from "./fixtures";

/**
 * Flows 5–7 — the two grid-shaped surfaces, and the one place optimistic
 * concurrency becomes visible to a user.
 *
 *   * plan grid entry (the MOB-08 family) through the shared RepeatableGrid;
 *   * a MON-01 living-tracker row edit — these rows are updated **in place**, with
 *     no draft/current split, so two supervisors on one row is an ordinary Tuesday;
 *   * the stale-version refusal that follows (W-MON-001). Row versioning is the only
 *     thing between a second editor and a silent overwrite, so it gets a test that
 *     actually races two browser pages rather than trusting the service test.
 */
test("enters plan rows and persists the draft", async ({ app }) => {
  await openFirstDemoCommunity(app);
  await openCommunityTool(app, "Mobilization", "Plans");

  // The overview is a card per plan family; open the Action Plan (MOB-08).
  await app.getByRole("button", { name: /^Action/ }).first().click();

  await app.getByRole("button", { name: /add row/i }).first().click();

  // Fill the row that was just added — the last one — not row 0.
  //
  // It used to fill row 0 and leave the appended row blank, which passed only because
  // a draft save silently un-published the plan. A finalized plan may not be saved
  // holding an invalid row now (W-BE-016) and `activity` is required, so a blank
  // appended row is refused. Filling the row you added is what a user does anyway,
  // and it leaves the demo plan FINAL — which the MON-01 seeding and MOB-18 prefill
  // in later specs depend on.
  const activity = `E2E activity ${Date.now().toString().slice(-5)}`;
  await app.locator('[data-c="activity"]').last().fill(activity);
  await app.getByRole("button", { name: /save draft/i }).click();
  // Draft saves are quiet by design (autosave every 10s would make a toast a
  // nuisance) — the indicator is the acknowledgement.
  await expect(app.getByText("Saved", { exact: true })).toBeVisible();

  // The tool is a URL now, so a reload lands back on it instead of on the first tab.
  await app.reload();
  await app.getByRole("button", { name: /^Action/ }).first().click();
  await expect(app.locator('[data-c="activity"]').last()).toHaveValue(activity);
});

test("refuses a stale tracker row edit instead of overwriting it", async ({ app, context }) => {
  const communityId = await openFirstDemoCommunity(app);
  await app.getByRole("link", { name: "Monitoring", exact: true }).click();

  // The tracker seeds itself from the approved Action Plan; create it if this
  // community has none yet, then give it a row to fight over.
  const create = app.getByRole("button", { name: /create tracker/i });
  if (await create.isVisible().catch(() => false)) await create.click();

  const activity = `Row under contention ${Date.now().toString().slice(-5)}`;
  await app.getByRole("button", { name: "Add row" }).first().click();
  await app.getByLabel("Activity", { exact: true }).fill(activity);
  await app.getByRole("button", { name: "Add row" }).last().click();
  await expectToast(app, /row added/i);
  await expect(app.getByText(activity)).toBeVisible();

  const rowEdit = app.getByRole("button", { name: "Edit row" }).first();
  await expect(rowEdit).toBeVisible();

  // A second supervisor opens the same tracker and saves the same row first.
  const other = await context.newPage();
  // Straight to the tracker: the second supervisor does not need to walk the tabs.
  await other.goto(`/communities/${communityId}/monitoring/implementation`);
  await other.getByRole("button", { name: "Edit row" }).first().click();
  await other.getByLabel("Objective", { exact: true }).fill("Edited by the other supervisor");
  await other.getByRole("button", { name: "Save row" }).click();
  await expect(other.locator("[data-sonner-toast]").filter({ hasText: /row updated/i }).first()).toBeVisible();

  // Our page still holds the row at the previous version.
  await rowEdit.click();
  await app.getByLabel("Objective", { exact: true }).fill("Edited by me, from a stale copy");
  await app.getByRole("button", { name: "Save row" }).click();

  // The server refuses; the UI says so in plain language rather than pretending.
  await expectToast(app, /changed|stale|refresh|conflict|someone|again/i);
  await other.close();
});
