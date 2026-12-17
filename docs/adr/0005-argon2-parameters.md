# ADR 0005: Argon2id at OWASP baseline parameters, off the event loop

**Status:** accepted (driven by load-test evidence; see `loadtest/README.md`)

## Context
argon2-cffi's defaults (m=64 MiB, t=3, p=4) cost **215 ms of CPU per verify** on the test
laptop (96 ms wall, spread over 4 lanes), and the call ran directly on the asyncio event
loop. In a k6 test, 10 logins/s pushed browsing p95 from ~100 ms to **9.3 s** and cut
served throughput from 149 to 64 req/s.

## Decision
1. Use OWASP's recommended Argon2id parameters, **m=19 MiB, t=2, p=1**
   (measured: 32 ms CPU per verify).
2. Run hashing in a thread (`asyncio.to_thread`) behind a per-process semaphore of 2, so
   the event loop keeps serving other requests and CPU and memory stay bounded during a
   login burst.
3. Upgrade old hashes transparently: after a successful login, `check_needs_rehash`
   triggers a re-hash with the current parameters.
4. Run 4 uvicorn workers (configurable via `WEB_CONCURRENCY`), with per-worker DB pools
   sized so the total (60) stays below Postgres's 100 connections.

## Result
Same k6 script and load (150 browse req/s + 10 logins/s): browse p95 **9.32 s → 40 ms**,
p99 **9.56 s → 89 ms**, served **64 → 156 req/s**, dropped iterations **4,972 → 0**.

## Alternatives rejected
- **Keep the defaults and add workers:** each login would still burn ~215 ms of CPU, so
  the machine saturates at a handful of logins per second.
- **bcrypt / PBKDF2:** not memory-hard; Argon2id is OWASP's first choice.
- **Parameters below the OWASP baseline:** cheaper, but no longer defensible.

## Consequences
An attacker with a stolen hash can guess faster than with the library defaults, but the
parameters match OWASP's documented recommendation, and online guessing is limited by
per-IP and per-account rate limits.
