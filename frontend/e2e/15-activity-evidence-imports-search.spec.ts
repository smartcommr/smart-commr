import type { APIRequestContext, Page } from "@playwright/test";

import { DEMO, expect, openCommunityTool, openDemoProject, openFirstDemoCommunity, test } from "./fixtures";

/**
 * Phases 50 and 52, through the product:
 *
 *   * a tracker row's menu opens the activity's gallery and its MOVs, and a
 *     photographed attendance sheet nobody has processed asks before anything is
 *     sent to the AI (this instance runs AI_TIER=none, so it offers manual entry);
 *   * a community import that names a place already mapped — and one named twice in
 *     the file — is refused at the dry run, and Import stays disabled;
 *   * the users list narrows as you type.
 *
 * The sheet is handed in the way a handset does it (media upload → PUT → confirm →
 * `POST /attendance-sheets`), because the web has no way to park one: that is the
 * device's half of the paper path, and faking it in the database would test a
 * state the product never reaches.
 */

// A 1×1 PNG — the smallest thing media_svc accepts as an image.
const PNG = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==", "base64");

async function apiToken(request: APIRequestContext): Promise<string> {
  const res = await request.post("/api/v1/auth/token", { data: DEMO });
  const body = await res.json();
  expect(body.status, JSON.stringify(body)).toBe(true);
  return body.data.access as string;
}

async function api(request: APIRequestContext, token: string, method: "GET" | "POST", path: string, data?: unknown) {
  const res = await request.fetch(`/api/v1${path}`, { method, data, headers: { Authorization: `Bearer ${token}` } });
  const body = await res.json();
  expect(body.status, `${method} ${path}: ${JSON.stringify(body)}`).toBe(true);
  return body.data;
}

/** A tracker row to hang evidence on — the first one, or a new one. */
async function trackerRow(request: APIRequestContext, token: string, communityId: string): Promise<{ row_id: string; activity: string }> {
  const tracker = await request.fetch(`/api/v1/communities/${communityId}/trackers/implementation`, { headers: { Authorization: `Bearer ${token}` } }).then((r) => r.json());
  if (!tracker.status) await api(request, token, "POST", `/communities/${communityId}/trackers/implementation`, { activity_location: "Ward centre" });
  const rows = tracker.status ? tracker.data.rows : [];
  if (rows.length) return rows[0];
  const added = await api(request, token, "POST", `/communities/${communityId}/trackers/implementation/rows`, { activity: `E2E evidence ${Date.now() % 100000}`, status: "ongoing" });
  return added.row;
}

/** Hand in a one-page attendance sheet for the row, as a handset would. */
async function parkSheet(page: Page, request: APIRequestContext, token: string, communityId: string, row: { row_id: string; activity: string }) {
  const upload = await api(request, token, "POST", "/media/uploads", { filename: "sheet.png", mime: "image/png", size: PNG.length, kind: "image" });
  const put = await page.request.put(upload.upload_url, { data: PNG, headers: { "Content-Type": "image/png" } });
  expect(put.ok(), `PUT ${put.status()}`).toBe(true);
  await api(request, token, "POST", `/media/uploads/${upload.id}/confirm`);
  // The plan row is looked up on the community's project — a handset always sends it.
  const community = await api(request, token, "GET", `/communities/${communityId}`);
  return api(request, token, "POST", "/attendance-sheets", {
    source_images: [upload.id],
    community: communityId,
    project: community.project,
    activity_title: row.activity || "E2E activity",
    activity_source: "action_plan",
    activity_row_id: row.row_id,
  });
}

test("a tracker row opens its gallery and MOVs, and an unread sheet asks before processing", async ({ app }) => {
  const communityId = await openFirstDemoCommunity(app);
  const token = await apiToken(app.request);
  const row = await trackerRow(app.request, token, communityId);
  await parkSheet(app, app.request, token, communityId, row);

  await app.getByRole("link", { name: "Monitoring", exact: true }).click();
  await app.getByRole("link", { name: "Implementation", exact: true }).click();

  await app.getByRole("button", { name: new RegExp(`More actions for ${row.activity || "this activity"}`) }).first().click();
  await app.getByRole("menuitem", { name: "View gallery" }).click();
  await app.waitForURL(new RegExp(`/communities/${communityId}/activities/action_plan/${row.row_id}/gallery`));
  await expect(app.getByRole("heading", { name: "Activity gallery" })).toBeVisible();

  await app.goBack();
  await app.getByRole("button", { name: new RegExp(`More actions for ${row.activity || "this activity"}`) }).first().click();
  await app.getByRole("menuitem", { name: "View MOVs" }).click();
  await expect(app.getByRole("heading", { name: "Means of verification" })).toBeVisible();
  await expect(app.getByText("Attendance sheets")).toBeVisible();

  // The sheet just handed in is unread: opening it asks first.
  await app.getByRole("button", { name: "Open", exact: true }).first().click();
  await expect(app.getByRole("dialog").getByText("This sheet hasn't been processed yet")).toBeVisible();
  // AI_TIER=none on the test server — the honest alternative is typing it in.
  await expect(app.getByRole("dialog").getByRole("button", { name: /Type it in|Process with AI/ })).toBeVisible();
  await app.getByRole("button", { name: "Not now" }).click();
});

test("a community import refuses a place already mapped and one named twice", async ({ app }) => {
  const communityId = await openFirstDemoCommunity(app);
  const token = await apiToken(app.request);
  const existing = await api(app.request, token, "GET", `/communities/${communityId}`);
  const ward = `${existing.ward_name} / ${existing.lga_name} / ${existing.state_name}`;
  const fresh = `E2E Import ${Date.now() % 100000}`;
  const csv = ["ward,community_name", `"${ward}","${existing.settlement_name.toUpperCase()}"`, `"${ward}","${fresh}"`, `"${ward}"," ${fresh.toLowerCase()} "`].join("\n");

  const projectId = await openDemoProject(app);
  await app.goto(`/projects/${projectId}/mobilization/communities`);
  await app.getByRole("button", { name: /Import from Excel/ }).click();
  await app.locator('input[type="file"]').setInputFiles({ name: "communities.csv", mimeType: "text/csv", buffer: Buffer.from(csv) });
  await app.getByRole("button", { name: /Validate/ }).click();

  await expect(app.getByText(/1 valid · 2 error\(s\) · not written/)).toBeVisible();
  await expect(app.getByText(/Row 1: .*already mapped/)).toBeVisible();
  await expect(app.getByText(/Row 3: .*already on row 2/)).toBeVisible();
  await expect(app.getByRole("button", { name: /^Import \d/ })).toBeDisabled();
});

test("the users list narrows as you type", async ({ app }) => {
  await app.goto("/settings/users");
  const search = app.getByRole("textbox", { name: /Search name, email or phone/ });
  await search.fill("demo@commr");
  await expect(app.getByRole("cell", { name: DEMO.email })).toBeVisible();
  await expect(app).toHaveURL(/search=demo%40commr/);

  await search.fill("no-such-person-xyz");
  await expect(app.getByText("No users match these filters.")).toBeVisible();
});

test("the community hub's tools carry a search bar", async ({ app }) => {
  await openFirstDemoCommunity(app);
  await openCommunityTool(app, "Mobilization", "Stakeholders");
  await expect(app.getByRole("textbox", { name: "Search stakeholders…" })).toBeVisible();
});
