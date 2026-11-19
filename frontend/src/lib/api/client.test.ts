import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { api, setAccessToken, setAuthLostHandler } from "./client";

/**
 * The one piece of code every feature calls through (W-SYS-001). The refresh
 * dance is the risky part: get it wrong and either the app logs everyone out on a
 * routine token expiry, or it hammers `/auth/refresh` once per concurrent
 * request.
 */
function jsonResponse(status: number, body: unknown) {
  // `ok` matters: the refresh path checks it before reading the body.
  return { status, ok: status < 400, json: async () => body } as unknown as Response;
}

let fetchMock: ReturnType<typeof vi.fn>;

beforeEach(() => {
  fetchMock = vi.fn();
  vi.stubGlobal("fetch", fetchMock);
  setAccessToken(null);
  setAuthLostHandler(null);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("api()", () => {
  it("prefixes /api/v1, sends cookies, and attaches the access token", async () => {
    setAccessToken("access-abc");
    fetchMock.mockResolvedValue(jsonResponse(200, { status: true, message: "ok", data: { id: "1" } }));

    const body = await api<{ id: string }>("/projects");

    expect(body.data.id).toBe("1");
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/v1/projects");
    expect(init.credentials).toBe("include");
    expect(init.headers.Authorization).toBe("Bearer access-abc");
    expect(init.headers["Content-Type"]).toBe("application/json");
  });

  it("refreshes once on a 401 and replays the original request", async () => {
    setAccessToken("expired");
    fetchMock
      .mockResolvedValueOnce(jsonResponse(401, { status: false, message: "expired" }))
      .mockResolvedValueOnce(jsonResponse(200, { status: true, message: "ok", data: { access: "fresh" } })) // /auth/refresh
      .mockResolvedValueOnce(jsonResponse(200, { status: true, message: "ok", data: { id: "1" } }));

    const body = await api<{ id: string }>("/projects");

    expect(body.status).toBe(true);
    expect(fetchMock.mock.calls.map((c) => c[0])).toEqual(["/api/v1/projects", "/api/v1/auth/refresh", "/api/v1/projects"]);
    // The replay carries the refreshed token, not the expired one.
    expect(fetchMock.mock.calls[2][1].headers.Authorization).toBe("Bearer fresh");
  });

  it("gives up and signals auth-lost when the refresh itself fails", async () => {
    const authLost = vi.fn();
    setAuthLostHandler(authLost);
    fetchMock.mockResolvedValueOnce(jsonResponse(401, { status: false, message: "expired" })).mockResolvedValueOnce(jsonResponse(401, { status: false, message: "no session" }));

    const body = await api("/projects");

    expect(authLost).toHaveBeenCalledOnce();
    expect(body.status).toBe(false);
  });

  it("never tries to refresh the auth endpoints themselves", async () => {
    fetchMock.mockResolvedValue(jsonResponse(401, { status: false, message: "Invalid email or password." }));

    await api("/auth/token", { method: "POST", body: "{}" });

    expect(fetchMock).toHaveBeenCalledOnce();
  });

  it("shares one refresh across concurrent 401s", async () => {
    setAccessToken("expired");
    fetchMock.mockImplementation((url: string) => {
      if (url.endsWith("/auth/refresh")) return Promise.resolve(jsonResponse(200, { status: true, message: "ok", data: { access: "fresh" } }));
      const authorization = fetchMock.mock.calls.at(-1)?.[1]?.headers?.Authorization;
      return Promise.resolve(authorization === "Bearer fresh" ? jsonResponse(200, { status: true, message: "ok", data: {} }) : jsonResponse(401, { status: false, message: "expired" }));
    });

    await Promise.all([api("/projects"), api("/communities"), api("/reports")]);

    expect(fetchMock.mock.calls.filter(([url]) => String(url).endsWith("/auth/refresh"))).toHaveLength(1);
  });

  it("names the HTTP status when the body is not JSON, rather than blaming the network", async () => {
    // A Django 500 serves an HTML page. Reporting that as "Network error" cost a
    // whole round of user testing: the tester could not tell a server crash from a
    // button that does nothing.
    vi.spyOn(console, "error").mockImplementation(() => {});
    fetchMock.mockResolvedValue({
      status: 500,
      json: async () => {
        throw new SyntaxError("Unexpected token < in JSON");
      },
    } as unknown as Response);

    const body = await api("/projects", { skipAuthRetry: true });

    expect(body.status).toBe(false);
    expect(body.message).toContain("500");
    expect(body.error_code).toBe("NON_JSON_RESPONSE");
  });

  it("does not log an error for a 4xx whose body could not be read", async () => {
    // An anonymous visitor's /auth/me 401 lands here on every cold start: `onAuthLost`
    // redirects and the body read is cancelled. Normal, and the e2e suite asserts a
    // clean console — a gate that cries wolf on every boot stops being a gate.
    const consoleError = vi.spyOn(console, "error").mockImplementation(() => {});
    fetchMock.mockResolvedValue({
      status: 401,
      json: async () => {
        throw new TypeError("Failed to fetch");
      },
    } as unknown as Response);

    const body = await api("/auth/me", { skipAuthRetry: true });

    expect(body.status).toBe(false);
    expect(body.message).toContain("401");
    expect(consoleError).not.toHaveBeenCalled();
  });

  it("still says network error when there is no HTTP status to report", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    fetchMock.mockResolvedValue({
      status: 0,
      json: async () => {
        throw new SyntaxError("Unexpected end of JSON input");
      },
    } as unknown as Response);

    const body = await api("/projects", { skipAuthRetry: true });

    expect(body).toEqual({ status: false, message: "Network error", data: null });
  });
});
