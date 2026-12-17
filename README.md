# Table27: get your table for '27

A booking system for New Year's Eve tables at (fictional) Dubai venues, built to stay
correct when hundreds of people try to grab the same table in the same second.

![Demo: sign up, join the queue, hold a table, pay, get a QR ticket, scan it at the door (second scan rejected)](docs/demo.gif)

## The problem

On 31 December, demand for the best tables spikes within minutes. A naive system:

- **sells one table twice** when two people click at once;
- **keeps a table blocked forever** when someone holds it and walks away;
- **takes money for a table that's gone** when a payment arrives late;
- **issues tickets that work twice**, or that anyone can forge.

Table27 handles each of these explicitly, proves it with tests, and was load-tested on
a laptop with the numbers recorded below.

## What it does

- Sign up / log in (user and admin roles)
- Venues with a **live table map** (WebSocket push, polling fallback)
- **Virtual waiting room** per venue, so a spike doesn't turn into a stampede
- **5-minute holds**, at most 2 per user, with a countdown
- **Payments**: mock provider by default, Stripe Checkout (test mode) with keys
- **Single-use, HMAC-signed QR tickets**, and an admin door-scanner page (camera or paste)
- **Admin dashboard**: revenue, bookings by state, scans, audit log
- Mobile-first UI

## Architecture

```mermaid
flowchart LR
    B[Browser] -->|:8080| N[nginx<br/>security headers, keepalive]
    N -->|pages| W[Next.js 15<br/>nonce CSP]
    N -->|/api, /ws| A[FastAPI x4 workers]
    A -->|row locks, constraints<br/>source of truth| P[(PostgreSQL)]
    A -->|queue, rate limits, pub/sub| R[(Redis)]
    S[Stripe / mock] -->|signed webhooks| A
    C[Celery worker + beat] -->|expire holds, refunds| P
    C --> S
    R -.broker.- C
    PR[Prometheus] -->|scrape /metrics| A
    G[Grafana] --> PR
```

| Layer | Responsibility |
|---|---|
| `backend/app/api` | HTTP and WebSocket routes, auth dependencies, middleware |
| `backend/app/services` | Business rules: holds, the state machine, payments, tickets, queue |
| `backend/app/repositories` | SQL only (SQLAlchemy 2.0, bound parameters) |
| `backend/app/models` + `alembic/` | Schema and migrations |

**Booking state machine** (`backend/app/services/booking_state.py`); every status change goes through one function:

```mermaid
stateDiagram-v2
    [*] --> held
    held --> confirmed: paid in time
    held --> expired: 5 minutes pass
    held --> cancelled: user releases
    expired --> confirmed: late payment, table still free
    expired --> refund_pending: late payment, table taken
    cancelled --> refund_pending: payment after cancel
    refund_pending --> refunded
```

## Run it (Windows PowerShell, Docker Desktop)

```powershell
git clone https://github.com/Laiba-Qayyum/table27.git
cd table27
docker compose up --build
```

No `.env` is needed: every secret falls back to a value marked `dev-only`, which the API
refuses in production. The first build downloads dependencies and can take a while on a
slow connection.

| URL | What |
|---|---|
| http://localhost:8080 | The app |
| http://localhost:8080/api/docs | OpenAPI docs |
| http://localhost:3001 | Grafana ("Table27 API" dashboard) |
| http://localhost:9090 | Prometheus |

Demo accounts (local only): `admin@example.com` / `dev-only-admin-pass`,
`demo@example.com` / `dev-only-demo-pass`. Or sign up.

### Tests

```powershell
# Backend: unit, integration, security (STRIDE) and the 500-way race test
docker compose run --rm -v "${PWD}/backend:/app" api pytest -q

# Lint and types
docker compose run --rm -v "${PWD}/backend:/app" api sh -c "ruff check . && ruff format --check . && mypy app tests"

# End to end (with the stack running)
cd frontend; npm ci; npx playwright install chromium; npx playwright test
```

### Stripe test mode (optional)

```powershell
Copy-Item .env.example .env      # then edit .env: PAYMENT_PROVIDER=stripe, STRIPE_SECRET_KEY=sk_test_...
# Get the webhook signing secret the Stripe CLI will use, and put it in .env as STRIPE_WEBHOOK_SECRET:
docker run --rm -e STRIPE_API_KEY=sk_test_... stripe/stripe-cli:v1.56.4 listen --print-secret
docker compose --profile stripe up --build   # adds the stripe-cli container that forwards webhooks
```

