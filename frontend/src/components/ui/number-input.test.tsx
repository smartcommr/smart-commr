import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it } from "vitest";

import { groupDigits, NumberInput } from "./number-input";

function Harness({ initial = null as number | null }) {
  const [value, setValue] = useState<number | null>(initial);
  return (
    <>
      <NumberInput aria-label="Population" value={value} onValueChange={setValue} />
      <output>{value === null ? "null" : String(value)}</output>
    </>
  );
}

describe("NumberInput", () => {
  it("shows commas while keeping the value a plain number", () => {
    render(<Harness />);
    const box = screen.getByLabelText("Population") as HTMLInputElement;
    fireEvent.change(box, { target: { value: "1250000" } });
    expect(box.value).toBe("1,250,000");
    expect(screen.getByRole("status")).toHaveTextContent("1250000");
  });

  it("drops anything but digits, and clears to null", () => {
    render(<Harness initial={4200} />);
    const box = screen.getByLabelText("Population") as HTMLInputElement;
    expect(box.value).toBe("4,200");
    fireEvent.change(box, { target: { value: "4,2a00-" } });
    expect(box.value).toBe("4,200");
    fireEvent.change(box, { target: { value: "" } });
    expect(screen.getByRole("status")).toHaveTextContent("null");
  });

  it("groups a display value the same in any browser locale", () => {
    expect(groupDigits(4200)).toBe("4,200");
    expect(groupDigits(null)).toBe("");
  });
});
