import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import api, { setAccessToken } from "./api";
import {
  AMBIGUOUS_KEY,
  CHANNEL_NAME,
  DEADLINE_MS,
  LOCK_NAME,
  MESSAGE_KEY,
  REFRESH_URL,
  SessionUncertainError,
  clock,
  currentEpoch,
  endSession,
  onSessionMessage,
  refreshSession,
  resetSessionStateForTests,
  type SessionMessage,
} from "./session";
import { fakeLocks, fakeServer, fakeStorage, ok, type Call, type Reply } from "../test/fakes";

const BUSY: Reply = { status: 503, data: { code: "refresh_busy" } };
const realSleep = clock.sleep;
let storage: Storage;
let start: number;

function useServer(handler: (call: Call) => Reply) {
  const server = fakeServer(handler);
  api.defaults.adapter = server.adapter;
  return server;
}

// Replies from a list, in order; the last one repeats.
function replies(...list: Reply[]) {
  let index = 0;
  return () => list[Math.min(index++, list.length - 1)];
}

function settle<T>(promise: Promise<T>) {
  const state: { value?: T; error?: unknown; done: boolean } = { done: false };
  promise.then(
    (value) => Object.assign(state, { value, done: true }),
    (error: unknown) => Object.assign(state, { error, done: true }),
  );
  return state;
}

const advance = (ms: number) => vi.advanceTimersByTimeAsync(ms);
const elapsed = (call: Call) => (call.at - start) / 1000;
const authHeader = () => api.defaults.headers.common.Authorization;
// BroadcastChannel delivers on a later turn of the (real) event loop.
const realImmediate = (globalThis as unknown as { setImmediate: (callback: () => void) => void })
  .setImmediate;
const flushMessages = async () => {
  for (let i = 0; i < 5; i++) await new Promise<void>((resolve) => realImmediate(resolve));
};

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "Date"] });
  vi.setSystemTime(new Date("2026-12-15T12:00:00Z"));
  start = Date.now();
  storage = fakeStorage();
  vi.stubGlobal("localStorage", storage);
  vi.stubGlobal("navigator", { locks: fakeLocks() });
  resetSessionStateForTests();
  setAccessToken("old-access");
  clock.sleep = realSleep;
});

afterEach(() => {
  resetSessionStateForTests();
  vi.unstubAllGlobals();
  vi.useRealTimers();
  clock.sleep = realSleep;
  setAccessToken(null);
});

describe("constants", () => {
  it("keeps the client deadline below the server's 120 s repeat window", () => {
    expect(DEADLINE_MS).toBeLessThan(120_000);
  });
});

describe("single flight and the Web Lock", () => {
  it("shares one refresh within the tab and uses the lock", async () => {
    const server = useServer(() => ok("new-access"));
    const locks = navigator.locks as unknown as ReturnType<typeof fakeLocks>;

    const [a, b] = await Promise.all([refreshSession(), refreshSession()]);

    expect(a).toBe("new-access");
    expect(b).toBe("new-access");
    expect(server.calls).toHaveLength(1);
    expect(server.calls[0].url).toBe(REFRESH_URL);
    expect(locks.requests).toEqual([LOCK_NAME]);
    expect(authHeader()).toBe("Bearer new-access");
  });

  it("sends no refresh without the Web Locks API (fail closed)", async () => {
    vi.stubGlobal("navigator", {});
    const server = useServer(() => ok("no-locks"));

    const [a, b] = await Promise.all([refreshSession(), refreshSession()]);

    expect([a, b]).toEqual([null, null]);
    expect(server.calls).toHaveLength(0);
  });

  it("starts a new refresh after the previous one finished", async () => {
    const server = useServer(() => ok("again"));
    await refreshSession();
    await refreshSession();
    expect(server.calls).toHaveLength(2);
  });
});

