"use client";

import { usePathname, useRouter } from "next/navigation";
import { useEffect, type ReactNode } from "react";

import { useAuth } from "@/lib/auth";
import type { Role } from "@/lib/types";

/** Client-side guard for UX only; the API enforces every permission itself. */
export function RequireAuth({ role, children }: { role?: Role; children: ReactNode }) {
  const { user, ready } = useAuth();
  const router = useRouter();
  const path = usePathname();

  useEffect(() => {
    if (ready && !user) router.replace(`/login?next=${encodeURIComponent(path)}`);
  }, [ready, user, router, path]);

  if (!ready || !user) return <p className="pt-10 text-center text-zinc-400">Loading…</p>;
  if (role && user.role !== role) return <p className="pt-10 text-center text-zinc-400">Not allowed.</p>;
  return <>{children}</>;
}
