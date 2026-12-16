"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";

import { useAuth } from "@/lib/auth";

export function Nav() {
  const { user, ready, signOut } = useAuth();
  const router = useRouter();

  return (
    <header className="sticky top-0 z-20 border-b border-ink-line/70 bg-ink/80 backdrop-blur">
      <nav className="mx-auto flex max-w-5xl items-center justify-between gap-3 px-4 py-3 sm:px-6">
        <Link href="/" className="font-display text-xl tracking-wide text-gold">
          Table<span className="text-zinc-100">27</span>
        </Link>
        <div className="flex items-center gap-2 text-sm">
          {user?.role === "admin" && (
            <>
              <Link href="/admin" className="btn-ghost px-3 py-1.5">Admin</Link>
              <Link href="/admin/scan" className="btn-ghost px-3 py-1.5">Scan</Link>
            </>
          )}
          {user && (
            <Link href="/bookings" className="btn-ghost px-3 py-1.5" data-testid="nav-bookings">
              My bookings
            </Link>
          )}
          {ready && !user && (
            <Link href="/login" className="btn-gold px-4 py-1.5">Sign in</Link>
          )}
          {user && (
            <button
              className="btn-ghost px-3 py-1.5"
              onClick={async () => {
                await signOut();
                router.push("/");
              }}
            >
              Sign out
            </button>
          )}
        </div>
      </nav>
    </header>
  );
}
