import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { CaptureDialog } from "./ScreeningsPage";

/**
 * The screening's phone field takes digits and nothing else (W-MOB02-030).
 *
 * It was a plain text input. Letters could be typed, the form submitted, and the
 * only thing that objected was the serializer — so the worker learned that "no
 * letters" was a rule by having a filled-in form bounce back at them.
 *
 * Non-digits are now dropped as they arrive, which matters most on **paste**: a
 * number copied out of a chat app comes with spaces, dashes and often a +234, and
 * a field that only filters keystrokes lets all of that straight through.
 *
 * Deliberately still `type="text"`. `type="number"` drops a leading zero in some
 * browsers and offers a spinner and an exponent — and every Nigerian mobile
 * number begins with 0, so the one thing that control cannot be trusted with is
 * the first character of every value this field will ever hold.
 */
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const createScreening = vi.fn();
vi.mock("./api", () => ({
  createScreening: (...args: unknown[]) => createScreening(...args),
  listScreenings: vi.fn(),
}));

vi.mock("@/features/refdata/api", () => ({
  listStates: () => Promise.resolve({ status: true, data: [] }),
  listLgas: () => Promise.resolve({ status: true, data: [] }),
  listWards: () => Promise.resolve({ status: true, data: [] }),
}));

vi.mock("@/features/projects/ExportMenu", () => ({ ExportMenu: () => null }));

function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <CaptureDialog open onOpenChange={vi.fn()} />
    </QueryClientProvider>,
  );
  return screen.getByLabelText(/Phone/i) as HTMLInputElement;
}

describe("screening phone field", () => {
  beforeEach(() => {
    createScreening.mockReset().mockResolvedValue({ status: true, message: "ok" });
  });

  it("ignores letters as they are typed", async () => {
    const phone = show();
    await userEvent.type(phone, "0801abc2345678xyz");

    expect(phone.value).toBe("08012345678");
  });

  it("strips a pasted number down to its digits", async () => {
    const phone = show();
    // What actually arrives when somebody copies a contact out of WhatsApp.
    await userEvent.click(phone);
    await userEvent.paste("+234 801-234-5678");

    expect(phone.value).toMatch(/^\d+$/);
  });

  it("stops at eleven digits", async () => {
    const phone = show();
    await userEvent.type(phone, "080123456789999");

    expect(phone.value).toBe("08012345678");
  });

  it("stays a text input, so a leading zero survives", () => {
    const phone = show();

    // `type="number"` would put the first character of every NG number at risk.
    expect(phone).not.toHaveAttribute("type", "number");
    expect(phone).toHaveAttribute("inputMode", "numeric");
  });

  it("says the rule instead of waiting for the server to say it", async () => {
    const phone = show();
    await userEvent.type(phone, "0801234");

    // Ten digits short of valid: Save explains itself rather than round-tripping.
    expect(screen.getByText(/valid 11-digit phone number/i)).toBeInTheDocument();
    expect(createScreening).not.toHaveBeenCalled();
  });
});
