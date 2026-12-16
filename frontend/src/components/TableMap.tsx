"use client";

import { formatAed } from "@/lib/api";
import type { TableStateName, VenueTable } from "@/lib/types";

const STYLE: Record<TableStateName, string> = {
  available: "border-gold/70 bg-gold/10 text-gold hover:bg-gold/25",
  held: "border-amber-700/60 bg-amber-900/30 text-amber-500/80 cursor-not-allowed",
  booked: "border-zinc-700 bg-zinc-800/60 text-zinc-500 cursor-not-allowed",
};

interface Props {
  tables: VenueTable[];
  states: Record<string, TableStateName>;
  selected: string | null;
  onSelect: (id: string) => void;
}

/** Floor plan: each table is a button positioned by its (x, y) percentage coordinates. */
export function TableMap({ tables, states, selected, onSelect }: Props) {
  return (
    <div>
      <div
        className="relative w-full overflow-hidden rounded-2xl border border-ink-line bg-ink-soft"
        style={{ aspectRatio: "4 / 3" }}
        role="group"
        aria-label="Table map"
      >
        <div className="absolute inset-x-0 top-0 py-1 text-center text-[10px] uppercase tracking-[0.3em] text-zinc-500">
          Fireworks view
        </div>
        {tables.map((t) => {
          const state = states[t.id] ?? "available";
          const isSelected = selected === t.id;
          return (
            <button
              key={t.id}
              type="button"
              disabled={state !== "available"}
              onClick={() => onSelect(t.id)}
              aria-pressed={isSelected}
              aria-label={`Table ${t.label}, seats ${t.capacity}, ${formatAed(t.price_cents)}, ${state}`}
              data-testid={`table-${t.label}`}
              data-state={state}
              className={`absolute flex h-9 w-9 -translate-x-1/2 -translate-y-1/2 items-center justify-center rounded-full border text-[10px] font-semibold transition sm:h-12 sm:w-12 sm:text-xs ${STYLE[state]} ${isSelected ? "ring-2 ring-gold ring-offset-2 ring-offset-ink" : ""}`}
              style={{ left: `${t.x}%`, top: `${t.y}%` }}
            >
              {t.label}
            </button>
          );
        })}
      </div>
      <div className="mt-3 flex flex-wrap gap-4 text-xs text-zinc-400">
        <span className="flex items-center gap-1.5"><i className="h-3 w-3 rounded-full border border-gold/70 bg-gold/10" />Available</span>
        <span className="flex items-center gap-1.5"><i className="h-3 w-3 rounded-full border border-amber-700/60 bg-amber-900/30" />On hold</span>
        <span className="flex items-center gap-1.5"><i className="h-3 w-3 rounded-full border border-zinc-700 bg-zinc-800" />Booked</span>
      </div>
    </div>
  );
}
