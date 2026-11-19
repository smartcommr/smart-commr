import { type Page } from "@playwright/test";

import { expect, expectToast, openFirstDemoCommunity, test } from "./fixtures";

/**
 * Flow 3 — capture a stakeholder (MOB-05) and see it land in the influence/interest
 * matrix (MOB-06).
 *
 * The matrix is derived, not entered: the quadrant a stakeholder appears in is
 * computed server-side from influence × interest. This flow is the only place that
 * derivation is visible end to end, which is exactly why it is worth driving.
 *
 * It asserts on the **quadrant's count**, not on finding the new chip in the SVG.
 * That is a deliberate change (2026-08-17) after this spec failed on a codebase
 * that was fine. `QuadrantCell` renders at most 8 chips and then "+N more", and
 * this spec adds a stakeholder on every run without removing it — so once Key
 * Players passed eight, whether the newest chip was drawn came down to where its
 * random 5-digit suffix sorted. It passed or failed by coin toss, and the toss got
 * worse with every run.
 *
 * The count proves the same thing more honestly: the server put this stakeholder in
 * this quadrant. Nineteen leftovers were cleared out of the dev fixture at the same
 * time, and the spec now removes what it creates so the trap cannot rebuild.
 */
const KEY_PLAYERS = /^Key Players \((\d+)\)$/;

/** The Key Players quadrant's headline count, read off the SVG. */
async function keyPlayerCount(app: Page): Promise<number> {
  const matrix = app.locator('[aria-label*="matrix" i]').first();
  await expect(matrix).toBeVisible();
  const header = matrix.locator("text").filter({ hasText: /Key Players \(/ }).first();
  await expect(header).toBeVisible();
  // `textContent`, not `innerText`: this is an SVG <text>, not an HTMLElement, and
  // innerText is only defined on the latter.
  const match = KEY_PLAYERS.exec(((await header.textContent()) ?? "").replace(/\s+/g, " ").trim());
  expect(match, "Key Players header should read 'Key Players (N)'").not.toBeNull();
  return Number(match![1]);
}

test("adds a stakeholder and finds them in the right matrix quadrant", async ({ app }) => {
  await openFirstDemoCommunity(app);

  // Both tools live under the Mobilization section now; enter it once, then move
  // between them on the section's own bar.
  await app.getByRole("link", { name: "Mobilization", exact: true }).click();
  await app.getByRole("link", { name: "Matrix", exact: true }).click();
  const before = await keyPlayerCount(app);

  await app.getByRole("link", { name: "Stakeholders", exact: true }).click();

  const name = `E2E Ward Head ${Date.now().toString().slice(-5)}`;
  await app.getByRole("button", { name: /add stakeholder/i }).click();
  await app.getByLabel("Name", { exact: true }).fill(name);
  await app.getByLabel("Role in community").fill("Ward head");

  // High influence + high interest → Key Players.
  await app.getByLabel("Influence").click();
  await app.getByRole("option", { name: /high/i }).click();
  await app.getByLabel("Interest").click();
  await app.getByRole("option", { name: /high/i }).click();

  await app.getByRole("button", { name: /^add stakeholder$|^save$/i }).last().click();
  await expectToast(app, /added|saved|recorded/i);
  await expect(app.getByText(name)).toBeVisible();

  await app.getByRole("link", { name: "Matrix", exact: true }).click();
  // The derivation under test: high × high landed in Key Players and nowhere else.
  await expect(async () => expect(await keyPlayerCount(app)).toBe(before + 1)).toPass({ timeout: 10_000 });
  await expect(app.getByText("High interest").first()).toBeVisible();

  // Clean up after itself — see the note at the top of this file. The row action is
  // `aria-label="Remove"` and fires straight away; there is no confirm step.
  await app.getByRole("link", { name: "Stakeholders", exact: true }).click();
  await app.getByRole("row").filter({ hasText: name }).getByRole("button", { name: "Remove" }).click();
  await expect(app.getByText(name)).toBeHidden();
});
