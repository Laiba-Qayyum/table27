import { NextResponse, type NextRequest } from "next/server";

/**
 * Per-request nonce-based Content Security Policy.
 * Next.js reads the nonce from the request's CSP header and applies it to its own
 * inline scripts; nothing else (e.g. an injected <script>) can run.
 */
export function middleware(request: NextRequest) {
  const nonce = btoa(crypto.randomUUID()); // Edge runtime: no Buffer
  const dev = process.env.NODE_ENV !== "production";
  const csp = [
    "default-src 'self'",
    `script-src 'self' 'nonce-${nonce}' 'strict-dynamic' https://challenges.cloudflare.com${dev ? " 'unsafe-eval'" : ""}`,
    "style-src 'self' 'unsafe-inline'", // Tailwind/Next inline styles; no script execution
    "img-src 'self' data: blob:",
    "font-src 'self'",
    "connect-src 'self' ws: wss:",
    "frame-src https://challenges.cloudflare.com",
    "media-src 'self' blob:",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ].join("; ");

  const requestHeaders = new Headers(request.headers);
  requestHeaders.set("x-nonce", nonce);
  requestHeaders.set("Content-Security-Policy", csp);

  const response = NextResponse.next({ request: { headers: requestHeaders } });
  response.headers.set("Content-Security-Policy", csp);
  return response;
}

export const config = {
  // Pages only; static assets and the API (proxied to FastAPI) are excluded.
  matcher: [{ source: "/((?!api|ws|_next/static|_next/image|favicon.ico).*)" }],
};
