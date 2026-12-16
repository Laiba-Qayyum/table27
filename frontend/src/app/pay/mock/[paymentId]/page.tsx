"use client";

import { useParams, useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { RequireAuth } from "@/components/RequireAuth";
import { ApiError, api, formatAed } from "@/lib/api";
import type { Payment } from "@/lib/types";

/** Stand-in for a hosted checkout page while no Stripe test keys are configured. */
function MockCheckout() {
  const { paymentId } = useParams<{ paymentId: string }>();
  const router = useRouter();
  const [payment, setPayment] = useState<Payment | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api<Payment>(`/api/payments/${paymentId}`).then(setPayment).catch(() => setError("Payment not found."));
  }, [paymentId]);

  async function pay() {
    setBusy(true);
    try {
      await api(`/api/payments/${paymentId}/mock-complete`, { method: "POST" });
      router.push(`/bookings?focus=${payment?.booking_id ?? ""}`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Payment failed.");
      setBusy(false);
    }
  }

  if (!payment) return <p className="pt-10 text-center text-zinc-400">{error ?? "Loading…"}</p>;

  return (
    <div className="mx-auto max-w-sm space-y-4 pt-8">
      <p className="pill bg-amber-900/40 text-amber-300">Test mode · mock payment provider</p>
      <h1 className="font-display text-3xl">Checkout</h1>
      <div className="card space-y-4">
        <div className="flex items-baseline justify-between">
          <span className="text-zinc-400">NYE table</span>
          <span className="text-2xl font-semibold text-gold">{formatAed(payment.amount_cents)}</span>
        </div>
        <p className="text-xs text-zinc-500">
          No card needed. This sends a signed payment webhook through the same code path Stripe would.
        </p>
        {error && <p role="alert" className="text-sm text-red-400">{error}</p>}
        <button className="btn-gold w-full" onClick={pay} disabled={busy || payment.status !== "pending"} data-testid="mock-pay">
          {payment.status === "pending" ? (busy ? "Paying…" : "Pay (test)") : `Payment ${payment.status}`}
        </button>
      </div>
    </div>
  );
}

export default function MockCheckoutPage() {
  return (
    <RequireAuth>
      <MockCheckout />
    </RequireAuth>
  );
}
