"use client";

import jsQR from "jsqr";
import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";

import { RequireAuth } from "@/components/RequireAuth";
import { api } from "@/lib/api";

interface ScanResult {
  result: "valid" | "already_used" | "invalid";
  venue_name: string | null;
  table_label: string | null;
  scanned_at: string | null;
}

const RESULT_STYLE = {
  valid: { text: "VALID — let them in", cls: "border-emerald-500 bg-emerald-900/40 text-emerald-200" },
  already_used: { text: "ALREADY USED", cls: "border-red-500 bg-red-900/40 text-red-200" },
  invalid: { text: "INVALID TICKET", cls: "border-red-500 bg-red-900/40 text-red-200" },
};

function Scanner() {
  const video = useRef<HTMLVideoElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const lastPayload = useRef<string>("");
  const [camera, setCamera] = useState<"off" | "on" | "denied">("off");
  const [manual, setManual] = useState("");
  const [result, setResult] = useState<ScanResult | null>(null);

  const submit = useCallback(async (payload: string) => {
    const r = await api<ScanResult>("/api/admin/scan", { method: "POST", body: { payload } });
    setResult(r);
  }, []);

  useEffect(() => {
    if (camera !== "on") return;
    let stream: MediaStream | null = null;
    let frame = 0;
    const loop = () => {
      const v = video.current;
      const c = canvas.current;
      if (v && c && v.readyState === v.HAVE_ENOUGH_DATA) {
        c.width = v.videoWidth;
        c.height = v.videoHeight;
        const ctx = c.getContext("2d", { willReadFrequently: true });
        if (ctx) {
          ctx.drawImage(v, 0, 0);
          const code = jsQR(ctx.getImageData(0, 0, c.width, c.height).data, c.width, c.height);
          // Ignore the same code staying in frame; a deliberate re-scan uses the button.
          if (code?.data && code.data !== lastPayload.current) {
            lastPayload.current = code.data;
            void submit(code.data);
          }
        }
      }
      frame = requestAnimationFrame(loop);
    };
    navigator.mediaDevices
      .getUserMedia({ video: { facingMode: "environment" } })
      .then((s) => {
        stream = s;
        if (video.current) {
          video.current.srcObject = s;
          void video.current.play();
        }
        frame = requestAnimationFrame(loop);
      })
      .catch(() => setCamera("denied"));
    return () => {
      cancelAnimationFrame(frame);
      stream?.getTracks().forEach((t) => t.stop());
    };
  }, [camera, submit]);

  async function onManual(e: FormEvent) {
    e.preventDefault();
    if (manual.trim()) await submit(manual.trim());
  }

  const style = result ? RESULT_STYLE[result.result] : null;

  return (
    <div className="mx-auto max-w-md space-y-4">
      <h1 className="font-display text-3xl">Door scanner</h1>
      {result && style && (
        <div className={`rounded-2xl border-2 p-5 text-center ${style.cls}`} data-testid="scan-result" data-result={result.result}>
          <p className="text-2xl font-bold">{style.text}</p>
          {result.table_label && (
            <p className="mt-1 text-sm">
              {result.venue_name} · Table {result.table_label}
            </p>
          )}
        </div>
      )}
      <div className="card space-y-3">
        {camera === "on" ? (
          <>
            <video ref={video} className="w-full rounded-xl" playsInline muted />
            <canvas ref={canvas} className="hidden" />
            <button className="btn-ghost w-full" onClick={() => (lastPayload.current = "")}>
              Scan same code again
            </button>
          </>
        ) : (
          <button className="btn-gold w-full" onClick={() => setCamera("on")}>
            Start camera
          </button>
        )}
        {camera === "denied" && <p className="text-sm text-red-400">Camera unavailable. Paste the code below.</p>}
      </div>
      <form onSubmit={onManual} className="card space-y-3">
        <label className="block text-sm text-zinc-400" htmlFor="manual">
          Or paste the ticket code
        </label>
        <input
          id="manual"
          className="input font-mono text-xs"
          value={manual}
          maxLength={256}
          onChange={(e) => setManual(e.target.value)}
          data-testid="manual-code"
        />
        <button className="btn-ghost w-full" data-testid="manual-submit">
          Check ticket
        </button>
      </form>
    </div>
  );
}

export default function ScanPage() {
  return (
    <RequireAuth role="admin">
      <Scanner />
    </RequireAuth>
  );
}