describe("absolute deadline", () => {
  it("times out attempts at 15 s, waits out the quarantine, and never starts after 90 s", async () => {
    const server = useServer(() => "hang");
    const result = settle(refreshSession());

    await advance(DEADLINE_MS + 60_000);

    expect(result.error).toBeInstanceOf(SessionUncertainError);
    // t=0 times out at 15 s; the next attempt waits for marker + 30 s = 45 s;
    // it times out at 60 s; marker + 30 s = 90 s is the deadline: no attempt.
    expect(server.calls.map(elapsed)).toEqual([0, 45]);
    expect(server.calls.every((call) => call.at < start + DEADLINE_MS)).toBe(true);
  });

  it("bounds the final attempt by the time left and does not start a retry that would pass the deadline", async () => {
    // A slow first attempt, then busy answers, then a hanging last attempt.
    let calls = 0;
    const server = useServer(() => {
      calls += 1;
      if (calls === 1) return "network";
      return calls < 7 ? BUSY : "hang"; // the 7th attempt (85 s) hangs
    });
    storage.setItem(AMBIGUOUS_KEY, "0"); // ignored: stale
    const result = settle(refreshSession());

    await advance(DEADLINE_MS - 1);
    expect(result.done).toBe(false);      // the 85 s attempt is still running
    await advance(1);
    expect(result.done).toBe(true);       // abandoned at exactly 90 s (5 s timeout, not 15 s)
    await advance(60_000);

    expect(result.error).toBeInstanceOf(SessionUncertainError);
    const times = server.calls.map(elapsed);
    // network at 0 (marker): backoff 1 s, quarantine to 30 s; then busy with backoff 3, 7, 15, 15, 15.
    expect(times).toEqual([0, 30, 33, 40, 55, 70, 85]);
    // The last attempt (85 s) had 5 s left: it was abandoned at 90 s, not 100 s,
    // and no retry was started for 85 + 15 >= 90.
    expect(Math.max(...times)).toBeLessThan(DEADLINE_MS / 1000);
  });

  it("ends as uncertain without starting a retry when the backoff would pass the deadline", async () => {
    const server = useServer(replies(...Array(5).fill(BUSY)));
    const result = settle(refreshSession());

    // Busy at 0, 1, 4, 11, 26, 41, 56, 71, 86? No: 71 + 15 = 86 < 90 runs; 86 + 15 >= 90 stops.
    await advance(DEADLINE_MS + 60_000);

    expect(result.error).toBeInstanceOf(SessionUncertainError);
    expect(server.calls.map(elapsed)).toEqual([0, 1, 4, 11, 26, 41, 56, 71, 86]);
  });

  it("is not stretched by timers that fire late", async () => {
    clock.sleep = (ms) => realSleep(ms + 20_000); // throttled background tab
    const server = useServer(() => BUSY);
    const result = settle(refreshSession());

    await advance(5 * DEADLINE_MS);

    expect(result.error).toBeInstanceOf(SessionUncertainError);
    expect(server.calls.every((call) => call.at < start + DEADLINE_MS)).toBe(true);
  });

  it("does not end the session or broadcast when the deadline passes", async () => {
    useServer(() => "network");
    const tabB = new BroadcastChannel(CHANNEL_NAME);
    const seen: unknown[] = [];
    tabB.onmessage = (event) => seen.push(event.data);
    const local: SessionMessage[] = [];
    onSessionMessage((message) => local.push(message));
    const epochBefore = currentEpoch();

    const result = settle(refreshSession());
    await advance(DEADLINE_MS + 60_000);
    await flushMessages();
    tabB.close();

    expect(result.error).toBeInstanceOf(SessionUncertainError);
    expect(seen).toEqual([]);
    expect(local).toEqual([]);
    expect(currentEpoch()).toBe(epochBefore);
    expect(authHeader()).toBe("Bearer old-access");
  });
});

describe("definitive outcomes", () => {
  it("ends the session once on 401, for every caller", async () => {
    const server = useServer(() => ({ status: 401, data: { code: "unauthorized" } }));
    const local: SessionMessage[] = [];
    onSessionMessage((message, source) => {
      if (source === "local") local.push(message);
    });

    const [a, b] = await Promise.all([refreshSession(), refreshSession()]);

    expect([a, b]).toEqual([null, null]);
    expect(server.calls).toHaveLength(1);
    expect(local).toEqual([{ type: "session-ended" }]);
    expect(authHeader()).toBeUndefined();
    expect(storage.getItem(AMBIGUOUS_KEY)).toBeNull();
  });

  it("does not retry a 403", async () => {
    const server = useServer(() => ({ status: 403 }));
    const result = settle(refreshSession());
    await advance(1_000);

    expect(result.error).toBeTruthy();
    expect(result.error).not.toBeInstanceOf(SessionUncertainError);
    expect(server.calls).toHaveLength(1);
    expect(storage.getItem(AMBIGUOUS_KEY)).toBeNull();
  });

  it("treats a 200 (with or without a new cookie) as success", async () => {
    useServer(() => ok("k-reached"));
    expect(await refreshSession()).toBe("k-reached");
  });

  it("retries refresh_busy without recording a marker", async () => {
    const server = useServer(replies(BUSY, ok("after-busy")));
    const result = settle(refreshSession());
    await advance(1_000);

    expect(result.value).toBe("after-busy");
    expect(server.calls.map(elapsed)).toEqual([0, 1]);
    expect(storage.getItem(AMBIGUOUS_KEY)).toBeNull();
  });
});

