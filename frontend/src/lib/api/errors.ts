/**
 * Turn an error envelope into something worth showing a person.
 *
 * Serializer-level failures put the per-field detail in `data` and leave `message`
 * as a bare "Validation failed" (see `APIResponse.validation_error`). A form that
 * renders `message` alone tells the user nothing — so flatten the field errors when
 * they are there, and fall back to the message when they are not.
 */
export function errorText(res: { message: string; data?: unknown }): string {
  const detail = res.data;
  if (detail && typeof detail === "object" && !Array.isArray(detail)) {
    const parts = Object.entries(detail as Record<string, unknown>)
      .map(([field, msgs]) => `${field}: ${[msgs].flat().join(" ")}`)
      .filter((p) => !p.endsWith(": "));
    if (parts.length) return parts.join(" · ");
  }
  return res.message;
}

/** "a", "a and b", "a, b and c" — for naming what a form is still missing. */
export function listPhrase(items: string[]): string {
  if (items.length <= 1) return items[0] ?? "";
  return `${items.slice(0, -1).join(", ")} and ${items[items.length - 1]}`;
}
