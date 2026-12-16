"use client";

import { useEffect, useState } from "react";

import { RequireAuth } from "@/components/RequireAuth";
import { api, formatAed } from "@/lib/api";

interface Stats {
  bookings: Record<string, number>;
  revenue_cents: number;
  refunds_pending: number;
  tickets_scanned: number;
}

interface AuditRow {
  id: number;
  action: string;
  actor_id: string | null;
  entity_type: string | null;
  entity_id: string | null;
  ip: string | null;
  created_at: string;
}

function Dashboard() {
  const [stats, setStats] = useState<Stats | null>(null);
  const [audit, setAudit] = useState<AuditRow[]>([]);

  useEffect(() => {
    const load = () => {
      void api<Stats>("/api/admin/stats").then(setStats);
      void api<AuditRow[]>("/api/admin/audit?limit=30").then(setAudit);
    };
    load();
    const id = setInterval(load, 5000);
    return () => clearInterval(id);
  }, []);

  const tiles = stats
    ? [
        ["Revenue", formatAed(stats.revenue_cents)],
        ["Confirmed", stats.bookings.confirmed ?? 0],
        ["On hold", stats.bookings.held ?? 0],
        ["Tickets scanned", stats.tickets_scanned],
        ["Refunds pending", stats.refunds_pending],
        ["Refunded", stats.bookings.refunded ?? 0],
      ]
    : [];

  return (
    <div className="space-y-6">
      <h1 className="font-display text-3xl">Admin</h1>
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
        {tiles.map(([label, value]) => (
          <div key={label} className="card">
            <p className="text-xs uppercase tracking-widest text-zinc-500">{label}</p>
            <p className="mt-1 text-2xl font-semibold text-gold">{value}</p>
          </div>
        ))}
      </div>
      <div className="card overflow-x-auto">
        <h2 className="mb-3 font-display text-xl">Audit log</h2>
        <table className="w-full text-left text-xs">
          <thead className="text-zinc-500">
            <tr>
              <th className="py-1 pr-3">Time</th>
              <th className="py-1 pr-3">Action</th>
              <th className="py-1 pr-3">Entity</th>
              <th className="py-1">IP</th>
            </tr>
          </thead>
          <tbody>
            {audit.map((r) => (
              <tr key={r.id} className="border-t border-ink-line">
                <td className="py-1 pr-3 text-zinc-400">{new Date(r.created_at).toLocaleTimeString()}</td>
                <td className="py-1 pr-3 font-mono">{r.action}</td>
                <td className="py-1 pr-3 text-zinc-400">{r.entity_type ?? "—"}</td>
                <td className="py-1 text-zinc-500">{r.ip ?? "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export default function AdminPage() {
  return (
    <RequireAuth role="admin">
      <Dashboard />
    </RequireAuth>
  );
}
