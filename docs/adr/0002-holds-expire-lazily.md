# ADR 0002: Holds expire lazily; the worker is an optimisation, not a dependency

**Status:** accepted

## Context
A hold lasts 5 minutes. If expiry depended on a background job, a stopped worker would
leave tables "held" forever, on the busiest night of the year.

## Decision
Every read and write path treats `status='held' AND hold_expires_at <= now()` as free:
- the availability query only counts live holds;
- `create_hold` expires a stale hold on the table (under the table lock) before
  checking availability;
- payment processing expires a stale hold before deciding what to do.

The Celery beat job (`expire_holds`, every 15 s) only tidies rows so the live map updates
sooner via WebSocket. A partial index on `hold_expires_at WHERE status='held'` keeps the
sweep cheap however large the bookings table grows.

## Failure behaviour (defined, and tested)

| Down | Effect |
|------|--------|
| Worker | Bookings stay correct. Map updates arrive by polling instead of push. Refunds wait in `refund_pending` (durable) until it returns. |
| Redis | Queue fails **open** (Postgres still prevents double booking); hold rate limit fails open; **login/signup rate limit fails closed (503)**; WebSocket clients switch to polling. |
| Stripe | Checkout returns 503 and the hold is kept, so the user can retry; refunds retry with idempotency keys; Stripe redelivers webhooks for 3 days. |

## Alternatives rejected
- **Redis key TTLs as the source of truth for holds:** expiry is exact, but inventory
  state is then split across two stores.
- **Postgres `pg_cron`:** still a scheduler that can be down, and not portable.
