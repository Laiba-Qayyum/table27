"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useState } from "react";

import { Countdown } from "@/components/Countdown";
import { RequireAuth } from "@/components/RequireAuth";
import { ApiError, api, formatAed } from "@/lib/api";
import type { Booking, BookingStatus, Payment } from "@/lib/types";

interface BookingSummary extends Booking {
  venue_name: string;
  venue_slug: string;
  table_label: string;
}

const STATUS: Record<BookingStatus, { label: string; cls: string }> = {
  held: { label: "On hold", cls: "bg-amber-900/40 text-amber-300" },
  confirmed: { label: "Confirmed", cls: "bg-emerald-900/40 text-emerald-300" },
  expired: { label: "Expired", cls: "bg-zinc-800 text-zinc-400" },
  cancelled: { label: "Cancelled", cls: "bg-zinc-800 text-zinc-400" },
  refund_pending: { label: "Refund in progress", cls: "bg-sky-900/40 text-sky-300" },
  refunded: { label: "Refunded", cls: "bg-sky-900/40 text-sky-300" },
};

// One idempotency key per booking for the lifetime of the page: a double click or a
// network retry re-sends the same key and gets the same checkout back.
const checkoutKeys = new Map<string, string>();

function BookingsList() {
  const focus = useSearchParams().get("focus");
  const [bookings, setBookings] = useState<BookingSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(() => {
    api<BookingSummary[]>("/api/bookings").then(setBookings).catch(() => setError("Could not load bookings."));
  }, []);

  useEffect(() => {
    load();
    const id = setInterval(load, 10000); // pick up webhook-driven changes
    return () => clearInterval(id);
  }, [load]);

  async function pay(b: BookingSummary) {
    setBusy(b.id);
    setError(null);
    const key = checkoutKeys.get(b.id) ?? crypto.randomUUID().replaceAll("-", "");
    checkoutKeys.set(b.id, key);
    try {
      const payment = await api<Payment>(`/api/bookings/${b.id}/checkout`, {
        method: "POST",
        headers: { "Idempotency-Key": key },
      });
      if (payment.checkout_url) window.location.assign(payment.checkout_url);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Payment could not start.");
      setBusy(null);
    }
  }

  async function cancel(b: BookingSummary) {
    setBusy(b.id);
    try {
      await api(`/api/bookings/${b.id}/cancel`, { method: "POST" });
      load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not cancel.");
    } finally {
      setBusy(null);
    }
  }

  if (!bookings) return <p className="text-zinc-400">{error ?? "Loading…"}</p>;

  return (
    <div className="space-y-4">
      <h1 className="font-display text-3xl">My bookings</h1>
      {error && <p role="alert" className="text-sm text-red-400">{error}</p>}
      {bookings.length === 0 && (
        <p className="card text-zinc-400">
          No bookings yet. <Link href="/" className="text-gold underline">Find a table</Link>.
        </p>
      )}
      {bookings.map((b) => {
        const live = b.status === "held" && new Date(b.hold_expires_at) > new Date();
        const status = b.status === "held" && !live ? STATUS.expired : STATUS[b.status];
        return (
          <div
            key={b.id}
            className={`card flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between ${focus === b.id ? "border-gold/60" : ""}`}
            data-testid="booking"
            data-status={b.status}
          >
            <div>
              <p className="text-xs uppercase tracking-widest text-gold/70">{b.venue_name}</p>
              <p className="font-display text-xl">Table {b.table_label}</p>
              <p className="text-sm text-zinc-400">{formatAed(b.amount_cents)}</p>
            </div>
            <div className="flex flex-wrap items-center gap-3">
              <span className={`pill ${status.cls}`}>{status.label}</span>
              {live && (
                <>
                  <span className="text-sm text-zinc-400">
                    Expires in <Countdown until={b.hold_expires_at} onExpire={load} />
                  </span>
                  <button className="btn-gold" disabled={busy === b.id} onClick={() => pay(b)} data-testid="pay-button">
                    Pay now
                  </button>
                  <button className="btn-ghost" disabled={busy === b.id} onClick={() => cancel(b)}>
                    Release
                  </button>
                </>
              )}
              {b.status === "confirmed" && (
                <Link href={`/bookings/${b.id}/ticket`} className="btn-gold" data-testid="ticket-link">
                  View ticket
                </Link>
              )}
            </div>
          </div>
        );
      })}
    </div>
  );
}

export default function BookingsPage() {
  return (
    <RequireAuth>
      <Suspense>
        <BookingsList />
      </Suspense>
    </RequireAuth>
  );
}
