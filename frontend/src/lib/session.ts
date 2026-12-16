// Browser side of the refresh-token sessions (Phase 3.7).
//
// * refreshSession(): one refresh at a time per browser (Web Lock) and per
//   tab (single flight), retried within an absolute
//   90-second deadline. Returns the new access token, null when the
//   session has ended, or throws SessionUncertainError when the deadline
//   passes with no definitive answer (the session is NOT ended then).
// * After an ambiguous outcome (the server may have issued a new cookie
//   the browser hasn't received yet) a timestamp is shared through
//   localStorage, and every tab waits 30 s from it before its next
//   attempt, so a delayed Set-Cookie usually lands first.
// * A session epoch, increased on login, logout and session end, makes a
//   refresh that finishes afterwards discard its result.
// * Logout, session end and login are broadcast to the other tabs
//   (BroadcastChannel; localStorage "storage" events as the fallback).
//   Messages never carry tokens.
// * Sign-in takes the same Web Lock as refresh (signInExclusively), so a
//   refresh response in flight in any tab always arrives before the new
//   sign-in's, and can't replace its cookie.
// * Web Locks are required. Without them nothing in the browser gives
//   mutual exclusion between tabs (localStorage has no atomic
//   compare-and-swap), so the session code fails closed: sign-in is
//   refused before any request is sent (SignInUnavailableError, with a
//   message for the user), and no refresh request is ever sent.
// * A sign-in whose user can't be loaded is undone (abandonSignIn): the
//   session ends in every tab and the new cookie is revoked and cleared.

import axios from "axios";

import api, { setAccessToken, setRefreshHandler } from "./api";
import type { TokenResponse } from "../types/auth";

export const REFRESH_URL = "/api/v1/auth/refresh";
export const LOCK_NAME = "careeros-auth-refresh";
export const CHANNEL_NAME = "careeros-auth";
export const MESSAGE_KEY = "careeros.auth.message";
export const AMBIGUOUS_KEY = "careeros.auth.ambiguousAt";
export const LOGOUT_URL = "/api/v1/auth/logout";

export const MAX_ATTEMPT_MS = 15_000;
// Must stay below the server's repeat window (120 s).
export const DEADLINE_MS = 90_000;
export const BACKOFF_MS = [1_000, 3_000, 7_000, 15_000];
export const QUARANTINE_MS = 30_000;

// Injectable for tests.
export const clock = {
  now: (): number => Date.now(),
  sleep: (ms: number): Promise<void> =>
    new Promise((resolve) => setTimeout(resolve, Math.max(0, ms))),
};

export class SessionUncertainError extends Error {
  constructor() {
    super("Connection problem; try again.");
    this.name = "SessionUncertainError";
  }
}

// Without Web Locks nothing can stop an old refresh response from
// replacing a new sign-in's cookie, so sign-in is refused (no request is
// sent). The message is shown on the sign-in page.
export class SignInUnavailableError extends Error {
  constructor() {
    super(
      "This browser can't keep your sign-in safe across tabs: it doesn't support Web Locks. Please update your browser, or use a current version of Chrome, Edge, Firefox or Safari. If you are using a private or embedded browser window, try a normal window.",
    );
    this.name = "SignInUnavailableError";
  }
}

export type SessionMessage =
  | { type: "logout" }
  | { type: "session-ended" }
  | { type: "login"; userId: number };

export type SessionListener = (
  message: SessionMessage,
  source: "local" | "remote",
) => void;

type Outcome = "ended" | "definitive" | "ambiguous" | "fatal";

let epoch = 0;
// The user this tab's session belongs to, when known.
let sessionUserId: number | null = null;
let inFlight: Promise<string | null> | null = null;
const listeners = new Set<SessionListener>();
let channel: BroadcastChannel | null = null;
let channelReady = false;
let storageListener: ((event: StorageEvent) => void) | null = null;

export function currentEpoch(): number {
  return epoch;
}

// --- Cross-tab messages ------------------------------------------------------

function storage(): Storage | null {
  try {
    return globalThis.localStorage ?? null;
  } catch {
    return null;
  }
}

function deliver(message: SessionMessage, source: "local" | "remote"): void {
  if (source === "remote") {
    if (message.type !== "login") {
      epoch += 1;
      setAccessToken(null);
      sessionUserId = null;
    } else if (sessionUserId !== null && message.userId !== sessionUserId) {
      // A different user signed in: the cookie is now theirs. Stop using
      // the previous user's access token at once.
      setAccessToken(null);
      sessionUserId = null;
    }
  }
  for (const listener of listeners) listener(message, source);
}

