import { expect, test } from "@playwright/test";

import { DEMO, signIn } from "./fixtures";

/**
 * Flow 1 — sign in, land in the shell, and see only what the session permits
 * (W-SYS-001, W-UI-006). Everything else in this suite depends on this working, so
 * it runs first and asserts the parts a broken deployment breaks: the built SPA is
 * actually served, the login round trip works, and the nav is permission-driven.
 */
test.describe("authentication and the app shell", () => {
  test("rejects a wrong password with a message, not a blank screen", async ({ page }) => {
    await page.goto("/login");
    await page.getByLabel(/email/i).fill(DEMO.email);
    await page.getByLabel(/password/i).fill("definitely-not-the-password");
    await page.getByRole("button", { name: /sign in/i }).click();

    await expect(page.getByRole("alert")).toContainText(/invalid email or password/i);
    await expect(page).toHaveURL(/\/login/);
  });

  test("signs in and renders the permission-driven navigation", async ({ page }) => {
    await signIn(page);

    const nav = page.getByRole("navigation").first();
    // The sidebar is the cross-project view: what you reach without first choosing a
    // project. The demo user is a superuser, so anything missing here is missing by
    // design rather than by permission.
    for (const label of ["Home", "Dashboards", "Projects"]) {
      await expect(nav.getByRole("link", { name: label })).toBeVisible();
    }
    // The project tools moved into the project hub's component tabs. Asserted as
    // absent, not merely unasserted: a stray duplicate in the sidebar is exactly the
    // regression this restructure could reintroduce.
    for (const label of ["Screenings", "Dissemination", "Reports", "Payment Sheets", "Terms of Reference"]) {
      await expect(nav.getByRole("link", { name: label })).toHaveCount(0);
    }
    await expect(page).toHaveURL(/\/$/);
  });

  test("keeps the session across a reload (refresh cookie, not localStorage)", async ({ page }) => {
    await signIn(page);
    await page.reload();
    // The access token lives in memory and is gone after a reload; the httpOnly
    // refresh cookie is what must carry the session (W-SYS-001).
    await expect(page.getByRole("navigation").first()).toBeVisible();
    await expect(page).not.toHaveURL(/\/login/);
  });

  test("sends an anonymous visitor to the login page", async ({ page }) => {
    await page.goto("/projects");
    await expect(page).toHaveURL(/\/login/);
  });

  /**
   * The brand line's marker is positioned from measured text geometry, so the thing
   * worth asserting is the alignment itself, not that a click changed a number — a
   * marker computed from horizontal offsets alone passes a "did it move" test while
   * pointing at nothing.
   *
   * The single-line check is the load-bearing half. The marker sits above its word,
   * and that position is only unambiguous while the sentence occupies one line: on
   * two, the lane above line two is the lane below line one, and the rule reads as
   * underlining the wrong word. Lengthening the copy must fail here.
   */
  test("the brand marker sits over whichever pillar was clicked", async ({ page }) => {
    await page.goto("/login");
    const marker = page.locator("p > span[aria-hidden]").first();
    const pillars = ["mobilization", "monitoring", "reporting"];

    const tops = await Promise.all(pillars.map(async (p) => (await page.getByRole("button", { name: p }).boundingBox())!.y));
    expect(Math.max(...tops) - Math.min(...tops), "the tagline must stay on one line").toBeLessThan(1);

    for (const pillar of ["monitoring", "reporting", "mobilization"]) {
      const word = page.getByRole("button", { name: pillar });
      await word.click();
      await expect(word).toHaveAttribute("aria-pressed", "true");
      await page.waitForTimeout(400); // the 300ms slide

      const rule = (await marker.boundingBox())!;
      const text = (await word.boundingBox())!;
      expect(Math.abs(rule.x - text.x)).toBeLessThan(2);
      expect(Math.abs(rule.width - text.width)).toBeLessThan(2);
      // Above the word, clear of it, and not floated off into the space above.
      expect(rule.y + rule.height).toBeLessThan(text.y + 1);
      expect(rule.y + rule.height).toBeGreaterThan(text.y - 8);
    }
  });
});
