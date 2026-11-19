import { expect, expectToast, openDemoProject, selectSeededGeo, test } from "./fixtures";

/**
 * Flow 2 — map a community (MOB-04) and open its hub.
 *
 * The mapping form is the first place a field-office user meets a cascading geo
 * selector, and the hub is the spine every other tool hangs off, so this flow is
 * the one whose breakage hides the most.
 */
test("maps a community and opens its hub", async ({ app }) => {
  const projectId = await openDemoProject(app);
  await app.goto(`/projects/${projectId}/communities`);

  // "Community name" since cd4fee3 — the free-text box holds the community's own
  // name, not a settlement's; the property stays `settlement_name`.
  const settlement = `E2E Settlement ${Date.now().toString().slice(-6)}`;
  await app.getByRole("button", { name: /map community/i }).first().click();

  // Cascading geo: LGA stays disabled until a state is chosen, ward until an LGA is.
  await expect(app.getByRole("dialog").getByLabel("LGA")).toBeDisabled();
  await selectSeededGeo(app);

  await app.getByLabel(/community name/i).fill(settlement);
  await app.getByLabel(/estimated population/i).fill("4200");
  await app.getByRole("button", { name: "Map community", exact: true }).last().click();

  await expectToast(app, /mapped|saved|created/i);
  await expect(app.getByText(settlement)).toBeVisible();

  // …and the row leads to the hub, where every other tool for that community lives.
  await app.getByText(settlement).first().click();
  await app.waitForURL(/\/communities\/[0-9a-f-]+\/profile/);
  await expect(app.getByRole("heading", { name: settlement })).toBeVisible();
  // The hub reads one tab per CoMM-R component; the Mobilization tools sit one
  // level in, under their own bar.
  for (const tab of ["Community Profile", "Mobilization", "Monitoring", "Reporting"]) {
    await expect(app.getByRole("link", { name: tab, exact: true })).toBeVisible();
  }
  await app.getByRole("link", { name: "Mobilization", exact: true }).click();
  for (const tool of ["Stakeholders", "Needs & Priorities", "Plans"]) {
    await expect(app.getByRole("link", { name: tool, exact: true })).toBeVisible();
  }
});
