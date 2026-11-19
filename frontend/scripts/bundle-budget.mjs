#!/usr/bin/env node
/**
 * Initial-load bundle budget (W-NFR-001).
 *
 * The target users are on 2G/3G handsets and shared laptops in field offices, so
 * what matters is not the total size of `dist/` — it is what the browser must
 * download *before the first screen paints*. That is the entry chunk plus
 * everything Vite marks `modulepreload` in `index.html`, plus the entry CSS.
 * Route chunks (the Recharts dashboard, the Reports Studio, the payment sheets)
 * are lazy and are reported but not charged.
 *
 * Budget: 300 KB gzipped, per W-NFR-001. Override with BUNDLE_BUDGET_KB when
 * measuring a deliberate one-off.
 *
 *     node scripts/bundle-budget.mjs
 */

import { gzipSync } from "node:zlib";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const DIST = join(HERE, "..", "dist");
const BUDGET_KB = Number(process.env.BUNDLE_BUDGET_KB || 300);

function gzippedKb(relativePath) {
  const absolute = join(DIST, relativePath);
  return gzipSync(readFileSync(absolute), { level: 9 }).length / 1024;
}

function assetsFrom(html) {
  // The entry script plus every chunk the browser is told to preload — i.e. the
  // critical path, not the whole output directory.
  const entry = [...html.matchAll(/<script[^>]+src="([^"]+)"/g)].map((m) => m[1]);
  const preload = [...html.matchAll(/<link[^>]+rel="modulepreload"[^>]+href="([^"]+)"/g)].map((m) => m[1]);
  const styles = [...html.matchAll(/<link[^>]+rel="stylesheet"[^>]+href="([^"]+)"/g)].map((m) => m[1]);
  return [...new Set([...entry, ...preload, ...styles])].map((href) => href.replace(/^\/static\//, "").replace(/^\//, ""));
}

let html;
try {
  html = readFileSync(join(DIST, "index.html"), "utf8");
} catch {
  console.error("No dist/index.html — run `npm run build` first.");
  process.exit(2);
}

const critical = assetsFrom(html);
if (critical.length === 0) {
  console.error("Could not find any entry assets in dist/index.html — has the build output format changed?");
  process.exit(2);
}

let total = 0;
console.log(`Initial-load budget (W-NFR-001): ${BUDGET_KB} KB gzipped\n`);
console.log("  critical path");
for (const asset of critical.sort()) {
  const kb = gzippedKb(asset);
  total += kb;
  console.log(`    ${kb.toFixed(1).padStart(7)} KB  ${asset}`);
}

// The heaviest lazy chunks are reported — not charged, but a route that quietly
// grew to a megabyte is still someone's 30-second wait on 2G.
const lazy = readdirSync(join(DIST, "assets"))
  .filter((name) => name.endsWith(".js") && !critical.includes(`assets/${name}`))
  .map((name) => ({ name: `assets/${name}`, kb: gzippedKb(`assets/${name}`) }))
  .sort((a, b) => b.kb - a.kb);

if (lazy.length) {
  console.log(`\n  heaviest lazy route chunks (not charged — ${lazy.length} in total)`);
  for (const { name, kb } of lazy.slice(0, 5)) {
    console.log(`    ${kb.toFixed(1).padStart(7)} KB  ${name}`);
  }
}

const verdict = total <= BUDGET_KB ? "✓" : "✗";
console.log(`\n  ${verdict} initial load: ${total.toFixed(1)} KB gzipped of ${BUDGET_KB} KB`);

if (total > BUDGET_KB) {
  console.error(
    `\nThe initial bundle is ${(total - BUDGET_KB).toFixed(1)} KB over budget.\n` +
      "Make the offending import lazy (React.lazy in app/router.tsx, or a dynamic import\n" +
      "for a heavy library) rather than raising the budget — the budget is a promise to\n" +
      "someone on a 2G connection.",
  );
  process.exit(1);
}

// Also flag the total on-disk payload, purely as information for the deploy doc.
try {
  const bytes = statSync(join(DIST, "index.html")).size;
  if (bytes) console.log(`  (dist/index.html itself: ${(bytes / 1024).toFixed(1)} KB uncompressed)`);
} catch {
  /* informational only */
}
