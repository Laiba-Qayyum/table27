"use client";

import { useEffect, useState } from "react";

export function Countdown({ until, onExpire }: { until: string; onExpire?: () => void }) {
  const [now, setNow] = useState(() => Date.now());
  const remaining = Math.max(0, new Date(until).getTime() - now);

  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, []);

  useEffect(() => {
    if (remaining === 0) onExpire?.();
  }, [remaining, onExpire]);

  const m = Math.floor(remaining / 60000);
  const s = Math.floor((remaining % 60000) / 1000);
  return (
    <span className={`font-mono tabular-nums ${remaining < 60000 ? "text-red-400" : "text-gold"}`} data-testid="countdown">
      {m}:{s.toString().padStart(2, "0")}
    </span>
  );
}
