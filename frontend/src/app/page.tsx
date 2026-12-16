import Link from "next/link";

import type { Venue } from "@/lib/types";

async function getVenues(): Promise<Venue[]> {
  // Server-side fetch goes straight to the API container.
  const base = process.env.INTERNAL_API_URL ?? "http://api:8000";
  try {
    const res = await fetch(`${base}/api/venues`, { cache: "no-store" });
    return res.ok ? ((await res.json()) as Venue[]) : [];
  } catch {
    return [];
  }
}

export default async function Home() {
  const venues = await getVenues();
  return (
    <div className="space-y-10">
      <section className="pt-6 text-center sm:pt-12">
        <p className="text-xs uppercase tracking-[0.3em] text-gold/80">Dubai · 31 December</p>
        <h1 className="mt-3 font-display text-4xl leading-tight sm:text-6xl">
          Get your table for <span className="text-gold">&apos;27</span>
        </h1>
        <p className="mx-auto mt-4 max-w-xl text-zinc-400">
          Pick a venue, join the queue, grab a table on the live map and hold it for five minutes
          while you pay. Your QR ticket gets you in at midnight.
        </p>
      </section>

      <section className="grid gap-4 sm:grid-cols-2">
        {venues.length === 0 && (
          <p className="card text-zinc-400">Venues are loading. Is the API running?</p>
        )}
        {venues.map((v) => (
          <Link
            key={v.id}
            href={`/venues/${v.slug}`}
            className="card group transition hover:-translate-y-0.5 hover:border-gold/50"
            data-testid={`venue-${v.slug}`}
          >
            <p className="text-xs uppercase tracking-widest text-gold/70">{v.area}</p>
            <h2 className="mt-1 font-display text-2xl group-hover:text-gold">{v.name}</h2>
            <p className="mt-2 text-sm text-zinc-400">{v.description}</p>
            <p className="mt-4 text-sm font-semibold text-gold">See tables →</p>
          </Link>
        ))}
      </section>
      <p className="text-center text-xs text-zinc-500">
        All venues, people and prices on this site are fictional. Payments run in test mode.
      </p>
    </div>
  );
}
