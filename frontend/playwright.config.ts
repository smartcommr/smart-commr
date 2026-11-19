import { defineConfig, devices } from "@playwright/test";

/**
 * End-to-end suite (W-NFR-007) — the core flows, driven through the real product.
 *
 * It runs against **Django serving the built SPA**, not the Vite dev server: that is
 * the artifact a deployment ships (`frontend/dist` via STATICFILES_DIRS), and an e2e
 * suite that exercises a different bundle than production proves less than it looks.
 *
 *     make e2e            # build, start Django, run headless
 *     npm run e2e:ui      # the same suite in Playwright's UI mode
 *
 * The instance must be seeded (`make migrate && make seed-geo && make seed-options &&
 * make seed-demo`) — the specs work the demo project rather than building a world
 * from scratch per test, which keeps them about *flows* rather than about fixtures.
 */
// Port 8010, not 8000: a dev stack (`make docker-dev`) usually owns 8000, and
// Playwright's `reuseExistingServer` would silently bind the suite to *that*
// server — running against a container whose settings we never chose. Using a
// dedicated port means the suite always gets the server configured below.
const BASE_URL = process.env.E2E_BASE_URL || "http://127.0.0.1:8010";
const REUSE_SERVER = !process.env.CI && !process.env.E2E_NO_REUSE;

export default defineConfig({
  testDir: "./e2e",
  // Flows write to a shared demo instance, so they run in file order, one worker.
  // Parallelism here would buy seconds and cost reproducibility.
  fullyParallel: false,
  workers: 1,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  timeout: 60_000,
  expect: { timeout: 10_000 },
  reporter: process.env.CI ? [["html", { open: "never", outputFolder: "playwright-report" }], ["list"]] : "list",
  use: {
    baseURL: BASE_URL,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    video: "off",
    // Field hardware is modest and the target is a 1366×768 office laptop.
    viewport: { width: 1366, height: 768 },
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: process.env.E2E_BASE_URL
    ? undefined
    : {
        // The rate-limit override is inline in the command rather than in `env`:
        // the command runs through a shell, so this is guaranteed to reach Django's
        // settings, and one less layer can silently drop it.
        command: "THROTTLE_LOGIN=1000/min THROTTLE_PASSWORD_RESET=1000/min python ../manage.py runserver 127.0.0.1:8010 --noreload",
        url: BASE_URL,
        // The login endpoint allows 10/min per IP in production (W-SYS-001); a suite
        // that signs in once per test trips its own defences part-way through. The
        // limit is raised for this server only — its real behaviour is asserted by
        // `test_login_endpoint_is_rate_limited`, which is a steadier place to prove
        // it than a browser run.
        reuseExistingServer: REUSE_SERVER,
        timeout: 120_000,
        stdout: "ignore",
        // Django logs every request; only surface it when the server fails to boot.
        stderr: "pipe",
      },
});
