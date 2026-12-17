# LinkedIn post (draft)

Every number below is measured, on one laptop (i5-8250U, 16 GB). Sources:
`README.md` and `loadtest/README.md`.

---

What happens when 500 people try to book the same New Year's Eve table at the same second?

I built Table27 to find out: a booking system for (fictional) Dubai venues with a live
table map, a virtual queue, 5-minute holds, payments and single-use QR tickets.

What I'm proudest of is the proof, not the features:

🔒 500 concurrent requests for one table → exactly 1 booking, 499 clean "sorry, taken"
responses. Row locks plus a partial unique index, so even a buggy code path can't double-book.

💸 Late payments handled: if money lands after a hold expired and the table is gone,
it's refunded automatically. Webhooks are deduplicated in the same transaction as their effects.

🎟️ HMAC-signed QR tickets that scan exactly once, even with 20 simultaneous scans.

📈 Load testing with k6 found my real bottleneck: password hashing (Argon2 defaults,
215 ms of CPU per login) was blocking the event loop. With 10 logins/s, browsing p95 was
9.3 seconds. After switching to OWASP's parameters and moving hashing off the event loop:
40 ms, and throughput went from 64 to 156 req/s.

🛡️ A STRIDE threat model with a test for each application-level attack, plus Semgrep,
Trivy and Gitleaks in CI. Trivy caught critical CVEs in my own dependency versions, which
I upgraded.

Stack: FastAPI, PostgreSQL, Redis, Celery, Next.js, WebSockets, Docker Compose,
Prometheus/Grafana, Playwright, k6.

Honest limits: the Stripe path hasn't run against test mode yet (it uses a mock provider
with the same interface), and the capacity numbers come from one laptop.

Code, ADRs and all the numbers: https://github.com/Laiba-Qayyum/table27

#SoftwareEngineering #Python #PostgreSQL #SystemDesign #BackendDevelopment
