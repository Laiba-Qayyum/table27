"use client";

import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";

import { api, refreshSession, setAccessToken, subscribeAuth } from "./api";
import type { AuthResponse, User } from "./types";

interface AuthState {
  user: User | null;
  ready: boolean; // false until the initial silent refresh has finished
  signIn: (mode: "login" | "signup", email: string, password: string, turnstileToken?: string) => Promise<void>;
  signOut: () => Promise<void>;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    subscribeAuth((auth) => setUser(auth?.user ?? null));
    // Restore the session from the httpOnly refresh cookie, if any.
    void refreshSession().finally(() => setReady(true));
  }, []);

  const signIn = useCallback(
    async (mode: "login" | "signup", email: string, password: string, turnstileToken?: string) => {
      const auth = await api<AuthResponse>(`/api/auth/${mode}`, {
        method: "POST",
        body: { email, password, turnstile_token: turnstileToken },
      });
      setAccessToken(auth.access_token);
      setUser(auth.user);
    },
    [],
  );

  const signOut = useCallback(async () => {
    await fetch("/api/auth/logout", {
      method: "POST",
      headers: { "X-Requested-With": "table27" },
      credentials: "same-origin",
    });
    setAccessToken(null);
    setUser(null);
  }, []);

  return <AuthContext.Provider value={{ user, ready, signIn, signOut }}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
