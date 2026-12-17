# ADR 0001: Prevent double booking with row locks plus a partial unique index

**Status:** accepted

## Context
Hundreds of people may tap the same table within milliseconds. Selling one table twice
on New Year's Eve is the worst possible bug: there is no "sorry, we'll fix it later".

## Decision
Postgres is the single source of truth for inventory, with two independent guards:

1. `SELECT … FOR UPDATE` on the `venue_tables` row serialises everyone booking the same
   table. The loser waits a few milliseconds, then sees the winner's hold and gets 409.
2. A partial unique index, `uq_bookings_one_active_per_table ON bookings(table_id)
   WHERE status IN ('held','confirmed')`, makes a second active booking impossible even
   if a future code path forgets the lock.

Locks are always taken in the same order (user → table → booking → payment), so the hold,
payment and refund paths cannot deadlock each other. Locking reads use
`populate_existing`, so an object already in the session is refreshed rather than stale.

## Alternatives rejected
- **Redis lock (SETNX/Redlock):** a second system to keep consistent with the database,
  and correctness would then depend on Redis being up. Redis is used only for fairness
  (queue) and throttling, never for correctness.
- **Optimistic concurrency (version column + retry):** fine for low contention; under a
  500-way race it turns into a retry storm.
- **`SERIALIZABLE` isolation everywhere:** correct, but every conflicting transaction
  aborts and must be retried, and the failure is harder to explain to a user.
- **Constraint only (no lock):** correct, but every loser pays for a failed insert and
  the error arrives as an `IntegrityError` instead of a clear business rule.

## Consequences
- Proven by `backend/tests/integration/test_race.py`: 500 concurrent HTTP requests,
  exactly one 201, 499 × 409, one row in the table.
- Contention on one hot table serialises on one row. That is intended.
