# ADR 0003: Idempotent payments, exactly-once webhooks, and refunding late payments

**Status:** accepted

## Context
Stripe Checkout sessions last at least 30 minutes, but a hold lasts 5. So a payment can
land after its hold expired, and the table may have been sold to someone else in the
meantime. Webhooks are delivered at least once and may arrive concurrently.

## Decision
- **Checkout:** unique `(user_id, Idempotency-Key)`. A retried request, or a concurrent
  one that loses the insert race, returns the same payment. A second browser tab reuses
  the booking's pending payment. Stripe calls carry idempotency keys derived from our
  payment id.
- **Webhooks:** verify the signature, then insert the event id into `webhook_events` in
  the **same transaction** as the effects. A redelivery hits the primary key and is a
  no-op. Concurrent duplicates block on the in-flight insert, then no-op.
- **Late payment,** decided under the table lock:
  - hold still valid, or expired but the table is still free → **confirm** (the customer
    paid, so give them the table);
  - expired and someone else now holds or owns the table → booking `refund_pending`;
  - paid after cancelling, or paid twice → refund the extra payment.
- **Refunds** run in the worker, locking booking → payment (same order as webhooks),
  committing per payment, and retrying while the provider is down.
- A **mock provider** implements the same interface with the same signing scheme (HMAC,
  timestamp, 5-minute tolerance), so every path runs without Stripe keys.

## Alternatives rejected
- **Extend the hold until checkout expires (30 min):** users could block tables for half
  an hour without paying. A 5-minute hold limits hoarding.
- **Charge first, then allocate:** money is taken before we know a table is available.
- **Webhook processing without dedupe:** at-least-once delivery would issue two tickets.

## Consequences
Every branch has a test in `backend/tests/integration/test_payments.py`, including
provider outages and 10 concurrent copies of the same webhook.
