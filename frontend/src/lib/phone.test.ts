import { describe, expect, it } from "vitest";

import { isNgPhone, NG_PHONE, NG_PHONE_LENGTH, toPhoneDigits } from "./phone";

/**
 * The digits-only rule, tested once where it lives (W-MOB02-030).
 *
 * Both capture forms that collect a Nigerian number call these — the screening's
 * `phone` and each attendance attendee's. The expression used to be inline in
 * both, one copy short of the number that guarantees they drift apart.
 */
describe("toPhoneDigits", () => {
  it("drops letters wherever they appear", () => {
    expect(toPhoneDigits("0801abc2345678xyz")).toBe("08012345678");
    expect(toPhoneDigits("abcdefghijk")).toBe("");
  });

  it("survives a number pasted out of a chat app", () => {
    // The case a keystroke filter misses entirely.
    expect(toPhoneDigits("+234 801-234-5678")).toBe("23480123456");
    expect(toPhoneDigits("0801 234 5678")).toBe("08012345678");
    expect(toPhoneDigits("(0801) 234-5678")).toBe("08012345678");
  });

  it("keeps the leading zero, which is why the field is not type=number", () => {
    expect(toPhoneDigits("08012345678").startsWith("0")).toBe(true);
  });

  it("stops at eleven digits", () => {
    expect(toPhoneDigits("080123456789999")).toBe("08012345678");
    expect(toPhoneDigits("080123456789999")).toHaveLength(NG_PHONE_LENGTH);
  });

  it("leaves an empty value empty rather than inventing one", () => {
    expect(toPhoneDigits("")).toBe("");
    expect(toPhoneDigits("   ")).toBe("");
  });
});

describe("isNgPhone", () => {
  it.each(["08012345678", "07011111111", "08112345678", "09099999999", "09112345678"])("accepts %s", (v) => {
    expect(isNgPhone(v)).toBe(true);
  });

  it.each([
    ["0801234567", "ten digits"],
    ["080123456789", "twelve digits"],
    ["0601234567 8", "an unassigned prefix"],
    ["08212345678", "a bad third digit"],
    ["+2348012345678", "international form"],
    ["0801234567a", "a letter"],
    ["", "nothing"],
  ])("rejects %s (%s)", (v) => {
    expect(isNgPhone(v)).toBe(false);
  });

  it("carries the same pattern the server validates with", () => {
    // The literal is `common.validators.NG_PHONE_PATTERN`, transcribed. If someone
    // relaxes one side, this says so — which is the only thing keeping a copied
    // regex honest.
    expect(NG_PHONE.source).toBe("^0[789][01]\\d{8}$");
  });
});
