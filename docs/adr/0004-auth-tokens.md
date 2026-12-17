# ADR 0004: Short-lived access token in memory, rotating refresh token in a cookie

**Status:** accepted

## Decision
- **Access token:** 10-minute HS256 JWT, returned in the response body, kept **only in
  JavaScript memory** and sent as `Authorization: Bearer`. Because it is never a cookie,
  ordinary API calls are not exposed to CSRF.
- **Refresh token:** a random 256-bit value in an `httpOnly; SameSite=Strict` cookie
  scoped to `/api/auth`, stored server-side as a SHA-256 hash. It rotates on every use;
  reuse of an old token revokes the user's whole token family (theft detection).
- The two cookie endpoints (refresh, logout) also require `X-Requested-With` and check
  `Origin`: three layers of CSRF protection.
- Passwords use Argon2id (parameters in ADR 0005).

## Alternatives rejected
- **JWT in localStorage:** readable by any XSS for as long as the token is valid.
- **Long-lived JWT only:** cannot be revoked.
- **Server-side session cookie on every call:** simple and revocable, but then every
  endpoint needs CSRF protection and every request needs a session lookup.

## Consequences
A page reload calls `/api/auth/refresh` once to get a new access token. An access token
cannot be revoked during its 10 minutes; for this product that window is acceptable.
