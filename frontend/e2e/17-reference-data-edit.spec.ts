import type { APIRequestContext } from "@playwright/test";

import { DEMO, DEMO_PROJECT, expect, expectToast, test } from "./fixtures";

/**
 * Phase 54, through the product: Settings → Reference Data can edit and delete
 * geography and registry entries.
 *
 * The unit tests pin the dialogs against a mocked client; this covers the seams they
 * cannot — that the edit payload is one the real serializer accepts, that the server
 * really deletes, and that a node the demo's communities stand on is offered
 * Deactivate rather than Delete. Everything it creates it also removes.
 */

async function api(request: APIRequestContext, token: string, method: "GET" | "POST", path: string, data?: unknown) {
  const res = await request.fetch(`/api/v1${path}`, { method, data, headers: { Authorization: `Bearer ${token}` } });
  const body = await res.json();
  expect(body.status, `${method} ${path}: ${JSON.stringify(body)}`).toBe(true);
  return body.data;
}

test("renames and deletes a new ward, and keeps a referenced LGA from deletion", async ({ app, request }) => {
  const token = (await request.post("/api/v1/auth/token", { data: DEMO }).then((r) => r.json())).data.access as string;

  // The demo project's first community fixes a state and an LGA that are in use.
  const projects: { id: string; name: string }[] = await api(request, token, "GET", "/projects/");
  const demo = projects.find((p) => p.name === DEMO_PROJECT)!;
  const communities = await api(request, token, "GET", `/projects/${demo.id}/communities`);
  const community = (Array.isArray(communities) ? communities : communities.results)[0];
  const states: { id: string; name_en: string }[] = await api(request, token, "GET", "/refdata/states");
  const state = states.find((s) => s.id === (community.state?.id ?? community.state))!;
  const lgas: { id: string; name_en: string }[] = await api(request, token, "GET", `/refdata/states/${state.id}/lgas`);
  const lga = lgas.find((l) => l.id === (community.lga?.id ?? community.lga))!;

  const stamp = Date.now() % 100000;
  const wardName = `E2E Ward ${stamp}`;
  await api(request, token, "POST", `/refdata/lgas/${lga.id}/wards`, { name_en: wardName });

  await app.goto("/settings/reference-data");
  await app.getByRole("tab", { name: "Geography" }).click();
  await app.getByRole("button", { name: state.name_en, exact: true }).click();

  // The LGA holds communities: Delete is shown, disabled, with the reason.
  await app.getByRole("button", { name: `Actions for ${lga.name_en}` }).click();
  await expect(app.getByRole("menuitem", { name: /Delete — in use by/ })).toHaveAttribute("data-disabled", "");
  await expect(app.getByRole("menuitem", { name: "Deactivate" })).toBeVisible();
  await app.keyboard.press("Escape");

  await app.getByRole("button", { name: lga.name_en, exact: true }).click();

  // Rename the new ward.
  await app.getByRole("button", { name: `Actions for ${wardName}` }).click();
  await app.getByRole("menuitem", { name: "Edit" }).click();
  const dialog = app.getByRole("dialog");
  await expect(dialog.getByLabel("Code")).toHaveValue(/.+/);
  await dialog.getByLabel("Name (English)").fill(`${wardName} Renamed`);
  await dialog.getByLabel("Name (Hausa)").fill("Sabuwar unguwa");
  await dialog.getByRole("button", { name: "Save changes" }).click();
  await expectToast(app, /Ward updated/);
  await expect(app.getByRole("button", { name: `${wardName} Renamed`, exact: true })).toBeVisible();

  // Delete it, confirming.
  await app.getByRole("button", { name: `Actions for ${wardName} Renamed` }).click();
  await app.getByRole("menuitem", { name: "Delete" }).click();
  await app.getByRole("dialog").getByRole("button", { name: "Delete" }).click();
  await expectToast(app, /deleted/);
  await expect(app.getByRole("button", { name: `${wardName} Renamed`, exact: true })).toHaveCount(0);
});

test("edits a registry entry and deletes it after confirming", async ({ app, request }) => {
  const token = (await request.post("/api/v1/auth/token", { data: DEMO }).then((r) => r.json())).data.access as string;
  const stamp = Date.now() % 100000;
  const name = `E2E Authority ${stamp}`;
  await api(request, token, "POST", "/refdata/registries/regulatory-authorities", { name_en: name, acronym: "EAA" });

  await app.goto("/settings/reference-data");
  await app.getByRole("tab", { name: "Registries" }).click();
  await app.getByPlaceholder(/Search regulatory authorities/i).fill(name);

  await app.getByRole("button", { name: `Actions for ${name}` }).click();
  await app.getByRole("menuitem", { name: "Edit" }).click();
  const dialog = app.getByRole("dialog");
  await dialog.getByLabel("Acronym").fill("EAA-2");
  await dialog.getByRole("button", { name: "Save changes" }).click();
  await expectToast(app, /Entry updated/);
  await expect(app.getByRole("cell", { name: "EAA-2" })).toBeVisible();

  await app.getByRole("button", { name: `Actions for ${name}` }).click();
  await app.getByRole("menuitem", { name: "Delete" }).click();
  await app.getByRole("dialog").getByRole("button", { name: "Delete" }).click();
  await expectToast(app, /deleted/);
  await expect(app.getByRole("cell", { name, exact: true })).toHaveCount(0);
});
