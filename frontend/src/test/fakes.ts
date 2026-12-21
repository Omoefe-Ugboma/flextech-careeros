// Test fakes for the session and API tests (Node environment).

import {
  AxiosError,
  AxiosHeaders,
  type AxiosAdapter,
  type AxiosResponse,
  type InternalAxiosRequestConfig,
} from "axios";

export type Reply =
  | { status: number; data?: unknown; headers?: Record<string, string> }
  | "network" // no response (connection reset, DNS, offline)
  | "hang"; // never answers until aborted (or released by the test)

export interface Call {
  at: number; // Date.now() when sent
  url: string;
  authorization: string | null;
  config: InternalAxiosRequestConfig;
  // For "hang": deliver a late reply.
  release: (reply: Exclude<Reply, "hang">) => void;
}

function respond(
  config: InternalAxiosRequestConfig,
  reply: Exclude<Reply, "hang">,
): Promise<AxiosResponse> {
  if (reply === "network") {
    return Promise.reject(
      new AxiosError("Network Error", AxiosError.ERR_NETWORK, config, {}),
    );
  }
  const response: AxiosResponse = {
    data: reply.data ?? {},
    status: reply.status,
    statusText: "",
    headers: reply.headers ?? {},
    config,
  };
  if (reply.status >= 200 && reply.status < 300) return Promise.resolve(response);
  return Promise.reject(
    new AxiosError(
      `Request failed with status code ${reply.status}`,
      AxiosError.ERR_BAD_RESPONSE,
      config,
      {},
      response,
    ),
  );
}

// An axios adapter acting as the server: `handler` decides each reply.
export function fakeServer(handler: (call: Call) => Reply) {
  const calls: Call[] = [];

  const adapter: AxiosAdapter = (config) =>
    new Promise<AxiosResponse>((resolve, reject) => {
      const headers = AxiosHeaders.from(config.headers);
      let done = false;
      const finish = (reply: Exclude<Reply, "hang">) => {
        if (done) return;
        done = true;
        respond(config, reply).then(resolve, reject);
      };
      const call: Call = {
        at: Date.now(),
        url: config.url ?? "",
        authorization: (headers.get("Authorization") as string | undefined) ?? null,
        config,
        release: finish,
      };
      calls.push(call);

      config.signal?.addEventListener?.("abort", () => {
        if (done) return;
        done = true;
        reject(new AxiosError("canceled", AxiosError.ERR_CANCELED, config));
      });

      const reply = handler(call);
      if (reply !== "hang") finish(reply);
    });

  return { adapter, calls };
}

export function fakeStorage(): Storage {
  const data = new Map<string, string>();
  return {
    get length() {
      return data.size;
    },
    clear: () => data.clear(),
    getItem: (key) => data.get(key) ?? null,
    key: (index) => [...data.keys()][index] ?? null,
    removeItem: (key) => {
      data.delete(key);
    },
    setItem: (key, value) => {
      data.set(key, String(value));
    },
  };
}

// localStorage that can be made to throw, as when the browser blocks site
// data (SecurityError) or storage is full.
export function breakableStorage() {
  const inner = fakeStorage();
  const state = { readable: true, writable: true };
  const blocked = (): never => {
    throw new DOMException("The operation is insecure.", "SecurityError");
  };
  const storage: Storage = {
    get length() {
      return state.readable ? inner.length : blocked();
    },
    clear: () => (state.writable ? inner.clear() : blocked()),
    getItem: (key) => (state.readable ? inner.getItem(key) : blocked()),
    key: (index) => (state.readable ? inner.key(index) : blocked()),
    removeItem: (key) => (state.writable ? inner.removeItem(key) : blocked()),
    setItem: (key, value) => (state.writable ? inner.setItem(key, value) : blocked()),
  };
  return { storage, state };
}

// A Web Locks fake that runs callbacks one at a time, like the real one.
export function fakeLocks() {
  let tail: Promise<unknown> = Promise.resolve();
  const requests: string[] = [];
  return {
    requests,
    request<T>(name: string, callback: () => Promise<T>): Promise<T> {
      requests.push(name);
      const run = tail.then(callback, callback);
      tail = run.catch(() => undefined);
      return run;
    },
  };
}

export const ok = (token: string): { status: number; data: unknown } => ({
  status: 200,
  data: { access_token: token, token_type: "bearer" },
});

