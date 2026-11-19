import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { RowActionMenu } from "./row-action-menu";

describe("RowActionMenu", () => {
  it("is named for its row and runs the chosen action", async () => {
    const gallery = vi.fn();
    const movs = vi.fn();
    const user = userEvent.setup();
    render(
      <RowActionMenu
        label="More actions for Community dialogue"
        actions={[
          { label: "View gallery", onSelect: gallery },
          { label: "View MOVs", onSelect: movs },
        ]}
      />,
    );
    await user.click(screen.getByRole("button", { name: "More actions for Community dialogue" }));
    await user.click(await screen.findByRole("menuitem", { name: "View MOVs" }));
    expect(movs).toHaveBeenCalledTimes(1);
    expect(gallery).not.toHaveBeenCalled();
  });
});
