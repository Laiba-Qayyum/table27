# Threat model (STRIDE)

## System and trust boundaries

```
 Browser ──HTTP──▶ nginx :8080 ──▶ Next.js (pages)
                       │
                       └──▶ FastAPI (/api, /ws) ──▶ Postgres (source of truth)
                                   │            └─▶ Redis (queue, rate limits, pub/sub, Celery broker)
 Stripe / mock ──signed webhook──▶ FastAPI          Celery worker (expiry, refunds) ──▶ Postgres, Stripe
```

Boundaries: (1) the internet → nginx; (2) nginx → API (only nginx can reach the API, so
`X-Forwarded-For` is trusted); (3) payment provider → webhook endpoint; (4) door staff
devices → admin scanner.

Assets: user accounts, table inventory (no double booking), money (no lost or double
charges), tickets (entry is worth AED 900–7,500), the audit trail.

## Threats, mitigations and the test that proves each is blocked

Backend tests live in `backend/tests/security/test_stride.py` (test names start with the
id). Browser-level tests live in `frontend/e2e/booking.spec.ts`.

| ID | Threat | Mitigation | Test |
|----|--------|------------|------|
| **S1** | Credential stuffing / brute-force login | Redis rate limit per IP **and** per target email; fails closed (503) if Redis is down | `test_S1_*`, `test_S1b_*`, `test_S1c_*` |
| **S2** | Forged access token (`alg=none`, guessed key) | HS256 pinned, issuer/exp/iat required, secret ≥32 bytes (RFC 7518) and rejected in prod if dev default | `test_S2_forged_jwt_rejected` |
| **S3** | Stolen refresh token reused | Rotation on every refresh; reuse of a revoked token revokes the whole family | `test_S3_*` |
| **S4** | Forged payment webhook | HMAC signature (mock) / `stripe.Webhook.construct_event` (Stripe) | `test_S4_*` |
| **S5** | Forged QR ticket | HMAC-SHA256 tag (128-bit) over the ticket id; constant-time compare | `test_S5_*` |
| **S6** | Bot signups | Cloudflare Turnstile (required in production) | `test_S6_*` |
| **S7** | Open redirect after login (phishing) | `next` must be a same-site path (not `//host`) | e2e `STRIDE S7` |
| **T1** | Client sets its own price or status | Server reads price from DB; request schemas `extra="forbid"` | `test_T1_*` |
| **T2** | Mass assignment (`role: admin` at signup) | Same strict schemas | `test_T2_*` |
| **T3** | SQL injection | SQLAlchemy bound parameters only; typed path params (UUID, slug regex) | `test_T3_*` |
| **T4** | Replayed webhook pays twice / issues two tickets | Event id stored in the same transaction as its effects (PK conflict ⇒ no-op) | `test_T4_*` |
| **T5** | Captured webhook replayed later | Signature timestamp tolerance of 5 minutes | `test_T5_*` |
| **R1** | User denies booking / staff deny scanning | Append-only audit log with actor, IP and request id, written in the same transaction | `test_R1_*` |
| **I1** | IDOR: read another user's booking/payments | Owner-or-admin check on every object; 404 (not 403) to avoid id probing | `test_I1_*` |
| **I2** | IDOR: read another user's ticket QR | Same | `test_I2_*` |
| **I3** | Account enumeration via login | Same error message; Argon2 runs against a dummy hash for unknown emails | `test_I3_*` |
| **I4** | Stack traces / secrets in errors | Generic 500 body with request id; details only in server logs | `test_I4_*` |
| **I5** | API JSON rendered as HTML (XSS) or cached | `nosniff`, `CSP default-src 'none'`, `Cache-Control: no-store` | `test_I5_*` |
| **I6** | Stored/reflected XSS in the UI | React escaping, no `dangerouslySetInnerHTML`, nonce-based CSP with `strict-dynamic` | e2e `STRIDE I6`, e2e header test |
| **D1** | Hoarding tables with holds | Max 2 live holds per user, 5-minute expiry | `test_D1_*` |
| **D2** | Hold-request spam | Per-user rate limit (fails open: Postgres still guarantees correctness) | `test_D2_*` |
| **D3** | Oversized inputs | Field length limits in schemas; nginx `client_max_body_size 64k` | `test_D3_*` |
| **E1** | User calls admin endpoints | Role check on every admin route (role comes from the signed token) | `test_E1_*` |
| **E2** | Ticket reused (screenshot shared, two doors scan at once) | Atomic `UPDATE … WHERE scanned_at IS NULL` | `test_E2_*` |
| **E3** | CSRF on cookie-authenticated endpoints | `SameSite=Strict` cookie scoped to `/api/auth`, required `X-Requested-With`, Origin check; all other endpoints use a bearer header | `test_E3_*` |
| **E4** | Paying for (and so taking) someone else's hold | Checkout restricted to the booking owner | `test_E4_*` |
| **E5** | Cross-site WebSocket hijacking | Origin allow-list on `/ws` | `test_E5_*` |
| — | Double booking under concurrency | Row locks + partial unique index | `tests/integration/test_race.py` (500 concurrent) |

## Secrets

- No secrets in git: `.env` is local only, `.env.example` holds placeholders; Gitleaks
  scans the full history in CI and before every push.
- The app refuses to start in `production` with any `dev-only-*` secret, without
  `COOKIE_SECURE`, or without Turnstile.
- Passwords: Argon2id. Refresh tokens: stored as SHA-256 hashes. Access tokens: 10 minutes,
  kept in browser memory only.

## Out of scope (accepted or handled elsewhere)

- **Volumetric DDoS** (L3/L4 floods, large L7 botnets). Needs an upstream provider
  (Cloudflare, AWS Shield). App-level rate limits only protect against single-source abuse.
- **TLS, HSTS and certificate management.** The local stack is plain HTTP; a real
  deployment terminates TLS at a load balancer and sets `COOKIE_SECURE=true` and HSTS.
- **Compromised host, database or Redis.** Anyone with DB access can change bookings;
  we rely on network isolation (only nginx is published) and managed-service controls.
- **Malicious admins.** Admins are trusted; their actions are audited, not prevented.
- **Payment card data.** Never touches our servers (Stripe-hosted checkout).
- **Account recovery / MFA / email verification.** Not implemented (see README limitations).
- **Supply-chain attacks on dependencies.** Reduced by pinned versions and lockfiles,
  Trivy and Semgrep in CI, but not eliminated.
- **Physical ticket fraud beyond the QR** (e.g. a screenshot used first by someone else):
  the first scan wins; ID checks at the door are an operational control.
