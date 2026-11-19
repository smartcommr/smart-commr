import { describe, expect, it } from "vitest";

import {
  EXTRACT_IN_FLIGHT,
  EXTRACT_STATE_VARIANT,
  RECHECKABLE,
  SOURCE_LABEL,
  statusExplanation,
  STATUS_VARIANT,
  type PaymentExtractState,
  type PaymentSheetStatus,
} from "./api";

/**
 * A payment sheet's four states, in words (W-REP-013).
 *
 * A status tells finance what to look at; `statusExplanation` tells them what
 * happened, which is the question they actually have — "awaiting attendance" on its
 * own reads as a queue somebody forgot, rather than a sheet the platform is checking
 * for them.
 */
describe("statusExplanation", () => {
  const validation = { unmatched: [] };

  it("says a held sheet is being waited on, not stuck", () => {
    const text = statusExplanation({ status: "awaiting_attendance", source: "field", validation });

    expect(text).toContain("before the attendance");
    expect(text).toContain("automatically");
  });

  it("names the one payee a rejection is about", () => {
    const text = statusExplanation({
      status: "rejected",
      source: "field",
      validation: { unmatched: [{ position: 2, full_name: "Musa Yusuf", code: "PAYEE_NOT_ON_ATTENDANCE", message: "…" }] },
    });

    expect(text).toContain("Musa Yusuf");
  });

  it("counts them when there are several", () => {
    const text = statusExplanation({
      status: "rejected",
      source: "field",
      validation: {
        unmatched: [
          { position: 2, full_name: "Musa Yusuf", code: "PAYEE_NOT_ON_ATTENDANCE", message: "…" },
          { position: 3, full_name: "Hauwa Sani", code: "PAYEE_NOT_ON_ATTENDANCE", message: "…" },
        ],
      },
    });

    expect(text).toContain("2 payees");
  });

  it("falls back to the position when a rejected row has no name", () => {
    const text = statusExplanation({
      status: "rejected",
      source: "field",
      validation: { unmatched: [{ position: 4, full_name: "", code: "PAYEE_NOT_ON_ATTENDANCE", message: "…" }] },
    });

    expect(text).toContain("Row 4");
  });

  it("distinguishes a matched field sheet from a prefilled web one", () => {
    expect(statusExplanation({ status: "draft", source: "field", validation })).toContain("matched to the attendance");
    expect(statusExplanation({ status: "draft", source: "web", validation })).toContain("Prefilled");
  });

  it("says a finalized sheet is the disbursement record", () => {
    expect(statusExplanation({ status: "finalized", source: "web", validation })).toContain("disbursement record");
  });

  it("survives a sheet whose validation has never been written", () => {
    // A sheet created before this phase carries `{}`, and the panel must still render.
    expect(statusExplanation({ status: "draft", source: "web", validation: {} })).toBeTruthy();
  });
});

describe("status display", () => {
  it("gives every state a badge variant", () => {
    const states: PaymentSheetStatus[] = ["awaiting_attendance", "draft", "rejected", "finalized"];

    states.forEach((state) => expect(STATUS_VARIANT[state]).toBeTruthy());
  });

  it("offers a re-check on exactly the two unverified states", () => {
    // The two that mean "not checked against an attendance sheet yet". Offering it on
    // a draft would re-run a check that already passed; on a finalized sheet it would
    // offer to move a frozen disbursement record.
    expect(RECHECKABLE).toEqual(["awaiting_attendance", "rejected"]);
  });

  it("labels where a sheet came from", () => {
    expect(SOURCE_LABEL.field).toBe("Field");
    expect(SOURCE_LABEL.web).toBe("Web");
  });
});

describe("photographed payment sheets", () => {
  it("polls only while a transcription is actually in flight", () => {
    // The model reads asynchronously and the gateway cannot push, so the screen
    // collects on every read. Polling a finished sheet would be a request every three
    // seconds for a record that will not change.
    expect(EXTRACT_IN_FLIGHT).toEqual(["uploaded", "extracting"]);
    expect(EXTRACT_IN_FLIGHT).not.toContain("ready_for_review");
    expect(EXTRACT_IN_FLIGHT).not.toContain("committed");
  });

  it("gives every extract state a badge variant", () => {
    const states: PaymentExtractState[] = ["uploaded", "extracting", "ready_for_review", "committed", "rejected", "failed"];

    states.forEach((state) => expect(EXTRACT_STATE_VARIANT[state]).toBeTruthy());
  });

  it("shows a failed read and a rejected photograph as problems, not as progress", () => {
    expect(EXTRACT_STATE_VARIANT.failed).toBe("destructive");
    expect(EXTRACT_STATE_VARIANT.rejected).toBe("destructive");
    expect(EXTRACT_STATE_VARIANT.committed).toBe("success");
  });
});
