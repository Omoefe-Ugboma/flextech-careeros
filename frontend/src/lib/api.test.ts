import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import api, { setAccessToken } from "./api";
import { REFRESH_URL, resetSessionStateForTests } from "./session";
import { fakeLocks, fakeServer, fakeStorage, ok, type Call, type Reply } from "../test/fakes";

const CANDIDATES = "/api/v1/candidates";
const UNAUTHORIZED: Reply = { status: 401, data: { code: "unauthorized" } };

function useServer(handler: (call: Call) => Reply) {
  const server = fakeServer(handler);
  api.defaults.adapter = server.adapter;
  return server;
}

const refreshCalls = (calls: Call[]) => calls.filter((call) => call.url === REFRESH_URL);

beforeEach(() => {
  vi.stubGlobal("localStorage", fakeStorage());
  vi.stubGlobal("navigator", { locks: fakeLocks() });
  resetSessionStateForTests();
  setAccessToken("expired-access");
});

afterEach(() => {
  resetSessionStateForTests();
  vi.unstubAllGlobals();
  setAccessToken(null);
});

describe("401 interceptor", () => {
  it("refreshes once and retries the request with the new token", async () => {
    const server = useServer((call) => {
      if (call.url === REFRESH_URL) return ok("fresh-access");
      return call.authorization === "Bearer fresh-access" ? { status: 200, data: ["ok"] } : UNAUTHORIZED;
    });

    const response = await api.post(CANDIDATES, { name: "Test" });

    expect(response.data).toEqual(["ok"]);
    expect(server.calls.map((call) => [call.url, call.authorization])).toEqual([
      [CANDIDATES, "Bearer expired-access"],
      [REFRESH_URL, "Bearer expired-access"],
      [CANDIDATES, "Bearer fresh-access"],
    ]);
  });

  it("shares one refresh between concurrent 401s", async () => {
    const server = useServer((call) => {
      if (call.url === REFRESH_URL) return ok("fresh-access");
      return call.authorization === "Bearer fresh-access" ? { status: 200 } : UNAUTHORIZED;
    });

    await Promise.all([api.get(CANDIDATES), api.get("/api/v1/jobs"), api.get("/api/v1/me-anything")]);

    expect(refreshCalls(server.calls)).toHaveLength(1);
  });

  it("does not retry a second 401 (no loop)", async () => {
    const server = useServer((call) => (call.url === REFRESH_URL ? ok("fresh-access") : UNAUTHORIZED));

    await expect(api.get(CANDIDATES)).rejects.toMatchObject({ response: { status: 401 } });
    expect(server.calls.map((call) => call.url)).toEqual([CANDIDATES, REFRESH_URL, CANDIDATES]);
  });

  it("does not refresh for a request without an access token", async () => {
    setAccessToken(null);
    const server = useServer(() => UNAUTHORIZED);

    await expect(api.get(CANDIDATES)).rejects.toMatchObject({ response: { status: 401 } });
    expect(refreshCalls(server.calls)).toHaveLength(0);
  });

  it.each(["/api/v1/auth/login", "/api/v1/auth/me", REFRESH_URL])(
    "does not refresh for the auth endpoint %s",
    async (url) => {
      const server = useServer(() => UNAUTHORIZED);

      await expect(api.post(url)).rejects.toMatchObject({ response: { status: 401 } });
      expect(server.calls).toHaveLength(1);
    },
  );

  it("does not refresh on 403", async () => {
    const server = useServer(() => ({ status: 403 }));

    await expect(api.get(CANDIDATES)).rejects.toMatchObject({ response: { status: 403 } });
    expect(server.calls).toHaveLength(1);
  });

  it("returns the original 401 when the session has ended", async () => {
    const server = useServer(() => UNAUTHORIZED);

    await expect(api.get(CANDIDATES)).rejects.toMatchObject({ response: { status: 401 } });
    expect(server.calls.map((call) => call.url)).toEqual([CANDIDATES, REFRESH_URL]);
    expect(api.defaults.headers.common.Authorization).toBeUndefined();
  });
});
