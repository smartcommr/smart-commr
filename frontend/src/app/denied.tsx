/**
 * Access denied → home (phase 53).
 *
 * A page the session may not see sends the user to the dashboard with a toast
 * rather than rendering an empty shell: a route their permissions don't grant
 * (`RequirePermission`), or a project / community / record the server refuses
 * because it belongs to a project they are not assigned to.
 *
 * The client never throws — a refusal comes back as `{status: false, error_code}`
 * and a query that returns `.data` would turn it into `null` and a skeleton that
 * never resolves. `orThrow` makes the refusal an error the page can see.
 */
import { useEffect } from "react";
import { Navigate } from "react-router-dom";
import { toast } from "sonner";

import type { Envelope } from "@/lib/api/client";

export const NO_PERMISSION_MESSAGE = "You do not have permission to view this page.";
export const NOT_FOUND_MESSAGE = "That page doesn't exist, or you don't have access to it.";

export class EnvelopeError extends Error {
  readonly code?: string;

  constructor(code: string | undefined, message: string) {
    super(message);
    this.name = "EnvelopeError";
    this.code = code;
  }
}

/** The envelope's data, or an `EnvelopeError` carrying its `error_code`. */
export async function orThrow<T>(request: Promise<Envelope<T>>): Promise<T> {
  const res = await request;
  if (!res.status) throw new EnvelopeError(res.error_code, res.message);
  return res.data;
}

export function isAccessError(error: unknown): error is EnvelopeError {
  return error instanceof EnvelopeError && (error.code === "FORBIDDEN" || error.code === "NOT_FOUND");
}

/** `retry` for a page query: a refusal will not change on a second ask. */
export function retryUnlessDenied(failureCount: number, error: unknown): boolean {
  return !isAccessError(error) && failureCount < 1;
}

export function DeniedRedirect({ message = NO_PERMISSION_MESSAGE }: { message?: string }) {
  useEffect(() => {
    // A fixed id: StrictMode runs effects twice, and two guards can fire for one page.
    toast.error(message, { id: "access-denied" });
  }, [message]);
  return <Navigate to="/" replace />;
}

/** The redirect for a page whose loading query was refused, or null. */
export function AccessDenied({ error }: { error: unknown }) {
  if (!isAccessError(error)) return null;
  return <DeniedRedirect message={error.code === "FORBIDDEN" ? NO_PERMISSION_MESSAGE : NOT_FOUND_MESSAGE} />;
}