function isSessionMessage(value: unknown): value is SessionMessage {
  if (typeof value !== "object" || value === null) return false;
  const type = (value as { type?: unknown }).type;
  if (type === "logout" || type === "session-ended") return true;
  return type === "login" && typeof (value as { userId?: unknown }).userId === "number";
}

function ensureChannel(): void {
  if (channelReady) return;
  channelReady = true;

  if (typeof globalThis.BroadcastChannel === "function") {
    channel = new BroadcastChannel(CHANNEL_NAME);
    channel.onmessage = (event: MessageEvent) => {
      if (isSessionMessage(event.data)) deliver(event.data, "remote");
    };
    return;
  }

  // Fallback: "storage" events fire in the other tabs of the origin.
  if (typeof globalThis.addEventListener === "function") {
    storageListener = (event: StorageEvent) => {
      if (event.key !== MESSAGE_KEY || !event.newValue) return;
      try {
        const parsed: unknown = JSON.parse(event.newValue);
        const message = (parsed as { message?: unknown })?.message;
        if (isSessionMessage(message)) deliver(message, "remote");
      } catch {
        // Not ours, or corrupted: ignore.
      }
    };
    globalThis.addEventListener("storage", storageListener as EventListener);
  }
}

function broadcast(message: SessionMessage): void {
  ensureChannel();
  if (channel) {
    channel.postMessage(message);
    return;
  }
  // A unique value each time, so repeated messages still fire events.
  storage()?.setItem(
    MESSAGE_KEY,
    JSON.stringify({ message, nonce: `${clock.now()}-${Math.random()}` }),
  );
}

