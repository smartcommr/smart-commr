import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";

import { setAccessToken, setAuthLostHandler, type Envelope } from "@/lib/api/client";

import { loginRequest, logoutRequest, meRequest, type LoginData, type SessionUser } from "./api";

type Status = "loading" | "authed" | "anon";

interface AuthContextValue {
  user: SessionUser | null;
  permissions: string[];
  status: Status;
  login: (email: string, password: string) => Promise<Envelope<LoginData>>;
  logout: () => Promise<void>;
  hasPermission: (permission: string) => boolean;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<SessionUser | null>(null);
  const [permissions, setPermissions] = useState<string[]>([]);
  const [status, setStatus] = useState<Status>("loading");

  const reset = useCallback(() => {
    setAccessToken(null);
    setUser(null);
    setPermissions([]);
    setStatus("anon");
  }, []);

  // The client calls this when a refresh fails — drop to anonymous so guards redirect.
  useEffect(() => {
    setAuthLostHandler(reset);
    return () => setAuthLostHandler(null);
  }, [reset]);

  // On load, attempt a silent session restore (me → 401 triggers a cookie refresh).
  useEffect(() => {
    let cancelled = false;
    (async () => {
      const res = await meRequest();
      if (cancelled) return;
      if (res.status && res.data) {
        setUser(res.data.user);
        setPermissions(res.data.permissions);
        setStatus("authed");
      } else {
        setStatus("anon");
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  const login = useCallback(async (email: string, password: string) => {
    const res = await loginRequest(email, password);
    if (res.status && res.data) {
      setAccessToken(res.data.access);
      setUser(res.data.user);
      setPermissions(res.data.permissions);
      setStatus("authed");
    }
    return res;
  }, []);

  const logout = useCallback(async () => {
    await logoutRequest();
    reset();
  }, [reset]);

  const hasPermission = useCallback(
    (permission: string) => Boolean(user?.is_super_admin || user?.is_superuser) || permissions.includes(permission),
    [permissions, user],
  );

  const value = useMemo<AuthContextValue>(
    () => ({ user, permissions, status, login, logout, hasPermission }),
    [user, permissions, status, login, logout, hasPermission],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within an AuthProvider");
  return ctx;
}
