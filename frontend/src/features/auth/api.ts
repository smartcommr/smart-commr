import { api, type Envelope } from "@/lib/api/client";

export interface SessionUser {
  id: string;
  email: string;
  first_name: string;
  last_name: string;
  full_name: string;
  language: string;
  is_superuser: boolean;
  /** A superuser or a holder of the Instance Super Admin role: exempt from every
   * permission and project restriction (phase 53). */
  is_super_admin?: boolean;
}

export interface LoginData {
  access: string;
  user: SessionUser;
  permissions: string[];
}

export interface MeData {
  user: SessionUser;
  permissions: string[];
}

export function loginRequest(email: string, password: string): Promise<Envelope<LoginData>> {
  return api<LoginData>("/auth/token", { method: "POST", body: JSON.stringify({ email, password }) });
}

export function logoutRequest(): Promise<Envelope<null>> {
  return api<null>("/auth/logout", { method: "POST" });
}

export function meRequest(): Promise<Envelope<MeData>> {
  return api<MeData>("/auth/me");
}

export function passwordResetRequest(email: string): Promise<Envelope<null>> {
  return api<null>("/auth/password-reset", { method: "POST", body: JSON.stringify({ email }) });
}

export function passwordResetConfirm(uid: string, token: string, newPassword: string): Promise<Envelope<null>> {
  return api<null>("/auth/password-reset/confirm", {
    method: "POST",
    body: JSON.stringify({ uid, token, new_password: newPassword }),
  });
}
