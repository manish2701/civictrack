import { createContext, useContext } from "react";

import type { User } from "../types/auth";

export interface AuthContextValue {
  user: User | null;
  token: string | null;
  /** True while the stored token is being validated on startup. */
  loading: boolean;
  /** Log in with a Google ID token (the only login method). */
  loginWithGoogle: (credential: string) => Promise<User>;
  logout: () => void;
  setUser: (user: User) => void;
}

export const AuthContext = createContext<AuthContextValue | null>(null);

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (context === null) {
    throw new Error("useAuth must be used inside <AuthProvider>");
  }
  return context;
}
