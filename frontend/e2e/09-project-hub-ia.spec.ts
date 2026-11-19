import { expect, openDemoProject, test } from "./fixtures";

/**
 * Flow 9 — the project hub reads the way CoMM-R does.
 *
 * The hub used to be a flat row of tools (Communities · DIP · Campaign) beside a
 * sidebar holding five more that were project work all along. It is now one tab per
 * component — Mobilization · Monitoring · Reporting — each opening its own tools,
 * with Reviews left top-level because it is the gate every component's data passes
 * through and the only route to a reviewer's queue.
 *
 * Pinned here rather than trusted because a restructure like this breaks in two
 * quiet ways: a tab that renders but routes nowhere, and an old link that dies with
 * no error anyone reads.
 */
const SECTIONS = [
  { tab: "Mobilization", tools: ["Communities", "Screenings", "Terms of Reference"], lands: /\/mobilization\/communities$/ },
  { tab: "Monitoring", tools: ["DIP", "Dissemination"], lands: /\/monitoring\/dip$/ },
  { tab: "Reporting", tools: ["Project reports", "Campaign"], lands: /\/reporting\/reports$/ },
];

test("each component tab opens its own tools", async ({ app }) => {
  const projectId = await openDemoProject(app);

  for (const section of SECTIONS) {
    await app.goto(`/projects/${projectId}`);
    await app.getByRole("link", { name: section.tab, exact: true }).click();

    // A section is a grouping, not a destination: its index redirects to the first tool.
    await expect(app).toHaveURL(section.lands);

    for (const tool of section.tools) {
      await expect(app.getByRole("link", { name: tool, exact: true })).toBeVisible();
    }
  }
});

test("the reviewer's queue stays one click from the project", async ({ app }) => {
  const projectId = await openDemoProject(app);

  await app.getByRole("link", { name: "Reviews", exact: true }).click();

  await expect(app).toHaveURL(new RegExp(`/projects/${projectId}/review$`));
});

test("the tools' previous paths still resolve", async ({ app }) => {
  // Links already in circulation must not die silently. The project-level ones
  // redirect into their new section; the org-level ones stay mounted, unlisted.
  const projectId = await openDemoProject(app);

  await app.goto(`/projects/${projectId}/communities`);
  await expect(app).toHaveURL(/\/mobilization\/communities$/);

  await app.goto(`/projects/${projectId}/dip`);
  await expect(app).toHaveURL(/\/monitoring\/dip$/);

  await app.goto(`/projects/${projectId}/campaign`);
  await expect(app).toHaveURL(/\/reporting\/campaign$/);

  // Unlisted, not removed — no redirect, just no longer in the sidebar.
  for (const path of ["/screenings", "/reports", "/payments"]) {
    await app.goto(path);
    await expect(app).toHaveURL(new RegExp(`${path}$`));
    await expect(app.getByRole("heading", { level: 1 })).toBeVisible();
  }
});

test("payment sheets are reached through the community that was paid", async ({ app }) => {
  const { openFirstDemoCommunity } = await import("./fixtures");
  await openFirstDemoCommunity(app);

  await app.getByRole("link", { name: "Reporting", exact: true }).click();
  await app.getByRole("link", { name: /Payment sheets/ }).click();

  // The sheets for *this* community, so the financial-PII notice must come with them.
  await expect(app.getByText(/financial personal data/i)).toBeVisible();
});

test("home leads with the framework the platform implements", async ({ app }) => {
  // Home used to open on a list of recent projects. It now opens on what the
  // product *is* — the first screen a new mobilizer or a visiting stakeholder
  // sees — with the project list one click away in the nav.
  await app.goto("/");

  await expect(app.getByRole("heading", { name: "The DACR Framework" })).toBeVisible();
  await app.getByRole("link", { name: /Read more/ }).click();

  await expect(app).toHaveURL(/\/framework$/);
  await expect(app.getByRole("heading", { name: /The three components/ })).toBeVisible();
  await expect(app.getByRole("heading", { name: /The implementation path/ })).toBeVisible();
});

test("the framework diagram is whole on screen without scrolling", async ({ app }) => {
  // It is square, so height binds: at the 1366×768 laptop this product targets, a
  // diagram sized to the column runs off the fold and stops being "at a glance".
  // Pinned at the target size because that is where the constraint actually bites.
  await app.setViewportSize({ width: 1366, height: 768 });
  await app.goto("/framework");

  const image = app.locator("figure img");
  await expect(image).toBeVisible();
  const box = await image.boundingBox();

  expect(box).not.toBeNull();
  expect(box!.y).toBeGreaterThanOrEqual(0);
  expect(box!.y + box!.height).toBeLessThanOrEqual(768);
  // …and still worth looking at, rather than shrunk to a thumbnail to make it fit.
  expect(box!.width).toBeGreaterThan(450);

  // Full detail stays reachable, since 768px of screen cannot show the small print.
  await expect(app.getByRole("link", { name: /View full size/ })).toBeVisible();
});
