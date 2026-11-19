import { expect, test as base, type Locator, type Page } from "@playwright/test";

/**
 * Shared e2e scaffolding: signing in, reaching the demo project, and a couple of
 * assertions that every spec would otherwise re-implement slightly differently.
 *
 * Sign-in goes through the **login form**, not through a token injected into
 * localStorage. The access token lives in memory and the refresh token is an
 * httpOnly cookie (W-SYS-001), so faking a session would exercise a code path the
 * product does not have.
 */
export const DEMO = { email: "demo@commr.local", password: "DashboardDemo!2026" };
/** A second seeded account: reads reports, cannot see financial PII (W-REP-006). */
export const REPORT_AUTHOR = { email: "e2e.reader@commr.local", password: "E2eReader!2026" };
export const DEMO_PROJECT = "Dashboard Demo";
// NOTE: no shared `storageState`. The obvious optimisation — sign in once, save the
// session, reuse it — cannot work here, and the reason is a *good* property of the
// server: refresh tokens rotate and the old one is blacklisted on use
// (SIMPLE_JWT.ROTATE_REFRESH_TOKENS / BLACKLIST_AFTER_ROTATION). A saved session is
// therefore single-use; the second context to present it is correctly rejected. So
// each test signs in, and the login rate limit is raised for the test server only
// (see playwright.config.ts).

export async function signIn(page: Page, { email, password } = DEMO) {
  await page.goto("/login");
  await page.getByLabel(/email/i).fill(email);
  await page.getByLabel(/password/i).fill(password);
  await page.getByRole("button", { name: /sign in|log in/i }).click();
  // The shell is the proof of a session: the router only mounts it behind RequireAuth.
  await expect(page.getByRole("navigation").first()).toBeVisible({ timeout: 20_000 });
}

