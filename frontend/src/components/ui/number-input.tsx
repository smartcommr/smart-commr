import { forwardRef, useImperativeHandle, useLayoutEffect, useRef, type InputHTMLAttributes } from "react";

import { Input } from "@/components/ui/input";

/** `4200` → `"4,200"`. A fixed locale: the box must read the same in every browser. */
export function groupDigits(value: number | null | undefined): string {
  return value == null ? "" : value.toLocaleString("en-US", { maximumFractionDigits: 0 });
}

/** Past this, a JS number stops being an exact integer. */
const MAX_DIGITS = 15;

interface NumberInputProps extends Omit<InputHTMLAttributes<HTMLInputElement>, "value" | "onChange" | "type" | "inputMode"> {
  value: number | null | undefined;
  onValueChange: (value: number | null) => void;
}

/**
 * A whole-number box that shows thousands separators as it is typed (`12,500`),
 * the web twin of the handset's grouped integer field. The value in and out is
 * the plain number; the commas exist only on screen.
 *
 * `type="number"` cannot do this — it refuses a comma — so this is a text box with
 * a numeric keypad, that drops anything but digits. Re-grouping moves the caret,
 * so it is put back after the same count of digits it sat after before.
 */
export const NumberInput = forwardRef<HTMLInputElement, NumberInputProps>(({ value, onValueChange, ...props }, ref) => {
  const inner = useRef<HTMLInputElement>(null);
  useImperativeHandle(ref, () => inner.current as HTMLInputElement);
  const caretDigits = useRef<number | null>(null);
  const shown = groupDigits(value);

  useLayoutEffect(() => {
    const el = inner.current;
    const digits = caretDigits.current;
    if (!el || digits == null || document.activeElement !== el) return;
    caretDigits.current = null;
    let pos = 0;
    for (let seen = 0; pos < shown.length && seen < digits; pos++) if (/\d/.test(shown[pos])) seen++;
    el.setSelectionRange(pos, pos);
  }, [shown]);

  return (
    <Input
      {...props}
      ref={inner}
      type="text"
      inputMode="numeric"
      autoComplete="off"
      value={shown}
      onChange={(e) => {
        const raw = e.target.value;
        caretDigits.current = raw.slice(0, e.target.selectionStart ?? raw.length).replace(/\D/g, "").length;
        const digits = raw.replace(/\D/g, "").slice(0, MAX_DIGITS);
        onValueChange(digits ? Number(digits) : null);
      }}
    />
  );
});
NumberInput.displayName = "NumberInput";
