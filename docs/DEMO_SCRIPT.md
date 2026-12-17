# 45-second demo video script

Screen-record at 1080×1920 (phone) or 1920×1080 with the phone view centred. Stack running
with `docker compose up`. Pre-open a second browser profile logged in as admin on `/admin/scan`.

| Time | On screen | Voice-over |
|---|---|---|
| 0:00–0:05 | Home page, venues | "New Year's Eve in Dubai. Everyone wants the same tables at the same second. This is Table27." |
| 0:05–0:12 | Sign up, open Skyline Terrace, "You're in" badge, live map | "There's a virtual queue so the rush doesn't become a stampede, and a live map over WebSockets." |
| 0:12–0:18 | Tap a table, Hold, countdown on My bookings | "A tap holds the table for five minutes. Two people tapping at once? Exactly one wins: row locks plus a database constraint." |
| 0:18–0:22 | Split screen: terminal showing `race results: {201: 1, 409: 499}` | "I tested that with 500 simultaneous requests." |
| 0:22–0:28 | Pay now, mock checkout, Confirmed | "Payments are idempotent; if money lands after the hold expired and the table is gone, it's refunded automatically." |
| 0:28–0:35 | Ticket QR, then admin scanner: VALID, scan again: ALREADY USED | "The ticket is an HMAC-signed QR code. It scans once; a screenshot shared with a friend doesn't work." |
| 0:35–0:42 | Grafana dashboard, then the before/after table from the README | "Load testing found password hashing was blocking everything. Fixing it took p95 from 9.3 seconds to 40 milliseconds." |
| 0:42–0:45 | README with architecture diagram, repo URL | "Code, tests, threat model and numbers: link below." |

Check before recording: every number said aloud appears in `README.md` or
`loadtest/README.md`.
