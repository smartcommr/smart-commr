import type { APIRequestContext, Page } from "@playwright/test";

import { DEMO, DEMO_PROJECT, expect, test } from "./fixtures";

/**
 * Phase 53, through the product: a user who is not a super admin sees only the
 * projects they are assigned to, and anything else — another project's URL, a
 * settings page their role does not grant — sends them to the dashboard with
 * "You do not have permission to view this page."
 *
 * The user and a second project are made through the API as the demo superuser,
 * the way an administrator would through Settings → Users.
 */

const PASSWORD = "Scoped!User2026";
const NO_PERMISSION = "You do not have permission to view this page.";

async function api(request: APIRequestContext, token: string, method: "GET" | "POST", path: string, data?: unknown) {
  const res = await request.fetch(`/api/v1${path}`, { method, data, headers: { Authorization: `Bearer ${token}` } });
  const body = await res.json();
  expect(body.status, `${method} ${path}: ${JSON.stringify(body)}`).toBe(true);
  return body.data;
}

async function signInAs(page: Page, email: string, password: string) {
  await page.goto("/login");
  await page.getByLabel(/email/i).fill(email);
  await page.getByLabel(/password/i).fill(password);
  await page.getByRole("button", { name: /sign in/i }).click();
  await expect(page.getByRole("navigation").first()).toBeVisible({ timeout: 20_000 });
}

test("a user assigned to one project sees only it, and is sent home from anything else", async ({ browser, request }) => {
  const login = await request.post("/api/v1/auth/token", { data: DEMO }).then((r) => r.json());
  const token = login.data.access as string;

  const projects: { id: string; name: string }[] = await api(request, token, "GET", "/projects/");
  const demo = projects.find((p) => p.name === DEMO_PROJECT)!;
  const detail = await api(request, token, "GET", `/projects/${demo.id}`);
  const stamp = Date.now() % 100000;
  const other = await api(request, token, "POST", "/projects/", { name: `E2E Hidden ${stamp}`, state_ids: [detail.states[0].id] });

  const roles: { id: string; name: string }[] = await api(request, token, "GET", "/identity/roles");
  const manager = roles.find((r) => r.name === "Programme Manager")!;
  const email = `scoped.${stamp}@commr.local`;
  await api(request, token, "POST", "/identity/users", { email, password: PASSWORD, first_name: "Scoped", role_ids: [manager.id], project_ids: [demo.id] });

  const context = await browser.newContext();
  const page = await context.newPage();
  await signInAs(page, email, PASSWORD);

  await page.goto("/projects");
  await expect(page.getByRole("cell", { name: DEMO_PROJECT }).first()).toBeVisible();
  await expect(page.getByRole("cell", { name: other.name })).toHaveCount(0);

  // Another project's URL: refused by the server, so the hub sends them home.
  await page.goto(`/projects/${other.id}`);
  await page.waitForURL((url) => url.pathname === "/");
  await expect(page.getByText(NO_PERMISSION)).toBeVisible();

  // A route the Programme Manager role does not grant.
  await page.goto("/settings/users");
  await page.waitForURL((url) => url.pathname === "/");
  await expect(page.getByText(NO_PERMISSION)).toBeVisible();

  // Their own project still opens.
  await page.goto(`/projects/${demo.id}`);
  await expect(page.getByRole("heading", { name: DEMO_PROJECT })).toBeVisible();
  await context.close();
});