export function onSessionMessage(listener: SessionListener): () => void {
  ensureChannel();
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

// --- Session lifecycle ----------------------------------------------------------

// After a successful sign-in in this tab.
export function startSession(accessToken: string): void {
  epoch += 1;
  setAccessToken(accessToken);
}

// Drop this tab's access token without telling the other tabs (for a
// failure local to this tab, such as the profile load after sign-in).
export function discardSession(): void {
  epoch += 1;
  setAccessToken(null);
  sessionUserId = null;
}

// The user loaded for this tab's session (after a restore).
export function setSessionUser(userId: number): void {
  sessionUserId = userId;
}

export function announceLogin(userId: number): void {
  sessionUserId = userId;
  broadcast({ type: "login", userId });
}

// The browser's Web Locks, or null when it has none (old browsers, and
// pages that aren't a secure context: HTTPS or localhost).
function webLocks(): LockManager | null {
  return globalThis.navigator?.locks ?? null;
}

// Runs a sign-in (the login request, loading the user and any clean-up)
// under the refresh lock, so no refresh is in flight anywhere while the
// new cookie is set. Without Web Locks it is refused before any request.
export function signInExclusively<T>(signIn: () => Promise<T>): Promise<T> {
  const locks = webLocks();
  if (!locks) return Promise.reject(new SignInUnavailableError());
  // The lock already orders this sign-in after any refresh, in this tab
  // too: waiting for this tab's refresh here as well would deadlock when
  // that refresh is queued for the lock behind this sign-in.
  return withRefreshLock(locks, signIn);
}

// Login succeeded but the user couldn't be loaded. Call it inside
// signInExclusively, so no refresh anywhere can pick up the new cookie
// meanwhile (the lock holds them back). Ends the
// session in every tab and revokes and clears the new cookie on the
// server. Never throws: the caller rethrows its own error.
export async function abandonSignIn(): Promise<void> {
  await endSessionAndRevokeCookie();
}

const LOGOUT_ATTEMPTS = 3;

async function endSessionAndRevokeCookie(): Promise<void> {
  endSession("session-ended");
  for (let attempt = 0; ; attempt++) {
    try {
      await api.post(LOGOUT_URL);
      return;
    } catch (error) {
      // Any HTTP answer means the server deleted the cookie. Retry only
      // when no answer arrived, a bounded number of times.
      if (!axios.isAxiosError(error) || error.response) return;
      if (attempt + 1 >= LOGOUT_ATTEMPTS) return;
    }
    await clock.sleep(BACKOFF_MS[attempt]);
  }
}

// Logout (by the user) or session end (refresh refused). Never waits for
// the refresh lock, so a stuck refresh can't delay it.
export function endSession(reason: "logout" | "session-ended"): void {
  epoch += 1;
  setAccessToken(null);
  sessionUserId = null;
  broadcast({ type: reason });
  deliver({ type: reason }, "local");
}

// --- Refresh --------------------------------------------------------------------

export function refreshSession(): Promise<string | null> {
  const locks = webLocks();
  if (!locks) {
    // No request without Web Locks (fail closed): nothing could stop its
    // response from racing a sign-in in another tab. A session can't
    // exist here (sign-in is refused too); if this tab somehow has one,
    // it ends.
    if (sessionUserId !== null) endSession("session-ended");
    return Promise.resolve(null);
  }
  inFlight ??= withRefreshLock(locks, runRefresh).finally(() => {
    inFlight = null;
  });
  return inFlight;
}

function withRefreshLock<T>(locks: LockManager, fn: () => Promise<T>): Promise<T> {
  return locks.request(LOCK_NAME, () => fn());
}

async function runRefresh(): Promise<string | null> {
  const startEpoch = epoch;
  const deadline = clock.now() + DEADLINE_MS;

  for (let attempt = 0; ; attempt++) {
    await waitForQuarantine(deadline);

    const remaining = deadline - clock.now();
    if (remaining <= 0) throw new SessionUncertainError(); // never start after the deadline

    // Under the lock: no sign-in can run until this refresh has finished.
    const result = await sendAttempt(Math.min(MAX_ATTEMPT_MS, remaining));

    if (result.ok) {
      if (epoch !== startEpoch) return null; // logged out or in again meanwhile
      setAccessToken(result.accessToken);
      return result.accessToken;
    }

    const outcome = result.timedOut ? "ambiguous" : classify(result.error);
    if (outcome === "ambiguous") recordAmbiguous();
    if (outcome === "ended") {
      if (epoch === startEpoch) endSession("session-ended");
      return null;
    }
    if (outcome === "fatal") throw result.error;

    const wait = BACKOFF_MS[Math.min(attempt, BACKOFF_MS.length - 1)];
    if (clock.now() + wait >= deadline) throw new SessionUncertainError();
    await clock.sleep(wait);
  }
}

type AttemptResult =
  | { ok: true; accessToken: string }
  | { ok: false; timedOut: true; error?: undefined }
  | { ok: false; timedOut: false; error: unknown };

const TIMED_OUT: unique symbol = Symbol("timed out");

// One POST, abandoned after timeoutMs by this module's own clock. A
// response arriving after that is ignored here (the browser may still
// apply its Set-Cookie: that is why the outcome counts as ambiguous).
async function sendAttempt(timeoutMs: number): Promise<AttemptResult> {
  const controller = new AbortController();

  const request = api
    .post<TokenResponse>(REFRESH_URL, null, { signal: controller.signal })
    .then(
      (response) => ({ ok: true as const, accessToken: response.data.access_token }),
      (error: unknown) => ({ ok: false as const, timedOut: false as const, error }),
    );
  const timer = clock.sleep(timeoutMs).then((): typeof TIMED_OUT => TIMED_OUT);

  const winner = await Promise.race([request, timer]);
  if (winner === TIMED_OUT) {
    controller.abort();
    return { ok: false, timedOut: true };
  }
  return winner;
}

// ended: 401. definitive (retry, no marker): 503 {code: "refresh_busy"}.
// ambiguous (retry, marker): no response, timeout, 429, any other 5xx.
// fatal (no retry): 403 and anything else unexpected.
export function classify(error: unknown): Outcome {
  if (!axios.isAxiosError(error)) return "fatal";
  const response = error.response;
  if (!response) return "ambiguous"; // network failure, aborted, timed out
  const status = response.status;
  if (status === 401) return "ended";
  if (status === 503 && (response.data as { code?: unknown } | undefined)?.code === "refresh_busy") {
    return "definitive";
  }
  if (status === 429 || status >= 500) return "ambiguous";
  return "fatal";
}

function recordAmbiguous(): void {
  try {
    storage()?.setItem(AMBIGUOUS_KEY, String(clock.now()));
  } catch {
    // Storage full or blocked: the in-tab retry still waits its backoff.
  }
}

async function waitForQuarantine(deadline: number): Promise<void> {
  let raw: string | null;
  try {
    raw = storage()?.getItem(AMBIGUOUS_KEY) ?? null;
  } catch {
    return;
  }
  if (raw === null) return;
  const at = Number(raw);
  const now = clock.now();
  // Missing, malformed, in the future (clock change) or stale: no wait.
  if (!Number.isFinite(at) || at > now || now - at >= QUARANTINE_MS) return;
  const until = Math.min(at + QUARANTINE_MS, deadline);
  if (until > now) await clock.sleep(until - now);
}

setRefreshHandler(refreshSession);

// --- Tests only ---------------------------------------------------------------------

export function resetSessionStateForTests(): void {
  epoch = 0;
  sessionUserId = null;
  inFlight = null;
  listeners.clear();
  channel?.close();
  channel = null;
  if (storageListener && typeof globalThis.removeEventListener === "function") {
    globalThis.removeEventListener("storage", storageListener as EventListener);
  }
  storageListener = null;
  channelReady = false;
}
