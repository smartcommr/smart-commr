/**
 * Route guards (W-UI-006): routes and actions render only when the session's
 * permissions allow. This is UX only — the service layer enforces the same
 * gate on every request.
 */
import type { ReactNode } from "react";
import { Navigate, useLocation } from "react-router-dom";

import { FullScreenSpinner } from "@/components/ui/spinner";
import { useAuth } from "@/features/auth/context";

import { DeniedRedirect } from "./denied";

export function RequireAuth({ children }: { children: ReactNode }) {
  const { status } = useAuth();
  const location = useLocation();

  if (status === "loading") return <FullScreenSpinner />;
  if (status === "anon") return <Navigate to="/login" state={{ from: location.pathname }} replace />;
  return <>{children}</>;
}

/** `permission` may be a list — the route renders when the session holds **any** of
 * them. The payments surface needs that: finance works the sheet, a report author
 * may read it with the bank details masked (W-REP-006).
 *
 * Without one, the user is sent home with a toast (phase 53) rather than shown an
 * empty page under a shell that still offers them the route. */
export function RequirePermission({ permission, children }: { permission: string | string[]; children: ReactNode }) {
  const { hasPermission } = useAuth();
  const allowed = (Array.isArray(permission) ? permission : [permission]).some(hasPermission);

  if (!allowed) return <DeniedRedirect />;
  return <>{children}</>;
}
