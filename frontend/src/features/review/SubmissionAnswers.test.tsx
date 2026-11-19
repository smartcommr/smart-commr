import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { SubmissionAnswers } from "./SubmissionAnswers";
import type { DisplayField, DisplayTree } from "./api";

/**
 * The reviewer's read of a captured record. Every id and code is resolved by the
 * server; what is pinned here is that the component never *loses* something —
 * an unresolved reference keeps its raw id, a hidden-but-answered field is still
 * shown, and stored values the form does not render are still reachable.
 */
const field = (over: Partial<DisplayField> & { id: string }): DisplayField => ({
  widget: "text",
  kind: "scalar",
  label: { en: over.id, ha: "" },
  text: "",
  state: "answered",
  ...over,
});

const tree = (fields: DisplayField[], over: Partial<DisplayTree> = {}): DisplayTree => ({
  contract: "rendering-v1",
  tool: "mob04_community",
  form_version: 1,
  mode: "sectioned",
  title: { en: "Community Mapping", ha: "" },
  sections: [{ id: "profile", label: { en: "Community profile", ha: "" }, fields }],
  system: [],
  extra: [],
  unavailable: null,
  ...over,
});

describe("SubmissionAnswers", () => {
  it("shows the form's section and field labels, not payload keys", () => {
    render(<SubmissionAnswers display={tree([field({ id: "settlement_name", label: { en: "Community name", ha: "" }, text: "Kwanar Dawaki" })])} />);

    expect(screen.getByText("Community profile")).toBeInTheDocument();
    expect(screen.getByText("Community name")).toBeInTheDocument();
    expect(screen.queryByText("settlement_name")).not.toBeInTheDocument();
    expect(screen.getByText("Kwanar Dawaki")).toBeInTheDocument();
  });

  it("renders a resolved reference as its name", () => {
    render(<SubmissionAnswers display={tree([field({ id: "ward", kind: "reference", raw: "0190f3a1-77c4", text: "Rurum", resolved: true })])} />);

    expect(screen.getByText("Rurum")).toBeInTheDocument();
    expect(screen.queryByText("0190f3a1-77c4")).not.toBeInTheDocument();
  });

  it("keeps the raw id visible when a reference could not be resolved", () => {
    render(<SubmissionAnswers display={tree([field({ id: "ward", kind: "reference", raw: "0190f3a1-77c4", text: "0190f3a1-77c4", resolved: false })])} />);

    // The id is the only handle a reviewer has for chasing a bad reference.
    expect(screen.getByText("0190f3a1-77c4")).toBeInTheDocument();
    expect(screen.getByTitle("This reference could not be resolved")).toBeInTheDocument();
  });

  it("renders multi-select answers as one badge per resolved value", () => {
    render(
      <SubmissionAnswers
        display={tree([
          field({
            id: "transport",
            kind: "option_multi",
            resolved: true,
            text: "Motorcycle, Foot",
            values: [
              { raw: "moto", text: "Motorcycle" },
              { raw: "foot", text: "Foot" },
            ],
          }),
        ])}
      />,
    );

    expect(screen.getByText("Motorcycle")).toBeInTheDocument();
    expect(screen.getByText("Foot")).toBeInTheDocument();
  });

  it("renders a repeatable group as one titled card per row", () => {
    render(
      <SubmissionAnswers
        display={tree([
          field({
            id: "structures",
            kind: "repeatable_group",
            label: { en: "Structures", ha: "" },
            count: 2,
            items: [
              { index: 0, label: "Borehole", fields: [field({ id: "location", label: { en: "Location", ha: "" }, text: "By the market" })] },
              { index: 1, label: "Clinic", fields: [field({ id: "location", label: { en: "Location", ha: "" }, text: "North road" })] },
            ],
          }),
        ])}
      />,
    );

    expect(screen.getByText("Borehole")).toBeInTheDocument();
    expect(screen.getByText("Clinic")).toBeInTheDocument();
    expect(screen.getByText("By the market")).toBeInTheDocument();
    expect(screen.getByText("(2)")).toBeInTheDocument();
  });

  it("renders nested group fields under the group's own label", () => {
    render(
      <SubmissionAnswers
        display={tree([
          field({
            id: "identifiers",
            kind: "group",
            label: { en: "Team identifiers", ha: "" },
            fields: [field({ id: "team_code", label: { en: "Team code", ha: "" }, text: "T-14" })],
          }),
        ])}
      />,
    );

    expect(screen.getByText("Team identifiers")).toBeInTheDocument();
    expect(screen.getByText("T-14")).toBeInTheDocument();
  });

  it("reads an empty repeatable group as an ordinary unanswered field", () => {
    // Not a heading with a stranded dash under it: mob04 alone has three grids
    // that are usually empty, and a screen of those is mostly punctuation.
    render(<SubmissionAnswers display={tree([field({ id: "influencers", kind: "repeatable_group", label: { en: "Influencers", ha: "" }, count: 0, items: [] })])} />);

    expect(screen.getByText("Influencers")).toBeInTheDocument();
    expect(screen.getByText("—")).toBeInTheDocument();
    expect(screen.queryByText("(0)")).not.toBeInTheDocument();
  });

  it("shows an em dash for an unanswered field", () => {
    render(<SubmissionAnswers display={tree([field({ id: "notes", state: "empty", text: "" })])} />);
    expect(screen.getByText("—")).toBeInTheDocument();
  });

  it("still shows a hidden field that kept a value, flagged as not applicable", () => {
    render(<SubmissionAnswers display={tree([field({ id: "clinic_name", state: "hidden", text: "Ghost clinic" })])} />);

    expect(screen.getByText("Ghost clinic")).toBeInTheDocument();
    expect(screen.getByText("not applicable")).toBeInTheDocument();
  });

  it("keeps system and unrendered stored values reachable rather than dropping them", () => {
    render(
      <SubmissionAnswers
        display={tree([field({ id: "a", text: "x" })], {
          system: [{ key: "weightset_version", value: "v3" }],
          extra: [{ key: "legacy_note", value: "kept" }],
        })}
      />,
    );

    const system = screen.getByText(/System values/).closest("details")!;
    expect(within(system).getByText("weightset_version")).toBeInTheDocument();

    const extra = screen.getByText(/Stored but not on the form/).closest("details")!;
    expect(within(extra).getByText("legacy_note")).toBeInTheDocument();
  });
});
