/**
 * API client. Backend response envelope (see common/exceptions.py):
 *   { status: boolean, message: string, data: T, error_code?: string }
 *
 * Auth (W-SYS-001): the short-lived access token lives in memory here; the
 * rotating refresh token is an httpOnly cookie the browser sends automatically
 * (credentials: "include"). On a 401 the client performs a single shared
 * refresh, then retries the original request once.
 *
 * Endpoint path types are generated into schema.d.ts by `make openapi`.
 */

export interface Envelope<T> {
  status: boolean;
  message: string;
  data: T;
  error_code?: string;
}

const BASE = "/api/v1";

// Requests that must never trigger the refresh-and-retry cycle.
const NO_RETRY_PREFIXES = ["/auth/token", "/auth/refresh", "/auth/logout", "/auth/password-reset"];

let accessToken: string | null = null;
export function setAccessToken(token: string | null): void {
  accessToken = token;
}
export function getAccessToken(): string | null {
  return accessToken;
}

let onAuthLost: (() => void) | null = null;
export function setAuthLostHandler(handler: (() => void) | null): void {
  onAuthLost = handler;
}

// Single-flight refresh: concurrent 401s share one refresh call.
let refreshInFlight: Promise<boolean> | null = null;

function refreshAccessToken(): Promise<boolean> {
  if (!refreshInFlight) {
    refreshInFlight = fetch(`${BASE}/auth/refresh`, { method: "POST", credentials: "include" })
      .then(async (res) => {
        if (!res.ok) return false;
        const body = (await res.json()) as Envelope<{ access?: string }>;
        if (body.status && body.data?.access) {
          setAccessToken(body.data.access);
          return true;
        }
        return false;
      })
      .catch(() => false)
      .finally(() => {
        refreshInFlight = null;
      });
  }
  return refreshInFlight;
}

export interface ApiOptions extends RequestInit {
  skipAuthRetry?: boolean;
}

export async function api<T>(path: string, init: ApiOptions = {}): Promise<Envelope<T>> {
  const { skipAuthRetry, headers, ...rest } = init;

  const send = () =>
    fetch(`${BASE}${path}`, {
      credentials: "include",
      headers: {
        "Content-Type": "application/json",
        ...(accessToken ? { Authorization: `Bearer ${accessToken}` } : {}),
        ...headers,
      },
      ...rest,
    });

  let res = await send();

  const retryable = !skipAuthRetry && !NO_RETRY_PREFIXES.some((p) => path.startsWith(p));
  if (res.status === 401 && retryable) {
    const refreshed = await refreshAccessToken();
    if (refreshed) {
      res = await send();
    } else {
      onAuthLost?.();
    }
  }

  return (await res.json().catch(() => unparseableEnvelope<T>(path, res))) as Envelope<T>;
}

/**
 * The envelope for a response whose body is not JSON.
 *
 * This used to say "Network error" unconditionally, which is how a Django 500 (an
 * HTML debug page) and an HTML 502/504 from the edge both reached the user as a
 * connectivity problem. A tester chasing one of those cannot tell a server crash
 * from a dead button — it cost a whole round of user testing — so the status goes
 * in the message.
 *
 * The status bands are treated differently on purpose:
 *
 * - **5xx** is the case worth shouting about: the server broke and nobody will know
 *   unless the user says so. Logged, and the copy asks them to report it.
 * - **4xx** here means the request was answered but the body could not be read —
 *   which happens benignly, e.g. an anonymous visitor's `/auth/me` 401 whose body
 *   read is cancelled when `onAuthLost` redirects to the login page. That is normal
 *   boot behaviour, so it must not log an error: the e2e suite asserts a clean
 *   console, and a gate that cries wolf on every cold start stops being a gate.
 * - **no status** is the only genuine network failure.
 */
export function unparseableEnvelope<T>(path: string, res: Response): Envelope<T> {
  const httpStatus = typeof res.status === "number" ? res.status : 0;

  if (httpStatus >= 500) {
    console.error(`[api] ${BASE}${path} returned a non-JSON body`, { httpStatus });
    return { status: false, message: `Server error (${httpStatus}). Please report this.`, data: null, error_code: "NON_JSON_RESPONSE" } as Envelope<T>;
  }
  if (httpStatus > 0) {
    return { status: false, message: `Request failed (${httpStatus}).`, data: null, error_code: "NON_JSON_RESPONSE" } as Envelope<T>;
  }
  return { status: false, message: "Network error", data: null } as Envelope<T>;
}
