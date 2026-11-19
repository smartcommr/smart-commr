import { describe, expect, it } from "vitest";

import en from "./messages/en.json";
import ha from "./messages/ha.json";
import { translate } from ".";

/**
 * The i18n contract (W-NFR-005). Three properties matter more than any single
 * string: English is complete, Hausa never *breaks* a screen however partial it is,
 * and every key that exists in Hausa also exists in English — a stray Hausa-only key
 * is a typo that will silently never render.
 */
function flatten(node: unknown, prefix = ""): string[] {
  if (typeof node === "string") return [prefix];
  if (!node || typeof node !== "object") return [];
  return Object.entries(node as Record<string, unknown>).flatMap(([key, value]) => flatten(value, prefix ? `${prefix}.${key}` : key));
}

const EN_KEYS = flatten(en).filter((key) => !key.startsWith("_meta"));
const HA_KEYS = flatten(ha).filter((key) => !key.startsWith("_meta"));

describe("message catalogues", () => {
  it("has a non-trivial English catalogue", () => {
    expect(EN_KEYS.length).toBeGreaterThan(50);
  });

  it("defines no Hausa key that English lacks", () => {
    // The other direction is *allowed*: Hausa is deliberately partial and falls back.
    expect(HA_KEYS.filter((key) => !EN_KEYS.includes(key))).toEqual([]);
  });

  it("declares the Hausa catalogue's review status, so nobody mistakes it for finished", () => {
    expect((ha as { _meta?: { status?: string } })._meta?.status).toMatch(/not reviewed/i);
  });
});

describe("translate()", () => {
  it("resolves a dotted key in the active locale", () => {
    expect(translate("en", "app.cancel")).toBe("Cancel");
    expect(translate("ha", "app.cancel")).toBe("Soke");
  });

  it("falls back to English rather than rendering a raw key", () => {
    // `nav.dissemination` is intentionally untranslated — a partial catalogue is the
    // state every instance starts in, and it must still be usable.
    expect(translate("ha", "nav.dissemination")).toBe("Dissemination");
  });

  it("returns the key itself when neither catalogue has it", () => {
    expect(translate("en", "nope.not.here")).toBe("nope.not.here");
  });

  it("interpolates named placeholders and leaves unknown ones alone", () => {
    expect(translate("en", "review.showing", { from: 1, to: 50, total: 214 })).toBe("Showing 1–50 of 214 awaiting review");
    expect(translate("en", "review.showing", { from: 1 })).toContain("{to}");
  });

  it("picks a plural form from count", () => {
    expect(translate("en", "table.rows", { count: 1 })).toBe("1 row");
    expect(translate("en", "table.rows", { count: 7 })).toBe("7 rows");
  });
});
