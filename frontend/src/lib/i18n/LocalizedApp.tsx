import type { ReactNode } from "react";

import { useAuth } from "@/features/auth/context";

import { I18nProvider } from ".";

/**
 * Bridges the session to the locale: a user's stored `language` preference is their
 * default, and this component exists only so `I18nProvider` can stay unaware of
 * authentication (it is also mounted in tests with no session at all).
 */
export function LocalizedApp({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  return <I18nProvider preferred={user?.language}>{children}</I18nProvider>;
}
