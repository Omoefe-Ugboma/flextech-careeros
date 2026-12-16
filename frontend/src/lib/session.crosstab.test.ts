// Cross-tab sign-in versus a refresh already in flight (Phase 3.7 review).
//
// Each "tab" is a fresh copy of lib/session.ts and lib/api.ts (separate
// module state, as in separate browser tabs). The tabs share what a
// browser shares between tabs: the cookie jar (in the fake server),
// localStorage, Web Locks and BroadcastChannel.

import axios, { type AxiosError } from "axios";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { breakableStorage, fakeAuthServer, fakeLocks, fakeStorage } from "../test/fakes";

type SessionModule = typeof import("./session");
type Tab = { session: SessionModule; api: (typeof import("./api"))["default"]; name: string };

const USER_A = 1;
const USER_B = 2;
let server: ReturnType<typeof fakeAuthServer>;
const tabs: Tab[] = [];

async function openTab(name: string): Promise<Tab> {
  vi.resetModules();
  const session = await import("./session");
  const api = (await import("./api")).default;
  api.defaults.adapter = server.adapter;
  // Subscribe now, as AuthContext does on mount.
  session.onSessionMessage(() => undefined);
  const tab = { session, api, name };
  tabs.push(tab);
  return tab;
}

// BroadcastChannel delivers on a later turn of the event loop.
const nextTurn = (globalThis as unknown as { setImmediate: (callback: () => void) => void }).setImmediate;
const flush = async () => {
  for (let i = 0; i < 10; i++) await new Promise<void>((resolve) => nextTurn(resolve));
};

const accessUserOf = (tab: Tab) => server.userOfAccess(tab.api.defaults.headers.common.Authorization);

// What AuthContext.login does, through the session module.
function signIn(tab: Tab, userId: number): Promise<number> {
  const run = async () => {
    const response = await tab.api.post<{ access_token: string }>("/api/v1/auth/login", { userId });
    tab.session.startSession(response.data.access_token);
    try {
      const me = await tab.api.get<{ id: number }>("/api/v1/auth/me");
      tab.session.announceLogin(me.data.id);
      return me.data.id;
    } catch (error) {
      await tab.session.abandonSignIn();
      throw error;
    }
  };
  return tab.session.signInExclusively(run);
}

// Tab A shows user A, restored from A's cookie.
async function tabShowingUserA(): Promise<Tab> {
  const access = server.signInDirect(USER_A);
  const tabA = await openTab("A");
  tabA.session.startSession(access);
  tabA.session.setSessionUser(USER_A);
  return tabA;
}

beforeEach(() => {
  server = fakeAuthServer();
  vi.stubGlobal("localStorage", fakeStorage());
  vi.stubGlobal("navigator", { locks: fakeLocks() });
});

afterEach(() => {
  for (const tab of tabs.splice(0)) tab.session.resetSessionStateForTests();
  vi.unstubAllGlobals();
});

describe("sign-in in tab B while tab A's refresh is in flight", () => {
  it("with Web Locks: the sign-in waits, so the old response can't land after it", async () => {
    const tabA = await tabShowingUserA();
    const tabB = await openTab("B");

    server.hold("/auth/refresh");
    const oldRefresh = tabA.session.refreshSession(); // sent with A's cookie
    await flush();
    const signedIn = signIn(tabB, USER_B);
    await flush();
    // Tab B's login is not sent while tab A's refresh holds the lock.
    expect(server.log).toEqual(["send /auth/refresh"]);

    server.release("/auth/refresh"); // A's response (A's new cookie) arrives first
    expect(await oldRefresh).not.toBeNull();
    expect(await signedIn).toBe(USER_B);
    await flush();

    expect(server.log).toEqual([
      "send /auth/refresh",
      "deliver /auth/refresh",
      "send /auth/login",
      "deliver /auth/login",
      "send /auth/me",
      "deliver /auth/me",
    ]);
    // The cookie is B's; tab A dropped A's access token on B's sign-in.
    expect(server.userOfCookie()).toBe(USER_B);
    expect(tabA.api.defaults.headers.common.Authorization).toBeUndefined();

    // Tab A picks the session up again (AuthContext does this on the message).
    await tabA.session.refreshSession();
    expect(accessUserOf(tabA)).toBe(USER_B);
    expect(accessUserOf(tabB)).toBe(USER_B);
    expect(server.userOfCookie()).toBe(USER_B);
  });
});