describe("ambiguous outcomes and the quarantine marker", () => {
  it("records a timeout and waits until marker + 30 s before the next attempt", async () => {
    const server = useServer(replies("hang", ok("after-timeout")));
    const result = settle(refreshSession());

    await advance(15_000);
    expect(storage.getItem(AMBIGUOUS_KEY)).toBe(String(start + 15_000));
    await advance(29_999);
    expect(server.calls).toHaveLength(1);
    await advance(1);

    expect(server.calls.map(elapsed)).toEqual([0, 45]);
    expect(result.value).toBe("after-timeout");
  });

  it.each([
    ["a network failure", "network" as Reply],
    ["429", { status: 429 } as Reply],
    ["503 without refresh_busy", { status: 503, data: { code: "service_unavailable" } } as Reply],
    ["502", { status: 502 } as Reply],
    ["500", { status: 500 } as Reply],
  ])("records %s and retries after the quarantine", async (_name, reply) => {
    const server = useServer(replies(reply, ok("recovered")));
    const result = settle(refreshSession());

    await advance(30_000);

    expect(storage.getItem(AMBIGUOUS_KEY)).toBe(String(start));
    expect(server.calls.map(elapsed)).toEqual([0, 30]);
    expect(result.value).toBe("recovered");
  });

  it("discards a late response to an abandoned attempt", async () => {
    let first: Call | undefined;
    useServer((call) => {
      if (!first) {
        first = call;
        return "hang";
      }
      return "hang";
    });
    const result = settle(refreshSession());
    await advance(15_000);                 // first attempt abandoned
    first!.release(ok("late"));            // its response arrives anyway
    await advance(1);

    expect(authHeader()).toBe("Bearer old-access");
    expect(storage.getItem(AMBIGUOUS_KEY)).toBe(String(start + 15_000));
    expect(result.done).toBe(false);
  });

  it("waits out a marker recorded by another tab 10 s ago", async () => {
    storage.setItem(AMBIGUOUS_KEY, String(start - 10_000)); // tab A
    const server = useServer(() => ok("tab-b"));
    const result = settle(refreshSession());

    await advance(19_999);
    expect(server.calls).toHaveLength(0);
    await advance(1);

    expect(server.calls.map(elapsed)).toEqual([20]);
    expect(result.value).toBe("tab-b");
  });

  it.each([
    ["older than 30 s", -30_000],
    ["in the future", 60_000],
  ])("ignores a marker %s", async (_name, offset) => {
    storage.setItem(AMBIGUOUS_KEY, String(start + offset));
    const server = useServer(() => ok("no-wait"));

    expect(await refreshSession()).toBe("no-wait");
    expect(server.calls.map(elapsed)).toEqual([0]);
  });

  it("caps the quarantine wait at the deadline", async () => {
    const server = useServer(() => "hang");
    const result = settle(refreshSession());
    await advance(DEADLINE_MS);
    expect(result.error).toBeInstanceOf(SessionUncertainError);
    expect(Date.now() - start).toBeLessThanOrEqual(DEADLINE_MS);
    expect(server.calls.length).toBeGreaterThan(0);
  });
});

describe("session epoch", () => {
  it("discards a refresh that completes after logout", async () => {
    let pending: Call | undefined;
    useServer((call) => {
      pending = call;
      return "hang";
    });
    const result = settle(refreshSession());
    await advance(10);

    endSession("logout");
    pending!.release(ok("too-late"));
    await advance(10);

    expect(result.value).toBeNull();
    expect(authHeader()).toBeUndefined();
  });
});

describe("cross-tab messages", () => {
  it("broadcasts logout to other tabs without tokens", async () => {
    const tabB = new BroadcastChannel(CHANNEL_NAME);
    const seen: unknown[] = [];
    tabB.onmessage = (event) => seen.push(event.data);

    endSession("logout");
    await flushMessages();
    tabB.close();

    expect(seen).toEqual([{ type: "logout" }]);
  });

  it("applies logout, session end and login from another tab", async () => {
    const messages: [SessionMessage, string][] = [];
    onSessionMessage((message, source) => messages.push([message, source]));
    const tabA = new BroadcastChannel(CHANNEL_NAME);
    const epoch = currentEpoch();

    tabA.postMessage({ type: "session-ended" });
    tabA.postMessage({ type: "login", userId: 7 });
    tabA.postMessage({ type: "login", userId: "x" }); // malformed: ignored
    tabA.postMessage({ type: "something-else" });
    await flushMessages();
    tabA.close();

    expect(messages).toEqual([
      [{ type: "session-ended" }, "remote"],
      [{ type: "login", userId: 7 }, "remote"],
    ]);
    expect(currentEpoch()).toBe(epoch + 1);
    expect(authHeader()).toBeUndefined();
  });

  it("falls back to storage events without BroadcastChannel", async () => {
    vi.stubGlobal("BroadcastChannel", undefined);
    let storageHandler: ((event: StorageEvent) => void) | undefined;
    vi.stubGlobal("addEventListener", (type: string, handler: (event: StorageEvent) => void) => {
      if (type === "storage") storageHandler = handler;
    });
    vi.stubGlobal("removeEventListener", () => undefined);
    resetSessionStateForTests();
    const messages: SessionMessage[] = [];
    onSessionMessage((message, source) => {
      if (source === "remote") messages.push(message);
    });

    endSession("logout");
    const written = JSON.parse(storage.getItem(MESSAGE_KEY)!);
    expect(written.message).toEqual({ type: "logout" });
    expect(JSON.stringify(written)).not.toContain("access");

    storageHandler!({
      key: MESSAGE_KEY,
      newValue: JSON.stringify({ message: { type: "login", userId: 3 }, nonce: "n" }),
    } as StorageEvent);
    storageHandler!({ key: "other", newValue: "{}" } as StorageEvent);
    storageHandler!({ key: MESSAGE_KEY, newValue: "not json" } as StorageEvent);

    expect(messages).toEqual([{ type: "login", userId: 3 }]);
  });
});
