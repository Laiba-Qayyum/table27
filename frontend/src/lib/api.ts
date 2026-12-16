/**
 * Tiny fetch wrapper.
 *
 * - The access token lives only in memory (never localStorage), so an XSS bug cannot
 *   read a long-lived credential from storage.
 * - The refresh token is an httpOnly, SameSite=Strict cookie scoped to /api/auth; we
 *   send the custom X-Requested-With header the backend requires as CSRF protection.
 * - On a 401 we refresh once (single-flight, so parallel calls share one refresh) and retry.
 */

import type { AuthResponse } from "./types";

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    public readonly code: string,
    message: string,
  ) {
    super(message);
  }
}

let accessToken: string | null = null;
let onAuthChange: ((auth: AuthResponse | null) => void) | null = null;
let refreshing: Promise<boolean> | null = null;

export function setAccessToken(token: string | null): void {
  accessToken = token;
}

export function subscribeAuth(listener: (auth: AuthResponse | null) => void): void {
  onAuthChange = listener;
}

export async function refreshSession(): Promise<boolean> {
  refreshing ??= (async () => {
    try {
      const res = await fetch("/api/auth/refresh", {
        method: "POST",
        headers: { "X-Requested-With": "table27" },
        credentials: "same-origin",
      });
      if (!res.ok) {
        setAccessToken(null);
        onAuthChange?.(null);
        return false;
      }
      const auth = (await res.json()) as AuthResponse;
      setAccessToken(auth.access_token);
      onAuthChange?.(auth);
      return true;
    } finally {
      refreshing = null;
    }
  })();
  return refreshing;
}

interface RequestOptions {
  method?: "GET" | "POST";
  body?: unknown;
  headers?: Record<string, string>;
}

export async function api<T>(path: string, options: RequestOptions = {}, retry = true): Promise<T> {
  const headers: Record<string, string> = { ...options.headers };
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  if (accessToken) headers["Authorization"] = `Bearer ${accessToken}`;

  const res = await fetch(path, {
    method: options.method ?? "GET",
    headers,
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
    credentials: "same-origin",
  });

  if (res.status === 401 && retry && accessToken !== null && (await refreshSession())) {
    return api<T>(path, options, false);
  }
  if (!res.ok) {
    let code = "error";
    let message = `Request failed (${res.status})`;
    try {
      const data = (await res.json()) as { error?: { code: string; message: string } };
      if (data.error) ({ code, message } = data.error);
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(res.status, code, message);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export function formatAed(cents: number): string {
  return new Intl.NumberFormat("en-AE", { style: "currency", currency: "AED", maximumFractionDigits: 0 }).format(
    cents / 100,
  );
}