describe("login messages from another tab", () => {
  it("drop this tab's access token when a different user signed in", async () => {
    const tabA = await tabShowingUserA();
    const tabB = await openTab("B");
    await signIn(tabB, USER_B);
    await flush();
    expect(tabA.api.defaults.headers.common.Authorization).toBeUndefined();
  });

  it("keep it when the same user signed in again", async () => {
    const tabA = await tabShowingUserA();
    const tabB = await openTab("B");
    await signIn(tabB, USER_A);
    await flush();
    expect(accessUserOf(tabA)).toBe(USER_A);
  });
});

describe("sign-in and refresh in the same tab", () => {
  it("a refresh queued just after a sign-in waits for it, without deadlock", async () => {
    const tabA = await tabShowingUserA();
    const signedIn = signIn(tabA, USER_B);
    const refreshed = tabA.session.refreshSession(); // queued behind the sign-in
    const settled = await Promise.race([
      Promise.all([signedIn, refreshed]).then(() => "settled"),
      new Promise((resolve) => setTimeout(() => resolve("deadlocked"), 1_000)),
    ]);
    expect(settled).toBe("settled");
    expect(server.log.slice(0, 2)).toEqual(["send /auth/login", "deliver /auth/login"]);
    expect(accessUserOf(tabA)).toBe(USER_B);
    expect(server.userOfCookie()).toBe(USER_B);
  });
});

describe("sign-in succeeds but loading the user fails (review V2, finding 1)", () => {
  it("the new session is revoked, the cookie cleared and every tab told", async () => {
    const tabA = await tabShowingUserA();
    const tabB = await openTab("B");
    const messagesInA: string[] = [];
    const messagesInB: string[] = [];
    tabA.session.onSessionMessage((message) => messagesInA.push(message.type));
    tabB.session.onSessionMessage((message) => messagesInB.push(message.type));

    server.failNext("/auth/me", 500);
    const failure = await signIn(tabB, USER_B).then(
      () => null,
      (error: unknown) => error,
    );
    await flush();

    // The caller gets the original error: the failed /me (500), not one
    // from the clean-up.
    expect(axios.isAxiosError(failure)).toBe(true);
    expect((failure as AxiosError).response?.status).toBe(500);
    expect((failure as AxiosError).config?.url).toBe("/api/v1/auth/me");

    // The new session was revoked on the server, with the new cookie, and
    // the browser's cookie cleared.
    expect(server.log).toEqual([
      "send /auth/login",
      "deliver /auth/login",
      "send /auth/me",
      "deliver /auth/me",
      "send /auth/logout",
      "deliver /auth/logout",
    ]);
    expect(server.liveFamilies(USER_B)).toBe(0);
    expect(server.jar.cookie).toBeNull();

    // No tab keeps any access token; both tabs heard the session end; no
    // login was ever announced.
    expect(tabB.api.defaults.headers.common.Authorization).toBeUndefined();
    expect(tabA.api.defaults.headers.common.Authorization).toBeUndefined();
    expect(messagesInB).toEqual(["session-ended"]);
    expect(messagesInA).toEqual(["session-ended"]);

    // A later refresh in either tab finds no session: nothing to restore.
    expect(await tabA.session.refreshSession()).toBeNull();
    expect(await tabB.session.refreshSession()).toBeNull();
    expect(accessUserOf(tabA)).toBeNull();
    expect(accessUserOf(tabB)).toBeNull();
  });

  it("a successful sign-in is unchanged: no logout, the session stays", async () => {
    const tabB = await openTab("B");
    expect(await signIn(tabB, USER_B)).toBe(USER_B);
    expect(server.log).not.toContain("send /auth/logout");
    expect(server.liveFamilies(USER_B)).toBe(1);
    expect(server.userOfCookie()).toBe(USER_B);
    expect(accessUserOf(tabB)).toBe(USER_B);
  });
});