// A fake auth server plus the browser's cookie jar, for multi-tab tests.
// The refresh cookie is stored when a response is DELIVERED, as a browser
// does; a held response delivers (and sets its cookie) only when released.
// Sessions are families: one live token per family, like the backend.
export function fakeAuthServer() {
  const jar: { cookie: string | null } = { cookie: null };
  const families = new Map<string, { userId: number; live: string; revoked: boolean }>();
  const tokenFamily = new Map<string, string>();
  const accessUser = new Map<string, number>();
  const log: string[] = [];
  const held = new Map<string, Call[]>();
  const holdNext = new Set<string>();
  const failNext = new Map<string, number>();
  let counter = 0;

  function issue(familyId: string, userId: number) {
    counter += 1;
    const cookie = `rt-u${userId}-${counter}`;
    const access = `at-u${userId}-${counter}`;
    families.get(familyId)!.live = cookie;
    tokenFamily.set(cookie, familyId);
    accessUser.set(access, userId);
    return { cookie, access };
  }

  function signInDirect(userId: number) {
    const familyId = `f${families.size + 1}`;
    families.set(familyId, { userId, live: "", revoked: false });
    const { cookie, access } = issue(familyId, userId);
    jar.cookie = cookie;
    return access;
  }

  // What the server answers, plus the Set-Cookie applied on delivery.
  function handle(call: Call): { reply: Exclude<Reply, "hang">; setCookie?: string | null } {
    const path = call.url.replace(/^.*\/api\/v1/, "");
    const sentCookie = (call.config as { sentCookie?: string | null }).sentCookie ?? null;
    const failure = failNext.get(path);
    if (failure !== undefined) {
      failNext.delete(path);
      return { reply: { status: failure, data: { detail: "Internal server error" } } };
    }
    if (path === "/auth/login") {
      const userId = Number((JSON.parse(String(call.config.data)) as { userId: number }).userId);
      const familyId = `f${families.size + 1}`;
      families.set(familyId, { userId, live: "", revoked: false });
      const { cookie, access } = issue(familyId, userId);
      return { reply: ok(access), setCookie: cookie };
    }
    if (path === "/auth/refresh") {
      const familyId = sentCookie ? tokenFamily.get(sentCookie) : undefined;
      const family = familyId ? families.get(familyId) : undefined;
      if (!family || family.revoked || family.live !== sentCookie) {
        return { reply: { status: 401 }, setCookie: null };
      }
      const { cookie, access } = issue(familyId!, family.userId);
      return { reply: ok(access), setCookie: cookie };
    }
    if (path === "/auth/logout") {
      const familyId = sentCookie ? tokenFamily.get(sentCookie) : undefined;
      if (familyId) families.get(familyId)!.revoked = true;
      return { reply: { status: 204 }, setCookie: null };
    }
    if (path === "/auth/me") {
      const token = call.authorization?.replace("Bearer ", "") ?? "";
      const userId = accessUser.get(token);
      return userId ? { reply: { status: 200, data: { id: userId } } } : { reply: { status: 401 } };
    }
    return { reply: { status: 404 } };
  }

  function respondTo(call: Call) {
    const { reply, setCookie } = handle(call);
    // The browser stores the cookie as the response arrives.
    const deliver = () => {
      if (setCookie !== undefined) jar.cookie = setCookie;
      log.push(`deliver ${call.url.replace(/^.*\/api\/v1/, "")}`);
      call.release(reply);
    };
    return deliver;
  }

  const server = fakeServer((call) => {
    // The browser attaches the cookie as the request is sent.
    (call.config as { sentCookie?: string | null }).sentCookie = jar.cookie;
    const path = call.url.replace(/^.*\/api\/v1/, "");
    log.push(`send ${path}`);
    if (holdNext.has(path)) {
      holdNext.delete(path);
      const deliver = respondTo(call); // processed now, delivered later
      held.set(path, [...(held.get(path) ?? []), { ...call, release: () => deliver() }]);
      return "hang";
    }
    queueMicrotask(respondTo(call));
    return "hang";
  });

  return {
    adapter: server.adapter,
    jar,
    log,
    signInDirect,
    // Hold the next request to this path (e.g. "/auth/refresh").
    hold: (path: string) => holdNext.add(path),
    // Answer the next request to this path with this HTTP status.
    failNext: (path: string, status: number) => failNext.set(path, status),
    // Sessions (families) the server would still refresh, per user.
    liveFamilies: (userId: number) =>
      [...families.values()].filter((f) => f.userId === userId && !f.revoked).length,
    release: (path: string) => {
      const call = held.get(path)?.shift();
      if (!call) throw new Error(`nothing held for ${path}`);
      call.release({ status: 0 });
    },
    userOfCookie: () => {
      const familyId = jar.cookie ? tokenFamily.get(jar.cookie) : undefined;
      const family = familyId ? families.get(familyId) : undefined;
      return family && !family.revoked && family.live === jar.cookie ? family.userId : null;
    },
    userOfAccess: (header: unknown) =>
      typeof header === "string" ? accessUser.get(header.replace("Bearer ", "")) ?? null : null,
    familyRevoked: (userId: number) =>
      [...families.values()].filter((f) => f.userId === userId).every((f) => f.revoked),
  };
}