/** Open the demo project's hub and return its id from the URL. */
export async function openDemoProject(page: Page): Promise<string> {
  await page.goto("/projects");
  await page.getByRole("cell", { name: DEMO_PROJECT }).first().click();
  await page.waitForURL(/\/projects\/[0-9a-f-]+/);
  return page.url().split("/projects/")[1].split(/[/?#]/)[0];
}

/** Open the first community of the demo project and return to its hub. */
export async function openFirstDemoCommunity(page: Page) {
  const projectId = await openDemoProject(page);
  await page.goto(`/projects/${projectId}/communities`);
  await page.getByRole("cell", { name: /Demo Settlement 1/ }).first().click();
  // The hub is route-driven now (one tab per CoMM-R component, each a link), and
  // `/communities/:id` redirects to its first tab rather than rendering a landing
  // page — so landing is observable in the URL, not just on screen.
  await page.waitForURL(/\/communities\/[0-9a-f-]+\/profile/);
  await expect(page.getByRole("link", { name: "Mobilization", exact: true })).toBeVisible();
  return page.url().split("/communities/")[1].split(/[/?#]/)[0];
}

/**
 * Open one of the community hub's tools. The tabs are `NavLink`s, so this walks the
 * bars the way a user does — which is also the only way to prove the second-level
 * bar renders under the section its tool belongs to.
 */
export async function openCommunityTool(page: Page, section: string, tool: string) {
  await page.getByRole("link", { name: section, exact: true }).click();
  await page.getByRole("link", { name: tool, exact: true }).click();
}

/** The toast the app raises on a successful mutation. */
export async function expectToast(page: Page, pattern: RegExp) {
  await expect(page.locator("[data-sonner-toast]").filter({ hasText: pattern }).first()).toBeVisible({ timeout: 15_000 });
}

/**
 * Choose the option at `index` from a Radix select, and make sure it took.
 *
 * A click on an option that lands while the listbox is still animating in can
 * dismiss the dropdown *without selecting anything* — the trigger stays on
 * "Select…" and the app never fires the query the next step is waiting for. Under
 * load that is common enough to matter, and it is silent: nothing throws, the
 * caller simply proceeds against a form that did not change.
 *
 * So the selection is confirmed against the trigger's own label before returning,
 * and retried if it did not stick.
 */
async function pickOption(page: Page, trigger: Locator, index: number): Promise<void> {
  for (let attempt = 1; attempt <= 3; attempt++) {
    const options = page.getByRole("option");
    if (!(await options.first().isVisible().catch(() => false))) await trigger.click();
    await expect(options.nth(index)).toBeVisible();

    const label = ((await options.nth(index).textContent()) ?? "").trim();
    await options.nth(index).click();

    // Radix writes the chosen label into the trigger; a dismissed-without-selecting
    // dropdown leaves the placeholder behind, which is the tell.
    const stuck = await expect(trigger).toHaveText(label, { timeout: 3_000 }).then(() => true).catch(() => false);
    if (stuck) return;
  }
  throw new Error(`Could not select option ${index} — the dropdown dismissed without choosing, three times.`);
}

/**
 * Drive the cascading State → LGA → Ward selector to a combination that actually
 * resolves to a ward.
 *
 * Only one LGA in the seeded hierarchy has wards (the geo seed ships states and
 * LGAs; wards arrive by CSV import, and `seed_demo` creates a single one), so the
 * helper walks the LGA list until the ward select has options. That is also the real
 * user's experience of the cascade, which is the thing worth exercising.
 *
 * This used to look at the ward dropdown for two seconds and treat "no options yet"
 * as "no wards here" — a guess that reads *loading* and *empty* as the same state.
 * Idle it was fine; under load (the full suite, a build, a deploy) the request
 * outran it, the helper walked past the one LGA that has a ward, and the loop fell
 * out of the bottom with an error blaming the seed data. It failed about one run in
 * five and never the same run twice, which is exactly how a timing bug disguises
 * itself as bad fixtures. Measured: 12/12 idle, 7/8 under load.
 *
 * The seeded hierarchy makes it unforgiving. The first state in the list is whatever
 * sorts first — on a development database that is a leftover "Walkthrough State"
 * with exactly *one* LGA, so a single mistimed read has no second chance to recover.
 *
 * So nothing here waits on a duration to decide. The response settles the timing,
 * and the dialog's own empty state settles the answer: it renders "no wards yet"
 * only once the query has come back with nothing, which is the one signal that
 * cannot be confused with still-loading.
 */
export async function selectSeededGeo(page: Page) {
  // The form's own cascade. A list page behind the dialog may carry State / LGA
  // filters of the same name (phase 52's search bars), so look inside the dialog
  // when one is open rather than across the whole page.
  const dialog = page.getByRole("dialog");
  const form = (await dialog.isVisible().catch(() => false)) ? dialog : page;
  await pickOption(page, form.getByLabel("State"), 0);

  const lgaTrigger = form.getByLabel("LGA");
  await expect(lgaTrigger).toBeEnabled();
  await lgaTrigger.click();
  // `count()` resolves immediately — it is one of the few Playwright calls that does
  // not wait. With the LGA list still in flight it answers 0, the loop below never
  // runs a single iteration, and the helper reports that no LGA has a ward: a
  // sentence about seed data, produced by a race, describing a list it never read.
  // That is the whole flake. Every earlier theory — the ward timeout, a dropdown
  // dismissing without selecting — was downstream of a loop that never started.
  await expect(page.getByRole("option").first()).toBeVisible();
  const lgaCount = await page.getByRole("option").count();
  // The listbox is left open on purpose. Escape here closed the whole *dialog*
  // whenever the select had already dismissed it — Radix bubbles it — and the next
  // step then waited out its timeout for an LGA field that no longer existed.
  // `pickOption` reopens only when it needs to, so leaving it open is the safe state.

  for (let index = 0; index < lgaCount; index++) {
    await pickOption(page, lgaTrigger, index);

    // Ask the dialog, which states the empty case outright: "no wards yet" renders
    // only once the query has settled with nothing, so it cannot be confused with
    // still-loading the way an absent option can.
    //
    // Deliberately not waiting on the wards *response* here. That was tried, and it
    // hangs: TanStack caches per LGA, so re-selecting one already fetched in this
    // page fires no request at all — which is exactly how the DIP spec uses it.
    const emptyForThisLga = await page
      .getByText(/no wards yet/i)
      .waitFor({ state: "visible", timeout: 5_000 })
      .then(() => true)
      .catch(() => false);
    if (emptyForThisLga) continue;

    // `pickOption` waits for the options itself, so a slow ward list is patience
    // rather than a wrong answer, and a genuinely empty one fails loudly.
    await pickOption(page, form.getByLabel("Ward"), 0);
    return;
  }
  throw new Error("No LGA in the seeded hierarchy has a ward — run `make seed-geo && make seed-demo`.");
}

/**
 * A signed-in page for every test that asks for one. Declared as a fixture rather
 * than a beforeEach so a spec can still drive an anonymous page when the flow under
 * test is signing in.
 */
export const test = base.extend<{ app: Page }>({
  app: async ({ page }, use) => {
    await signIn(page);
    await use(page);
  },
});

export { expect } from "@playwright/test";