describe("with Web Locks: sign-in and refresh are serialised in both orders (review V5)", () => {
  it.each([
    ["the login request is pending", "/auth/login", ["send /auth/login"]],
    ["/auth/me is pending", "/auth/me", ["send /auth/login", "deliver /auth/login", "send /auth/me"]],
  ])("a refresh requested while %s waits for the whole sign-in", async (_label, heldPath, logWhileHeld) => {
    const tabA = await tabShowingUserA();
    const tabB = await openTab("B");

    server.hold(heldPath);
    const signedIn = signIn(tabB, USER_B); // holds the lock
    await flush();
    const refresh = tabA.session.refreshSession(); // queued for the lock
    await flush();
    expect(server.log).toEqual(logWhileHeld); // no refresh sent during the sign-in

    server.release(heldPath);
    expect(await signedIn).toBe(USER_B);
    const token = await refresh;
    await flush();

    expect(server.log).toEqual([
      "send /auth/login",
      "deliver /auth/login",
      "send /auth/me",
      "deliver /auth/me",
      "send /auth/refresh", // only now, with B's cookie
      "deliver /auth/refresh",
    ]);
    expect(server.userOfAccess(`Bearer ${token}`)).toBe(USER_B);
    expect(server.userOfCookie()).toBe(USER_B);
    // B's login message reached tab A after its refresh: tab A, still
    // recorded as user A, drops the token to be safe (never user A's).
    expect(accessUserOf(tabA)).not.toBe(USER_A);
    // AuthContext restores the session on that message.
    await tabA.session.refreshSession();
    expect(accessUserOf(tabA)).toBe(USER_B);
    expect(accessUserOf(tabB)).toBe(USER_B);
    expect(server.userOfCookie()).toBe(USER_B);
    expect(server.liveFamilies(USER_B)).toBe(1);
  });

  it("blocked storage does not stop sign-in (the lock coordinates)", async () => {
    const store = breakableStorage();
    store.state.readable = false;
    store.state.writable = false;
    vi.stubGlobal("localStorage", store.storage);
    const tabA = await tabShowingUserA();
    const tabB = await openTab("B");

    server.hold("/auth/refresh");
    const oldRefresh = tabA.session.refreshSession();
    await flush();
    const signedIn = signIn(tabB, USER_B);
    await flush();
    expect(server.log).toEqual(["send /auth/refresh"]); // the lock holds the login back
    server.release("/auth/refresh");
    expect(await oldRefresh).not.toBeNull();
    expect(await signedIn).toBe(USER_B);
    expect(server.userOfCookie()).toBe(USER_B);
    expect(accessUserOf(tabB)).toBe(USER_B);
  });
});

describe("without Web Locks: fail closed, no login or refresh request is ever sent (review V5)", () => {
  function withoutWebLocks(storage: "working" | "blocked") {
    vi.stubGlobal("navigator", {});
    if (storage === "blocked") {
      const blocked = breakableStorage();
      blocked.state.readable = false;
      blocked.state.writable = false;
      vi.stubGlobal("localStorage", blocked.storage);
    }
  }

  it.each(["working", "blocked"] as const)(
    "storage %s: sign-in is refused before any request, with a message for the user",
    async (storage) => {
      withoutWebLocks(storage);
      const tab = await openTab("A");

      const failure = await signIn(tab, USER_A).then(
        () => null,
        (error: unknown) => error,
      );

      expect(failure).toBeInstanceOf(tab.session.SignInUnavailableError);
      expect((failure as Error).message).toMatch(/Web Locks/);
      expect((failure as Error).message).toMatch(/update your browser/);
      expect(server.log).toEqual([]);
      expect(server.jar.cookie).toBeNull();
      expect(accessUserOf(tab)).toBeNull();
    },
  );

  it.each(["working", "blocked"] as const)(
    "storage %s: no refresh request is sent, and a tab holding a session ends it",
    async (storage) => {
      withoutWebLocks(storage);
      const tabA = await tabShowingUserA(); // a session (e.g. from before) with A's cookie
      const messages: string[] = [];
      tabA.session.onSessionMessage((message) => messages.push(message.type));

      expect(await tabA.session.refreshSession()).toBeNull();
      await flush();

      expect(server.log).toEqual([]);
      expect(accessUserOf(tabA)).toBeNull();
      expect(messages).toEqual(["session-ended"]);
      expect(server.userOfCookie()).toBe(USER_A); // the cookie is left untouched
    },
  );

  it("the overlapping cases from reviews V2 to V4 send nothing at all", async () => {
    withoutWebLocks("working");
    const tabA = await tabShowingUserA();
    const tabB = await openTab("B");
    const tabC = await openTab("C");

    // A refresh before a sign-in, a sign-in before a refresh, two sign-ins
    // and a refresh at once: every one of them is refused locally.
    const results = await Promise.allSettled([
      tabA.session.refreshSession(),
      signIn(tabB, USER_B),
      tabA.session.refreshSession(),
      signIn(tabC, 3),
      tabB.session.refreshSession(),
    ]);
    await flush();

    expect(results.map((result) => result.status)).toEqual([
      "fulfilled",
      "rejected",
      "fulfilled",
      "rejected",
      "fulfilled",
    ]);
    expect(server.log).toEqual([]);
    expect(server.userOfCookie()).toBe(USER_A);
    expect(server.liveFamilies(USER_B)).toBe(0);
    expect(server.liveFamilies(3)).toBe(0);
    for (const tab of [tabA, tabB, tabC]) expect(accessUserOf(tab)).toBeNull();
  });
});
