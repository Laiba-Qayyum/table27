# Load testing (k6)

All numbers below were measured on one laptop. Nothing is extrapolated.

## Hardware

| | |
|---|---|
| CPU | Intel Core i5-8250U, 4 cores / 8 threads, 1.6 GHz base |
| RAM | 15.8 GB |
| OS | Windows 11 Pro, Docker Desktop 29.8 (Linux VM: 8 vCPUs, 7.7 GB) |
| Setup | Everything on the same machine: k6, nginx, 4 API workers, Postgres, Redis, Celery |

Because the load generator shares the CPU with the system under test, these are
**lower bounds** for what the services could do on dedicated hardware.

## How to run (PowerShell)

```powershell
# One k6 container is one IP, so raise the per-IP auth/hold limits for the test.
$env:RATE_LIMIT_AUTH_PER_MINUTE = "1000000"; $env:RATE_LIMIT_HOLD_PER_MINUTE = "1000000"
docker compose up -d

# Bottleneck probe: 150 availability reads/s, optionally plus logins/s
docker compose --profile loadtest run --rm --no-deps -e BROWSE_RPS=150 -e LOGIN_RPS=10 k6 run mixed.js

# Capacity: NYE rush mix (70% browse, 20% queue join/poll, 10% hold attempts), ramped to PEAK_RPS
docker compose exec redis redis-cli FLUSHALL   # fresh waiting room between runs
docker compose --profile loadtest run --rm --no-deps -e PEAK_RPS=200 k6 run rush.js
```

Watch it live in Grafana at http://localhost:3001 (dashboard "Table27 API").
`--no-deps` matters: without it, `compose run` re-creates the API with the default rate
limits and k6 measures the rate limiter instead of the system (this happened once; the run
was discarded).

## The bottleneck: Argon2 on the event loop

**Symptom.** Adding 10 logins/s to 150 reads/s collapsed the whole API.

**Diagnosis.**
1. One `verify` took 93 ms of wall time, run **directly on the asyncio event loop**, so
   every other request on that worker waited.
2. Moving it to a thread helped only a little (p95 9.3 s → 5.9 s). Measuring CPU instead of
   wall time showed why: argon2-cffi's defaults (m=64 MiB, t=3, p=4) burned **215 ms of CPU
   per verify** across 4 lanes. Ten logins/s needed about two full cores just for hashing.
3. `docker stats` showed the API at ~106% CPU with only 2 workers, on an 8-vCPU VM.

**Fix** (see `docs/adr/0005-argon2-parameters.md`): Argon2id at OWASP parameters
(m=19 MiB, t=2, p=1, **32 ms CPU**), hashing in a bounded thread pool, transparent rehash on
login, and 4 API workers with DB pools resized to stay under Postgres's connection limit.

**Before / after** (same script `mixed.js`, same load: 150 browse req/s + 10 logins/s, 60 s,
2026-12-16 ~18:45-19:00):

| Browse latency (`/availability`) | Before | After |
|---|---|---|
| p50 | 6.45 s | **10 ms** |
| p95 | 9.32 s | **40 ms** |
| p99 | 9.56 s | **89 ms** |
| Throughput served | 64 req/s | **156 req/s** |
| Dropped iterations (k6 could not keep up) | 4,972 | **0** |
| Error rate | 0.00% | 0.00% |

Browse-only (no logins) for reference: p95 101 ms before and 25 ms after. The first run
after an API restart shows a p99 of ~0.9 s (connection warm-up).

## Other problems the load test found (all fixed)

| Finding | Cause | Fix |
|---|---|---|
| 1,951 × 403 on holds | Redis socket timeout (0.5 s) also counted event-loop delay, so the queue failed open without recording admission | Timeout 2 s |
| 502s, "connection reset by peer" | uvicorn closed idle keep-alive connections (5 s) that nginx still reused (60 s) | uvicorn `--timeout-keep-alive 75` |
| nginx at 180% CPU | New TCP connection to the API for every request | nginx upstream `keepalive` |
| 30 s hangs, then 500 | DB pool exhausted while hold attempts queued on row locks | Lock-free pre-check for taken tables; pool wait capped at 5 s and mapped to **503 + Retry-After** |
| k6 script tried holds without admission | Test bug (the waiting room was working) | Script holds only after `admitted: true` |

## Capacity: the NYE rush mix (`rush.js`)

Ramps from 20 req/s to `PEAK_RPS` over 60 s, holds the peak for 60 s, then ramps down.
Thresholds: p95 < 500 ms and errors < 1% (409 table-taken and 429 hold-limit are expected
business outcomes, not errors).

| When | Config | Peak | p95 | p99 | Errors | Result |
|---|---|---|---|---|---|---|
| 16 Dec 19:31 | keep-alive + timeout fixes | **200 req/s** | **49 ms** | 180 ms | **0.00%** | **pass** |
| 17 Dec 02:55 | + pre-check + 503 shedding, **laptop on battery** (1.6 GHz) | 200 req/s | 2.22 s | 4.67 s | 0.69% | fail (latency) |
| 17 Dec 02:58 | same, on battery | 250 req/s | 5.31 s | 5.49 s | 18.98% (mostly 503 shed) | fail |

**Highest load that met the thresholds: 200 req/s peak of the realistic mix**
(p95 49 ms, 0 errors, 16 Dec 19:31).

Not yet known: whether the last configuration is slower, or whether the battery is the
difference. In a control run on battery, the bottleneck probe gave p95 51 ms (vs 40 ms
earlier), so the machine itself was only somewhat slower. A proper A/B of the pre-check on
AC power is still to do (see the README's known limitations). What the last row does show
is the new overload behaviour: the worst latency is bounded at about 5-6 s and excess
load gets 503 + `Retry-After`, where before it was 30 s hangs ending in 500s.

Raw k6 summaries are written to `loadtest/results/` (not committed).