Pay with the test card `4242 4242 4242 4242`.
See *Known limitations*: this path has not been run against real Stripe yet.

## How the hard parts work

| Problem | Solution | Proof |
|---|---|---|
| Double booking | `SELECT … FOR UPDATE` on the table row **and** a partial unique index (one held/confirmed booking per table) | 500 concurrent HTTP requests → exactly 1 × 201, 499 × 409 (`test_race.py`) |
| Abandoned holds | Expired holds are treated as free on every read and write; the worker only tidies up | `test_expired_hold_is_released_without_the_worker` |
| Late payments | Table still free → confirm; table taken → refund; paid twice → refund the duplicate | `test_payments.py` |
| Duplicate webhooks | Event id stored in the same transaction as its effects | 10 concurrent copies → 1 confirmation |
| Ticket reuse / forgery | HMAC-SHA256 payload; atomic `UPDATE … WHERE scanned_at IS NULL` | 20 concurrent scans → 1 valid |
| Dependency outages | Defined per dependency (Redis, worker, Stripe) | [ADR 0002](docs/adr/0002-holds-expire-lazily.md) |

Design decisions and rejected alternatives: [docs/adr](docs/adr). Threat model:
[docs/THREAT_MODEL.md](docs/THREAT_MODEL.md). Index choices with `EXPLAIN ANALYZE`:
[docs/perf/INDEXES.md](docs/perf/INDEXES.md).

## Results (measured, not estimated)

Hardware: Intel i5-8250U (4C/8T, 1.6 GHz base), 15.8 GB RAM, Windows 11, Docker Desktop.
k6, the app and all databases on the same laptop. Details: [loadtest/README.md](loadtest/README.md).

| What | Result |
|---|---|
| Backend tests (unit, integration, STRIDE security, race) | 142 passing |
| Playwright end-to-end (desktop and mobile) | 6 passing |
| Race: 500 concurrent holds on one table | exactly 1 succeeds, 499 get 409, 1 row in DB |
| Highest load that met p95 < 500 ms and < 1% errors | **200 req/s** peak of the realistic mix: p95 **49 ms**, p99 180 ms, **0%** errors |
| Bottleneck fixed (Argon2 on the event loop) | browse p95 under logins **9.32 s → 40 ms**, throughput **64 → 156 req/s** |
| Hot queries at 400k bookings | availability 0.60 ms, hold-limit 0.15 ms, sweeper 0.84 ms (51–116 ms without indexes) |
| Security scans in CI | Semgrep, Trivy (repo and both images), Gitleaks (full history): clean |

## Security

Argon2id, 10-minute access tokens kept in memory, rotating refresh tokens with reuse
detection, CSRF protection on the cookie endpoints, object-level authorization on every
resource, rate limits, Turnstile, strict input schemas, nonce CSP, signed webhooks and QR
codes, and an audit log. Each application-level attack in the STRIDE model has a test
proving it is blocked. Out of scope (large DDoS, TLS termination, and others) is listed in
[the threat model](docs/THREAT_MODEL.md).

## Known limitations

- **Stripe:** the adapter (Checkout session, webhook verification, refunds) is written
  against the same interface as the mock, but it has **no automated tests of its own and
  has not run against Stripe test mode yet**, because no test keys have been added. Everything
  above (webhooks, late payments, refunds) was exercised with the mock provider, which
  shares all of the business logic.
- **Capacity numbers come from one laptop**, with the load generator sharing its CPU. The
  final configuration (lock-free hold pre-check, 503 load shedding) was only measured on
  battery power, where it did not meet the thresholds at 200 req/s; it still needs a run on
  AC power. See [loadtest/README.md](loadtest/README.md).
- No email verification, password reset or MFA.
- One region, one Postgres primary; no read replicas or failover.
- WebSockets: one Redis subscription per connected client. That's fine for thousands of
  clients, not hundreds of thousands (a per-process fan-out would be next).
- Local stack is plain HTTP; production needs TLS, `COOKIE_SECURE=true` and HSTS at the edge.
- Grafana runs with anonymous read-only access, bound to localhost (demo convenience).

## More

- [ELI5.md](docs/ELI5.md): the whole system explained simply
- [INTERVIEW.md](docs/INTERVIEW.md): 15 senior-level questions about this design, with answers
