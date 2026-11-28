import {
  useCallback,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";

import api, { setAccessToken } from "../lib/api";

import { AuthContext } from "./auth-context";

import type {
  TokenResponse,
  User,
  UserLogin,
} from "../types/auth";

// Prevent duplicate refresh requests during React StrictMode
// development effect checks.
let refreshPromise: Promise<TokenResponse> | null = null;

function refreshAccessToken(): Promise<TokenResponse> {
  if (!refreshPromise) {
    refreshPromise = api
      .post<TokenResponse>("/api/v1/auth/refresh")
      .then((response) => response.data)
      .finally(() => {
        refreshPromise = null;
      });
  }

  return refreshPromise;
}

interface AuthProviderProps {
  children: ReactNode;
}

export function AuthProvider({ children }: AuthProviderProps) {
  const [user, setUser] = useState<User | null>(null);
  const [isLoading, setIsLoading] = useState(true);

  const loadCurrentUser = useCallback(async () => {
    const response = await api.get<User>("/api/v1/auth/me");
    setUser(response.data);
  }, []);

  useEffect(() => {
    let active = true;

    async function restoreSession() {
      try {
        const tokens = await refreshAccessToken();

        if (!active) return;

        setAccessToken(tokens.access_token);

        const response = await api.get<User>("/api/v1/auth/me");

        if (active) {
          setUser(response.data);
        }
      } catch {
        if (active) {
          setAccessToken(null);
          setUser(null);
        }
      } finally {
        if (active) {
          setIsLoading(false);
        }
      }
    }

    void restoreSession();

    return () => {
      active = false;
    };
  }, []);

  const login = useCallback(
    async (credentials: UserLogin) => {
      const response = await api.post<TokenResponse>(
        "/api/v1/auth/login",
        credentials,
      );

      setAccessToken(response.data.access_token);

      try {
        await loadCurrentUser();
      } catch (error) {
        setAccessToken(null);
        setUser(null);
        throw error;
      }
    },
    [loadCurrentUser],
  );

  const logout = useCallback(async () => {
    try {
      await api.post("/api/v1/auth/logout");
    } finally {
      setAccessToken(null);
      setUser(null);
    }
  }, []);

  const value = useMemo(
    () => ({
      user,
      isAuthenticated: user !== null,
      isLoading,
      login,
      logout,
    }),
    [user, isLoading, login, logout],
  );

  return (
    <AuthContext.Provider value={value}>
      {children}
    </AuthContext.Provider>
  );
}

