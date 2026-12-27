import axios, { AxiosError } from "axios";

import type { AuthResponse, User } from "../types/auth";

export const TOKEN_STORAGE_KEY = "civictrack_token";

const api = axios.create({
  baseURL: import.meta.env.VITE_API_URL ?? "http://localhost:8000/api/v1",
});

// Attach the JWT (stored in localStorage — a documented trade-off for this
// local demo scope, mitigated by the 8-hour token expiry) to every request.
api.interceptors.request.use((config) => {
  const token = localStorage.getItem(TOKEN_STORAGE_KEY);
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

const PROTECTED_PREFIXES = [
  "/citizen",
  "/admin",
  "/officer",
  "/worker",
  "/profile",
  "/complaints",
  "/notifications",
];

// On 401 (expired/invalid token) clear the stored token and send the user
// back to login — but only from protected pages, so public pages and the
// login page itself never redirect-loop.
api.interceptors.response.use(
  (response) => response,
  (error: AxiosError) => {
    if (error.response?.status === 401) {
      localStorage.removeItem(TOKEN_STORAGE_KEY);
      const path = window.location.pathname;
      if (PROTECTED_PREFIXES.some((prefix) => path.startsWith(prefix))) {
        window.location.assign("/login");
      }
    }
    return Promise.reject(error);
  },
);

export interface HealthResponse {
  status: string;
  database: string;
}

export async function fetchHealth(): Promise<HealthResponse> {
  const response = await api.get<HealthResponse>("/health");
  return response.data;
}

export async function loginRequest(email: string, password: string): Promise<AuthResponse> {
  const response = await api.post<AuthResponse>("/auth/login", { email, password });
  return response.data;
}

export async function registerRequest(payload: {
  name: string;
  email: string;
  password: string;
  phone?: string;
}): Promise<AuthResponse> {
  const response = await api.post<AuthResponse>("/auth/register", payload);
  return response.data;
}

export async function fetchCurrentUser(): Promise<User> {
  const response = await api.get<User>("/auth/me");
  return response.data;
}

export async function updateProfile(payload: {
  name?: string;
  phone?: string | null;
}): Promise<User> {
  const response = await api.patch<User>("/users/me", payload);
  return response.data;
}

/** Extract a user-facing message from a FastAPI error response. */
export function getApiErrorMessage(error: unknown, fallback: string): string {
  if (axios.isAxiosError(error)) {
    const detail = (error.response?.data as { detail?: unknown } | undefined)?.detail;
    if (typeof detail === "string" && detail) {
      return detail;
    }
    if (Array.isArray(detail)) {
      const messages = detail
        .map((item) =>
          typeof item === "object" && item !== null && "msg" in item
            ? String((item as { msg: unknown }).msg).replace(/^Value error,\s*/, "")
            : null,
        )
        .filter((message): message is string => Boolean(message));
      if (messages.length > 0) {
        return messages.join(" ");
      }
    }
    if (!error.response) {
      return "Could not reach the backend. Is it running?";
    }
  }
  return fallback;
}

export default api;
