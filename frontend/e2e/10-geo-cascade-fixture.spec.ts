import { expect, openDemoProject, selectSeededGeo, test } from "./fixtures";

/**
 * Flow 10 — the geo-cascade helper survives a slow reference-data response.
 *
 * A test *of* a test fixture, which needs justifying: `selectSeededGeo` drives the
 * State → LGA → Ward cascade for most of the capture specs, and when it broke it
 * did not say so. It reported "No LGA in the seeded hierarchy has a ward — run
 * make seed-geo && make seed-demo", so the failure read as missing fixtures on a
 * database that was fine. It cost several rounds of chasing the wrong thing.
 *
 * The cause was `locator.count()`, one of the few Playwright calls that does not
 * wait: with the LGA list still in flight it answers 0, the helper's loop runs zero
 * iterations, and it blames the seed data for a list it never read. Idle it passed;
 * under load it failed about one run in five.
 *
 * So the slow response is simulated rather than waited for. Delaying the LGA list
 * reproduces the race every time, which is what makes this a regression test and
 * not another coin flip.
 */
test("a slow LGA list does not read as missing seed data", async ({ app }) => {
  const projectId = await openDemoProject(app);
  await app.goto(`/projects/${projectId}/communities`);
  await app.getByRole("button", { name: /map community/i }).first().click();

  // Long enough that an un-awaited count() is guaranteed to see an empty list.
  await app.route("**/api/v1/refdata/states/*/lgas", async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 2_000));
    await route.continue();
  });

  await selectSeededGeo(app);

  // The cascade completed: a ward is chosen, not left on its placeholder.
  await expect(app.getByRole("dialog").getByLabel("Ward")).not.toHaveText(/select/i);
});
