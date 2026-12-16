"use client";

import QRCode from "qrcode";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";

import { RequireAuth } from "@/components/RequireAuth";
import { api } from "@/lib/api";
import type { Ticket } from "@/lib/types";

function TicketView() {
  const { id } = useParams<{ id: string }>();
  const [ticket, setTicket] = useState<Ticket | null>(null);
  const [qr, setQr] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api<Ticket>(`/api/bookings/${id}/ticket`)
      .then(async (t) => {
        setTicket(t);
        setQr(await QRCode.toDataURL(t.qr_payload, { margin: 1, width: 320, errorCorrectionLevel: "M" }));
      })
      .catch(() => setError("Ticket not found."));
  }, [id]);

  if (!ticket) return <p className="pt-10 text-center text-zinc-400">{error ?? "Loading…"}</p>;

  return (
    <div className="mx-auto max-w-sm space-y-4 pt-4 text-center">
      <p className="text-xs uppercase tracking-[0.3em] text-gold/80">New Year&apos;s Eve · 2026 → 2027</p>
      <h1 className="font-display text-3xl">{ticket.venue_name}</h1>
      <p className="text-lg text-zinc-300">Table {ticket.table_label}</p>
      <div className="card mx-auto w-fit bg-white p-4">
        {/* eslint-disable-next-line @next/next/no-img-element -- data URL, nothing to optimise */}
        {qr && <img src={qr} alt="Ticket QR code" width={280} height={280} />}
      </div>
      <p className="break-all font-mono text-[10px] text-zinc-500" data-testid="qr-payload">
        {ticket.qr_payload}
      </p>
      {ticket.scanned_at ? (
        <p className="pill bg-zinc-800 text-zinc-300">Used at {new Date(ticket.scanned_at).toLocaleString()}</p>
      ) : (
        <p className="text-sm text-zinc-400">Show this at the door. It can be scanned once.</p>
      )}
    </div>
  );
}

export default function TicketPage() {
  return (
    <RequireAuth>
      <TicketView />
    </RequireAuth>
  );
}
