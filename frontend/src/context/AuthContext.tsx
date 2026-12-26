import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";

import api from "../lib/api";
import {
  SessionUncertainError,
  abandonSignIn,
  announceLogin,
  endSession,
  onSessionMessage,
  refreshSession,
  setSessionUser,
  signInExclusively,
  startSession,
} from "../lib/session";

import { AuthContext } from "./auth-context";

import type {
  DemoEntry,
  TokenResponse,
  User,
  UserLogin,
} from "../types/auth";

export const SESSION_ENDED_NOTICE = "Your session has ended. Please sign in again.";
export const CONNECTION_NOTICE = "Connection problem; try again.";

async function resolveSession(): Promise<{ user: User | null; notice: string | null }> {
  try {
    const token = await refreshSession();
    if (!token) return { user: null, notice: null };
    const response = await api.get<User>("/api/v1/auth/me");
    setSessionUser(response.data.id);
    return { user: response.data, notice: null };
  } catch (error) {
    return {
      user: null,
      notice: error instanceof SessionUncertainError ? CONNECTION_NOTICE : null,
    };
  }
}

interface AuthProviderProps {
  children: ReactNode;
}

export function AuthProvider({ children }: AuthProviderProps) {
  const [user, setUser] = useState<User | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [notice, setNotice] = useState<string | null>(null);
  const userRef = useRef<User | null>(null);

  useEffect(() => {
    userRef.current = user;
  }, [user]);

  const loadCurrentUser = useCallback(async () => {
    const response = await api.get<User>("/api/v1/auth/me");
    setUser(response.data);
    return response.data;
  }, []);

  // Restore the session from the refresh cookie (first load, or another
  // tab signed in). refreshSession() is shared by every caller in the tab
  // and serialised across tabs, so StrictMode's double effect is harmless.
  const restoreSession = useCallback(async () => {
    const restored = await resolveSession();
    setUser(restored.user);
    if (restored.notice) setNotice(restored.notice);
  }, []);

  useEffect(() => {
    let active = true;

    async function restoreOnLoad() {
      const restored = await resolveSession();
      if (!active) return;
      setUser(restored.user);
      if (restored.notice) setNotice(restored.notice);
      setIsLoading(false);
    }

    void restoreOnLoad();

    return () => {
      active = false;
    };
  }, []);

  // Logout, session end and sign-in, in this tab or another one.
  useEffect(
    () =>
      onSessionMessage((message, source) => {
        if (message.type === "logout" || message.type === "session-ended") {
          // Only a tab that was signed in tells the user the session ended
          // (a first visit without a cookie also gets a 401 from refresh).
          if (message.type === "session-ended" && userRef.current) {
            setNotice(SESSION_ENDED_NOTICE);
          }
          setUser(null);
          return;
        }
        if (source === "remote") {
          // Another tab signed in: pick the session up if this tab shows
          // nobody or a different user.
          if (userRef.current?.id !== message.userId) void restoreSession();
        }
      }),
    [restoreSession],
  );

  const login = useCallback(
    async (credentials: UserLogin | DemoEntry) => {
      // Under the refresh lock: no refresh in any tab can be in flight
      // while the new session's cookie is set (see signInExclusively).
      await signInExclusively(async () => {
        const response = await api.post<TokenResponse>(
          "persona" in credentials ? "/api/v1/auth/demo" : "/api/v1/auth/login",
          credentials,
        );

        startSession(response.data.access_token);

        try {
          const current = await loadCurrentUser();
          setNotice(null);
          announceLogin(current.id);
        } catch (error) {
          // Signed in, but the user couldn't be loaded: undo the new
          // session here, in the other tabs and on the server (still under
          // the lock), so no valid refresh cookie is left behind. The
          // caller sees the original error.
          await abandonSignIn();
          setUser(null);
          throw error;
        }
      });
    },
    [loadCurrentUser],
  );

  const logout = useCallback(async () => {
    // Ends the session here and in the other tabs at once; never waits for
    // a refresh in progress.
    endSession("logout");
    setUser(null);
    try {
      await api.post("/api/v1/auth/logout");
    } catch {
      // The cookie is deleted by the server whenever it answers; signed
      // out locally either way.
    }
  }, []);

  const value = useMemo(
    () => ({
      user,
      isAuthenticated: user !== null,
      isLoading,
      notice,
      login,
      logout,
      reloadUser: loadCurrentUser,
    }),
    [user, isLoading, notice, login, logout, loadCurrentUser],
  );

  return (
    <AuthContext.Provider value={value}>
      {children}
    </AuthContext.Provider>
  );
}
