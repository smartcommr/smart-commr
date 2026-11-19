import { expect, openFirstDemoCommunity, test } from "./fixtures";

/**
 * Flow 12 — the community hub reads the way CoMM-R does.
 *
 * The hub used to be a flat row of ten tabs, seven of which were Mobilization
 * tools sitting at the same rank as the Monitoring component. It is now one tab per
 * component — Community Profile · Mobilization · Monitoring · Reporting · Activity —
 * each opening its own tools, the same restructure the project hub already made
 * (see flow 9).
 *
 * Pinned rather than trusted, because the tabs also stopped being component state
 * and became routes, and that breaks in two quiet ways: a tab that renders but
 * routes nowhere, and a tool that loses its place on reload — which is exactly the
 * bug the old `useState` tabs shipped with.
 */
const SECTIONS = [
  { tab: "Mobilization", tools: ["Stakeholders", "Matrix", "Resources", "Needs & Priorities", "Problems", "Plans"], lands: /\/mobilization\/stakeholders$/ },
  // Attendance and the payment sheet left Monitoring for Reporting (2026-09-20):
  // neither is a tracker a team keeps current, and both are what a report cites.
  { tab: "Monitoring", tools: ["Implementation", "Transition", "Supervision"], lands: /\/monitoring\/implementation$/ },
  { tab: "Reporting", tools: ["Reports", "Attendance", "Payment sheets"], lands: /\/reporting\/reports$/ },
];

test("each component tab opens its own tools", async ({ app }) => {
  const communityId = await openFirstDemoCommunity(app);

  for (const section of SECTIONS) {
    await app.goto(`/communities/${communityId}`);
    await app.getByRole("link", { name: section.tab, exact: true }).click();

    // A section is a grouping, not a destination: its index redirects to the first tool.
    await expect(app).toHaveURL(section.lands);

    for (const tool of section.tools) {
      await expect(app.getByRole("link", { name: tool, exact: true })).toBeVisible();
    }
  }
});

test("the hub opens on the community's own record", async ({ app }) => {
  const communityId = await openFirstDemoCommunity(app);

  await app.goto(`/communities/${communityId}`);
  await expect(app).toHaveURL(/\/communities\/[0-9a-f-]+\/profile$/);

  // The MOB-04 fields the old Profile tab captured but never rendered.
  await expect(app.getByRole("heading", { name: "Location" })).toBeVisible();
  await expect(app.getByRole("heading", { name: /Key structures/ })).toBeVisible();
  await expect(app.getByRole("heading", { name: "Catchment area" })).toBeVisible();
  await expect(app.getByRole("heading", { name: "Priority needs" })).toBeVisible();
});

test("a tool survives a reload, which is the point of the routes", async ({ app }) => {
  const communityId = await openFirstDemoCommunity(app);

  await app.goto(`/communities/${communityId}/mobilization/plans`);
  await expect(app.getByRole("link", { name: "Plans", exact: true })).toBeVisible();

  await app.reload();

  // The old tabs were component state, so this used to land back on Profile.
  await expect(app).toHaveURL(/\/mobilization\/plans$/);
  await expect(app.getByRole("link", { name: "Plans", exact: true })).toBeVisible();
});

test("the community profile exports as a Word document", async ({ app }) => {
  const communityId = await openFirstDemoCommunity(app);
  await app.goto(`/communities/${communityId}/profile`);

  const download = app.waitForEvent("download");
  await app.getByRole("button", { name: /export/i }).click();
  await app.getByText("Download as Word").click();

  // Streamed through the API client with the in-memory token, not an <a href>:
  // a plain link sends no Authorization header and the endpoint answers 401.
  expect((await download).suggestedFilename()).toMatch(/\.docx$/);
});

test("the tools that moved to Reporting keep their old links working", async ({ app }) => {
  // The hub's routes exist so "the attendance sheet for this community" is a thing
  // you can send someone. Moving a tool between sections must not break the link
  // that was already sent — the same promise the project hub made when Campaign
  // moved (flow 9).
  const communityId = await openFirstDemoCommunity(app);

  // Asserted as the whole path, not a suffix: a `..` that climbs one segment too
  // few lands on `monitoring/reporting/attendance`, which *ends* the way the right
  // answer ends. That is exactly the bug this caught.
  for (const [from, to] of [
    ["monitoring/attendance", "reporting/attendance"],
    ["monitoring/payments", "reporting/payments"],
    ["reports", "reporting/reports"],
  ] as const) {
    await app.goto(`/communities/${communityId}/${from}`);
    await expect(app).toHaveURL(new RegExp(`/communities/${communityId}/${to}$`));
  }

  // Monitoring no longer offers them.
  await app.goto(`/communities/${communityId}/monitoring/implementation`);
  await expect(app.getByRole("link", { name: "Attendance", exact: true })).toHaveCount(0);
});
