import { act, fireEvent, render } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { BackToTop } from "./back-to-top";

describe("BackToTop", () => {
  it("appears past the threshold and scrolls the window to the top", () => {
    const scrollTo = vi.fn();
    window.scrollTo = scrollTo as unknown as typeof window.scrollTo;
    const { container } = render(<BackToTop threshold={200} />);
    // Queried directly: while hidden it is (deliberately) out of the accessibility tree.
    const button = container.querySelector("button")!;
    expect(button).toHaveAttribute("aria-label", "Back to top");
    expect(button).toHaveAttribute("aria-hidden", "true");

    act(() => {
      Object.defineProperty(window, "scrollY", { value: 900, configurable: true });
      window.dispatchEvent(new Event("scroll"));
    });
    expect(button).toHaveAttribute("aria-hidden", "false");

    fireEvent.click(button);
    expect(scrollTo).toHaveBeenCalledWith({ top: 0, behavior: "smooth" });
  });
});
