import { createContext } from "react";

import type { DemoEntry, User, UserLogin } from "../types/auth";

export interface AuthContextType {
  user: User | null;
  isAuthenticated: boolean;
  isLoading: boolean;
  // A message for the login page (session ended, connection problem).
  notice: string | null;
  login: (credentials: UserLogin | DemoEntry) => Promise<void>;
  logout: () => Promise<void>;
}

export const AuthContext = createContext<
  AuthContextType | undefined
>(undefined);