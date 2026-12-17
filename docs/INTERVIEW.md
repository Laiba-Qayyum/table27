# 15 senior interview questions about Table27, with answers

**1. How do you guarantee a table can't be sold twice?**
Two independent layers. A `SELECT … FOR UPDATE` on the table row serialises everyone
booking that table, and a partial unique index (`table_id WHERE status IN
('held','confirmed')`) makes a second active booking impossible at the database level,
even if a future code path forgets the lock. A test fires 500 concurrent HTTP requests at
one table: exactly one 201, 499 × 409, one row. (ADR 0001.)

**2. Why not a Redis lock?**
Correctness would then depend on two systems agreeing, and on Redis being up. Postgres is
already the source of truth, and the row lock is held exactly as long as the transaction
that writes the booking. Redis is only used where failing open is acceptable: the queue,
rate limits on non-auth endpoints, and pub/sub.

**3. Could you deadlock?**
Every path takes locks in the same order: user → table → booking → payment. I found one
violation during review: the refund worker locked payment then booking. It was fixed to
lock booking then payment and to commit per payment.

**4. A hold expires while the user is on Stripe's page and someone else books the table. What happens to their money?**
The webhook handler locks the table. If the table is still free, the late payment
confirms the booking, because the customer paid. If someone else holds or bought it, the
booking moves to `refund_pending` and the worker refunds it, retrying while Stripe is down;
the idempotency key is derived from our payment id, so it can never refund twice.

**5. Webhooks are at-least-once. How do you avoid double tickets?**
The provider's event id is inserted into `webhook_events` in the same transaction as the
event's effects. A redelivery hits the primary key and does nothing. A concurrent duplicate
blocks on the in-flight insert, then sees the conflict. Ten concurrent copies give exactly
one confirmation.

**6. What happens if the Celery worker is down for an hour?**
Bookings stay correct: every read and write treats a timed-out hold as free (lazy expiry),
so the worker only tidies up. Live map pushes for expiries stop (clients poll instead), and
refunds wait durably in `refund_pending` until the worker returns.

**7. And if Redis is down?**
Each use has a defined behaviour. The queue fails open (Postgres still prevents double
booking). Hold rate limiting fails open. Login/signup rate limiting fails closed with 503,
because brute-force protection must not silently disappear. WebSockets tell clients to
poll. All of it is logged and counted in `dependency_degraded_total`.

**8. Why keep access tokens in memory instead of localStorage or cookies?**
localStorage is readable by any XSS. A cookie for every call would expose every endpoint to
CSRF. So the access token is in memory and short-lived (10 minutes); the refresh token
is an httpOnly, SameSite=Strict cookie scoped to `/api/auth`, rotated on every use, and
reuse of an old one revokes the whole family.

**9. What was the bottleneck, and how did you find it?**
In k6, adding 10 logins/s to 150 reads/s pushed read p95 from ~100 ms to 9.3 s. Argon2 ran
on the event loop. Moving it to a thread helped only a little; measuring CPU rather than wall time showed the
library defaults cost 215 ms of CPU per verify (4 parallel lanes). Switching to OWASP's
parameters (32 ms), with bounded thread offload and rehash-on-login, took p95 to 40 ms.

**10. Isn't lowering Argon2 parameters a security regression?**
They're lower than the library defaults but match OWASP's recommended Argon2id baseline
(m=19 MiB, t=2, p=1), which is still memory-hard. Online guessing is limited by per-IP and
per-account rate limits. The trade-off and the alternatives are in ADR 0005.

**11. How do you stop one user hoarding tables?**
At most 2 live holds per user, checked under a lock on the user row (so two parallel
requests can't both pass the check), 5-minute expiry, and a per-user hold rate limit.

**12. How do you know your indexes are right?**
`EXPLAIN ANALYZE` on 400k bookings. The availability query uses the partial unique index
(0.6 ms vs 51 ms with no booking indexes), and the sweeper's partial index is only 32 kB
because it covers just live holds. Details in `docs/perf/INDEXES.md`.

**13. How does the system behave under overload?**
It sheds load instead of hanging. Pool waits are capped at 5 s and return 503 with
`Retry-After`. Before that change, an overloaded run produced 30-second hangs ending in
500s. The queue limits concurrent shoppers, and nginx caps body size.

**14. What did the load test find besides the bottleneck?**
A Redis timeout of 0.5 s also counted event-loop delay, which caused spurious queue
fail-opens; nginx opened a new upstream connection per request; and a keepalive race
between nginx (60 s) and uvicorn (5 s) produced 502s. All fixed, and it also caught a bug
in my own test script.

**15. What would you change for a real launch?**
Run the Stripe path against test mode (not done yet), add TLS/HSTS at the edge,
email verification, password reset and MFA, a Postgres replica with failover, a
per-process WebSocket fan-out instead of one Redis subscription per client, and capacity
tests on production-like hardware with the load generator on a separate machine.
