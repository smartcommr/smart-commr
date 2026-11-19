import { expect, expectToast, test } from "./fixtures";

/**
 * Field reports (W-REP-009/010): the reports a handset filed land in the Studio's
 * Field Reports view, filter by period, export as a zip of Word documents (approved
 * only), and open into the editor with the worker's words marked as such and a
 * comment thread beside the facts.
 *
 * The demo seed files three field reports as `field@commr.local` and approves the
 * weekly one, which is what makes the zip non-empty.
 */
test("field reports list, filter by year, export the selection as a zip", async ({ app }) => {
  await app.goto("/reports?view=field");
  await expect(app.getByRole("tab", { name: /field reports/i })).toHaveAttribute("aria-selected", "true");

  // The seeded field officer is in the list, with a community column.
  await expect(app.locator("table").getByText(/Amina Yusuf/).first()).toBeVisible();
  await expect(app.getByText(/project-level|community/i).first()).toBeVisible();

  // A period filter narrows the list and rides the URL.
  await app.getByLabel("Period").click();
  await app.getByRole("option", { name: "Year" }).click();
  await expect(app).toHaveURL(/period=year/);
  await expect(app.locator("table").getByText(/Amina Yusuf/).first()).toBeVisible();

  // Select everything on the page and export — only the approved weekly is inside.
  await app.getByRole("checkbox", { name: /select all rows/i }).click();
  const download = app.waitForEvent("download", { timeout: 60_000 });
  await app.getByRole("button", { name: /export selected/i }).click();
  const file = await download;
  expect(file.suggestedFilename()).toMatch(/\.zip$/i);
  await expectToast(app, /exported|skipped/i);
});

test("a field report opens with its provenance and takes a comment", async ({ app }) => {
  await app.goto("/reports?view=field");
  await app.locator("table").getByText(/Amina Yusuf/).first().click();
  await app.waitForURL(/\/reports\/(weekly|monthly|activity)\/[0-9a-f-]+/);

  await expect(app.getByText(/from the field/i).first()).toBeVisible();
  await expect(app.getByText(/written by the field officer/i).first()).toBeVisible();

  await app.getByRole("tab", { name: /comments/i }).click();
  await app.getByLabel("Comment").fill("Reviewed on the web — please name both dialogues next time.");
  await app.getByRole("button", { name: /post comment/i }).click();
  await expectToast(app, /comment added/i);
  await expect(app.getByText(/please name both dialogues/i)).toBeVisible();
});
