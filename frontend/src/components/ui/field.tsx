import { type ReactNode, useId } from "react";

import { Label } from "./label";

/**
 * Label + control + error wrapper. Pass `htmlFor`/`id` to bind an existing
 * control, or use `error` — when present it renders with role="alert" and an
 * auto id you can wire via `describedById` for aria-describedby.
 */
export function Field({
  label,
  htmlFor,
  error,
  hint,
  children,
}: {
  label: string;
  htmlFor?: string;
  error?: string;
  hint?: string;
  children: ReactNode;
}) {
  const errorId = useId();
  return (
    <div className="space-y-1.5">
      <Label htmlFor={htmlFor}>{label}</Label>
      {children}
      {hint && !error ? <p className="text-caption text-muted-foreground">{hint}</p> : null}
      {error ? (
        <p id={errorId} role="alert" className="text-caption text-destructive">
          {error}
        </p>
      ) : null}
    </div>
  );
}
