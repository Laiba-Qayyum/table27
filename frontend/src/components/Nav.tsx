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
        <div className="flex items-center gap-1.5 whitespace-nowrap text-sm sm:gap-2">
          {user?.role === "admin" && (
            <>
              <Link href="/admin" className="btn-ghost px-2.5 py-1.5 sm:px-3">Admin</Link>
              <Link href="/admin/scan" className="btn-ghost px-2.5 py-1.5 sm:px-3">Scan</Link>
            </>
          )}
          {user && (
            <Link href="/bookings" className="btn-ghost px-2.5 py-1.5 sm:px-3" data-testid="nav-bookings">
              <span className="sm:hidden">Bookings</span>
              <span className="hidden sm:inline">My bookings</span>
            </Link>
          )}
          {ready && !user && (
            <Link href="/login" className="btn-gold px-4 py-1.5">Sign in</Link>
          )}
          {user && (
            <button
              className="btn-ghost px-2.5 py-1.5 sm:px-3"
              aria-label="Sign out"
              title="Sign out"
              onClick={async () => {
                await signOut();
                router.push("/");
              }}
            >
              <svg className="h-4 w-4 sm:hidden" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
                <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9" strokeLinecap="round" strokeLinejoin="round" />
              </svg>
              <span className="hidden sm:inline">Sign out</span>
            </button>
          )}
        </div>
      </nav>
    </header>
  );
}
