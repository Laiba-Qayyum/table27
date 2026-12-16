"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";

import { TableMap } from "@/components/TableMap";
import { ApiError, api, formatAed } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { Booking, QueueStatus, TableState, TableStateName, Venue, VenueTable } from "@/lib/types";

const QUEUE_POLL_MS = 3000;
const FALLBACK_POLL_MS = 5000;

export default function VenuePage() {
  const { slug } = useParams<{ slug: string }>();
  const { user, ready } = useAuth();
  const router = useRouter();

  const [venue, setVenue] = useState<Venue | null>(null);
  const [tables, setTables] = useState<VenueTable[]>([]);
  const [states, setStates] = useState<Record<string, TableStateName>>({});
  const [queue, setQueue] = useState<QueueStatus | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [live, setLive] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const loadAvailability = useCallback(async () => {
    const list = await api<TableState[]>(`/api/venues/${slug}/availability`);
    setStates(Object.fromEntries(list.map((s) => [s.table_id, s.state])));
  }, [slug]);

  // Static data + first availability snapshot.
  useEffect(() => {
    void Promise.all([
      api<Venue>(`/api/venues/${slug}`).then(setVenue),
      api<VenueTable[]>(`/api/venues/${slug}/tables`).then(setTables),
      loadAvailability(),
    ]).catch(() => setError("Could not load this venue."));
  }, [slug, loadAvailability]);

  // Live updates over WebSocket; poll while the socket is down.
  useEffect(() => {
    let socket: WebSocket | null = null;
    let poll: ReturnType<typeof setInterval> | null = null;
    let closed = false;
    const startPolling = () => {
      setLive(false);
      poll ??= setInterval(() => void loadAvailability().catch(() => undefined), FALLBACK_POLL_MS);
    };
    const connect = () => {
      const proto = window.location.protocol === "https:" ? "wss" : "ws";
      socket = new WebSocket(`${proto}://${window.location.host}/ws/venues/${slug}`);
      socket.onopen = () => {
        setLive(true);
        if (poll) clearInterval(poll);
        poll = null;
        void loadAvailability(); // catch up on anything missed while disconnected
      };
      socket.onmessage = (event) => {
        const msg = JSON.parse(String(event.data)) as Partial<TableState> & { type?: string };
        if (msg.table_id && msg.state) {
          setStates((prev) => ({ ...prev, [msg.table_id as string]: msg.state as TableStateName }));
        }
      };
      socket.onclose = () => {
        if (closed) return;
        startPolling();
        setTimeout(connect, 5000);
      };
    };
    connect();
    return () => {
      closed = true;
      socket?.close();
      if (poll) clearInterval(poll);
    };
  }, [slug, loadAvailability]);

  // Virtual queue: join and poll until admitted.
  useEffect(() => {
    if (!user) return;
    let stop = false;
    let timer: ReturnType<typeof setTimeout>;
    const tick = async () => {
      try {
        const status = await api<QueueStatus>(`/api/venues/${slug}/queue`, { method: "POST" });
        if (stop) return;
        setQueue(status);
        if (!status.admitted) timer = setTimeout(tick, QUEUE_POLL_MS);
      } catch {
        if (!stop) timer = setTimeout(tick, QUEUE_POLL_MS * 2);
      }
    };
    void tick();
    return () => {
      stop = true;
      clearTimeout(timer);
    };
  }, [user, slug]);

  const table = useMemo(() => tables.find((t) => t.id === selected) ?? null, [tables, selected]);

  async function hold() {
    if (!table) return;
    setBusy(true);
    setError(null);
    try {
      const booking = await api<Booking>("/api/holds", { method: "POST", body: { table_id: table.id } });
      router.push(`/bookings?focus=${booking.id}`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not hold this table.");
      void loadAvailability();
    } finally {
      setBusy(false);
    }
  }

  if (!venue) {
    return <p className="pt-10 text-center text-zinc-400">{error ?? "Loading…"}</p>;
  }

  return (
    <div className="space-y-6">
      <div>
        <p className="text-xs uppercase tracking-widest text-gold/70">{venue.area}</p>
        <h1 className="font-display text-3xl sm:text-4xl">{venue.name}</h1>
        <p className="mt-2 max-w-2xl text-sm text-zinc-400">{venue.description}</p>
        <p className="mt-2 text-xs text-zinc-500" data-testid="live-indicator">
          {live ? "● Live" : "○ Refreshing every few seconds"}
        </p>
      </div>

      <div className="grid gap-6 lg:grid-cols-[1fr_320px]">
        <TableMap tables={tables} states={states} selected={selected} onSelect={setSelected} />

        <aside className="card h-fit space-y-4">
          {ready && !user && (
            <>
              <p className="text-sm text-zinc-300">Sign in to join the queue and hold a table.</p>
              <Link href={`/login?next=/venues/${slug}`} className="btn-gold w-full">Sign in</Link>
            </>
          )}
          {user && queue && !queue.admitted && (
            <div data-testid="queue-waiting">
              <p className="text-sm text-zinc-400">You&apos;re in the queue</p>
              <p className="font-display text-4xl text-gold">#{queue.position}</p>
              <p className="mt-1 text-xs text-zinc-500">Keep this page open; we&apos;ll let you in automatically.</p>
            </div>
          )}
          {user && queue?.admitted && (
            <>
              <p className="pill bg-emerald-900/40 text-emerald-300" data-testid="queue-admitted">
                You&apos;re in. Pick a table.
              </p>
              {table ? (
                <div className="space-y-2">
                  <h2 className="font-display text-2xl">Table {table.label}</h2>
                  <p className="text-sm text-zinc-400">
                    {table.zone} · seats {table.capacity}
                  </p>
                  <p className="text-xl font-semibold text-gold">{formatAed(table.price_cents)}</p>
                  <button className="btn-gold w-full" onClick={hold} disabled={busy} data-testid="hold-button">
                    {busy ? "Holding…" : "Hold for 5 minutes"}
                  </button>
                </div>
              ) : (
                <p className="text-sm text-zinc-400">Tap an available table on the map.</p>
              )}
            </>
          )}
          {error && (
            <p role="alert" className="text-sm text-red-400" data-testid="hold-error">
              {error}
            </p>
          )}
        </aside>
      </div>
    </div>
  );
}
