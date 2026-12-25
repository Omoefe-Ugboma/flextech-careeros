import axios, { type InternalAxiosRequestConfig } from "axios";

const api = axios.create({
  baseURL: import.meta.env.VITE_API_BASE_URL,
  withCredentials: true,
  headers: {
    "Content-Type": "application/json",
  },
});

export function setAccessToken(token: string | null): void {
  if (token) {
    api.defaults.headers.common.Authorization = `Bearer ${token}`;
  } else {
    delete api.defaults.headers.common.Authorization;
  }
}

// Set by lib/session.ts (kept separate to avoid an import cycle).
// Returns a new access token, or null when the session has ended.
type RefreshHandler = () => Promise<string | null>;
let refreshHandler: RefreshHandler | null = null;

export function setRefreshHandler(handler: RefreshHandler | null): void {
  refreshHandler = handler;
}

type RetriableConfig = InternalAxiosRequestConfig & { _authRetried?: boolean };

// A 401 on an authenticated request means the access token expired:
// refresh the session and retry the request once. Never for requests
// without a token, for the auth endpoints themselves, or for a retry,
// so a refresh loop is impossible. A 401 means the request did nothing
// (authentication runs first), so retrying a POST is safe.
api.interceptors.response.use(undefined, async (error: unknown) => {
  if (!axios.isAxiosError(error) || error.response?.status !== 401) throw error;

  const config = error.config as RetriableConfig | undefined;
  if (!config || config._authRetried || !refreshHandler) throw error;
  if ((config.url ?? "").includes("/api/v1/auth/")) throw error;
  if (!config.headers?.get("Authorization")) throw error;

  let token: string | null;
  try {
    token = await refreshHandler();
  } catch {
    throw error; // the refresh couldn't finish: report the original 401
  }
  if (!token) throw error;

  config._authRetried = true;
  config.headers.set("Authorization", `Bearer ${token}`);
  return api.request(config);
});

// The server refuses every change a demo account asks for. Whatever page
// it happened on, the app shell then says why.
export const VIEW_ONLY_EVENT = "careeros:view-only";
export const VIEW_ONLY_CODE = "demo_view_only";

api.interceptors.response.use(undefined, (error: unknown) => {
  if (axios.isAxiosError(error) && (error.response?.data as { code?: string } | undefined)?.code === VIEW_ONLY_CODE) {
    window.dispatchEvent(new Event(VIEW_ONLY_EVENT));
  }
  throw error;
});

export default api;
