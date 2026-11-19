import { expect, openDemoProject, test } from "./fixtures";

/**
 * Flow 11 — a project can be corrected after it is created (W-SYS-020, W-SYS-023).
 *
 * `ProjectService.update_project` has accepted name, programme type, dates, status
 * and `state_ids` since it was written, and nothing in the UI ever sent any of
 * them: a typo in a project's name was permanent and its geographic scope was
 * fixed at creation. The same shape of gap as roles on the Users page, and found
 * the same way — by somebody trying to do it.
 *
 * The unit tests cover the dialog against a mocked client. This covers the part
 * they cannot: that the payload the form builds is one the real serializer
 * accepts. Two specific hazards live in that seam — a blank `<input type="date">`
 * yields `""`, which DRF's DateField rejects, and the states checklist has to be
 * prefilled from the *detail* read, because the list row carries `state_count`
 * and not `states`, so a dialog fed the row would silently wipe the coverage of
 * every project it saved.
 *
 * Everything here is restored at the end, since the demo project is the fixture
 * every other spec navigates to by name.
 */
test("corrects a project's name and restores it", async ({ app }) => {
  const projectId = await openDemoProject(app);
  await app.goto(`/projects/${projectId}`);

  // The states a project covers govern where its communities may be mapped, so
  // the project's own page has to show them.
  await expect(app.getByText(/States covered/i)).toBeVisible();

  await app.getByRole("button", { name: /Edit project/i }).click();
  const dialog = app.getByRole("dialog");
  await expect(dialog.getByRole("heading", { name: /Edit project/i })).toBeVisible();

  const name = dialog.getByLabel(/^Name$/i);
  await expect(name).toHaveValue("Dashboard Demo");

  // Prefilled from the detail read — at least one state must already be ticked,
  // or saving would strip the project's coverage. Waiting on visibility rather
  // than counting, for the reason spelled out in the second test.
  await expect(dialog.getByRole("checkbox").first()).toBeVisible();
  await expect(dialog.getByRole("checkbox", { checked: true }).first()).toBeVisible();

  await name.fill("Dashboard Demo (edited)");
  await dialog.getByRole("button", { name: /Save changes/i }).click();

  await expect(app.getByRole("dialog")).toBeHidden();
  // The hub header reads from the same query key the dialog invalidates, so the
  // new name has to appear without a reload.
  await expect(app.getByRole("heading", { level: 1 })).toHaveText("Dashboard Demo (edited)");

  // Put it back — later specs find this project by name.
  await app.getByRole("button", { name: /Edit project/i }).click();
  const reopened = app.getByRole("dialog");
  await reopened.getByLabel(/^Name$/i).fill("Dashboard Demo");
  await reopened.getByRole("button", { name: /Save changes/i }).click();
  await expect(app.getByRole("dialog")).toBeHidden();
  await expect(app.getByRole("heading", { level: 1 })).toHaveText("Dashboard Demo");
});

test("refuses to leave a project covering nowhere", async ({ app }) => {
  const projectId = await openDemoProject(app);
  await app.goto(`/projects/${projectId}`);
  await app.getByRole("button", { name: /Edit project/i }).click();
  const dialog = app.getByRole("dialog");
  await expect(dialog.getByLabel(/^Name$/i)).toHaveValue("Dashboard Demo");

  // Wait for the reference-data list to arrive before counting anything.
  //
  // `count()` is one of the few Playwright calls that does not wait, so with the
  // states still in flight it answers 0, the loop below runs zero iterations, and
  // the save goes through with the coverage untouched — which reads as "the
  // validation message is missing" rather than "the test never unticked
  // anything". Flow 10 documents the same trap on the LGA cascade; this is that
  // hazard's second outing, so the wait is an assertion and not a sleep.
  await expect(dialog.getByRole("checkbox").first()).toBeVisible();

  // Untick every state. A project covering nowhere accepts no communities at all,
  // so the form must not let it be saved that way. `click`, not `uncheck`: these
  // are Radix checkboxes — buttons carrying role="checkbox" — and uncheck() is
  // not defined for them.
  const ticked = dialog.getByRole("checkbox", { checked: true });
  await expect(ticked.first()).toBeVisible(); // prefilled, so at least one
  while ((await ticked.count()) > 0) {
    await ticked.first().click();
  }

  await dialog.getByRole("button", { name: /Save changes/i }).click();

  await expect(dialog.getByText(/at least one state/i)).toBeVisible();
  // Still open, nothing saved — the dialog is the last line before a bad write.
  await expect(dialog).toBeVisible();
});
