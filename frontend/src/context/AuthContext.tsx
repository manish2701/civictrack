import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";

import {
  TOKEN_STORAGE_KEY,
  fetchCurrentUser,
  loginRequest,
  registerRequest,
} from "../services/api";
import type { AuthResponse, User } from "../types/auth";
import { AuthContext, type AuthContextValue } from "./auth-context";

/**
 * Holds the authenticated user and JWT. The token lives in localStorage
 * (documented trade-off for this local demo scope; 8-hour expiry, no
 * server-side logout/refresh in v1 — logout simply discards the token).
 * On startup a stored token is validated against GET /auth/me, so a
 * deactivated user's token stops working immediately.
 */
export default function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [token, setToken] = useState<string | null>(() =>
    localStorage.getItem(TOKEN_STORAGE_KEY),
  );
  const [loading, setLoading] = useState<boolean>(() =>
    Boolean(localStorage.getItem(TOKEN_STORAGE_KEY)),
  );

  const applyAuth = useCallback((auth: AuthResponse): User => {
    localStorage.setItem(TOKEN_STORAGE_KEY, auth.access_token);
    setToken(auth.access_token);
    setUser(auth.user);
    return auth.user;
  }, []);

  const logout = useCallback(() => {
    localStorage.removeItem(TOKEN_STORAGE_KEY);
    setToken(null);
    setUser(null);
  }, []);

  useEffect(() => {
    if (!token) {
      setLoading(false);
      return;
    }
    let cancelled = false;
    fetchCurrentUser()
      .then((currentUser) => {
        if (!cancelled) {
          setUser(currentUser);
        }
      })
      .catch(() => {
        if (!cancelled) {
          logout();
        }
      })
      .finally(() => {
        if (!cancelled) {
          setLoading(false);
        }
      });
    return () => {
      cancelled = true;
    };
    // Only validate the token present at startup / after login changes it
    // via applyAuth (which already sets the user).
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const login = useCallback(
    async (email: string, password: string): Promise<User> => {
      return applyAuth(await loginRequest(email, password));
    },
    [applyAuth],
  );

  const register = useCallback(
    async (payload: {
      name: string;
      email: string;
      password: string;
      phone?: string;
    }): Promise<User> => {
      return applyAuth(await registerRequest(payload));
    },
    [applyAuth],
  );

  const value = useMemo<AuthContextValue>(
    () => ({ user, token, loading, login, register, logout, setUser }),
    [user, token, loading, login, register, logout],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
