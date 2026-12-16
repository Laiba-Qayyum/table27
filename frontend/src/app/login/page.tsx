"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useState, type FormEvent } from "react";

import { Turnstile } from "@/components/Turnstile";
import { ApiError, api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { PublicConfig } from "@/lib/types";

function safeNext(next: string | null): string {
  // Only allow same-site relative paths: blocks open redirects like //evil.com.
  return next && next.startsWith("/") && !next.startsWith("//") ? next : "/";
}

function LoginForm() {
  const { signIn } = useAuth();
  const router = useRouter();
  const params = useSearchParams();
  const [mode, setMode] = useState<"login" | "signup">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [siteKey, setSiteKey] = useState("");
  const [captcha, setCaptcha] = useState<string | undefined>();
  const onToken = useCallback((t: string) => setCaptcha(t), []);

  useEffect(() => {
    api<PublicConfig>("/api/config")
      .then((c) => setSiteKey(c.turnstile_site_key))
      .catch(() => setSiteKey(""));
  }, []);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await signIn(mode, email, password, captcha);
      router.push(safeNext(params.get("next")));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Something went wrong");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mx-auto max-w-sm pt-8">
      <h1 className="font-display text-3xl">{mode === "login" ? "Welcome back" : "Create account"}</h1>
      <form onSubmit={submit} className="card mt-6 space-y-4">
        <label className="block space-y-1 text-sm">
          <span className="text-zinc-400">Email</span>
          <input
            className="input"
            type="email"
            autoComplete="email"
            required
            maxLength={254}
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            data-testid="email"
          />
        </label>
        <label className="block space-y-1 text-sm">
          <span className="text-zinc-400">Password (10+ characters)</span>
          <input
            className="input"
            type="password"
            autoComplete={mode === "login" ? "current-password" : "new-password"}
            required
            minLength={10}
            maxLength={128}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            data-testid="password"
          />
        </label>
        <Turnstile siteKey={siteKey} onToken={onToken} />
        {error && (
          <p role="alert" className="text-sm text-red-400">
            {error}
          </p>
        )}
        <button className="btn-gold w-full" disabled={busy || (!!siteKey && !captcha)} data-testid="submit">
          {busy ? "Please wait…" : mode === "login" ? "Sign in" : "Sign up"}
        </button>
      </form>
      <button
        className="mt-4 w-full text-center text-sm text-zinc-400 hover:text-gold"
        onClick={() => setMode(mode === "login" ? "signup" : "login")}
        data-testid="toggle-mode"
      >
        {mode === "login" ? "New here? Create an account" : "Already have an account? Sign in"}
      </button>
    </div>
  );
}

export default function LoginPage() {
  return (
    <Suspense>
      <LoginForm />
    </Suspense>
  );
}
