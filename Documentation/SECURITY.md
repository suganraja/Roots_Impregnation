# Security

## Authentication & sessions
* Argon2 password hashes (`pwdlib`). Constant-time-ish login: unknown usernames run a dummy hash.
* Signed JWT in an `HttpOnly`, `SameSite=Lax` cookie (`Secure` over HTTPS or when `COOKIE_SECURE=true`). Session length from System Settings (1-24 h).
* **Server-side logout**: each token has a `jti`; logout stores it in `revoked_tokens`, so a stolen cookie stops working.
* **Brute-force protection**: per username+IP lockout (default 5 failures / 15 min, configurable) -> HTTP 429. Failed logins are audited.
* `AUTH_SECRET_KEY` is mandatory, min 32 chars, placeholder rejected at startup.
* WebSocket `/ws` requires the same cookie, checks revocation and active user.

## RBAC (unchanged roles: USER, ADMIN, SUPER_ADMIN)
Enforced by `require_roles()` on the backend; the frontend guards are only for UX. New routes: Audit, Settings, Backup = SUPER_ADMIN; Shifts write = ADMIN+; everything else = any authenticated user. Verified by `backend/tests/test_extended_api.py` for all three roles + unauthenticated.

## Data protection
* Audit log is append-only (SQLite triggers reject UPDATE/DELETE) and every sensitive action writes an audit event.
* RTSP credentials are stored server-side only; APIs return masked values; the connectivity API never returns URLs.
* CSV exports neutralise formula injection (`= + - @`).
* Backup names are validated with a strict regex (no path traversal); restore needs typed confirmation, verified checksum and creates a rollback point.
* Security headers: `X-Content-Type-Options`, `X-Frame-Options: DENY`, `Referrer-Policy`, `Permissions-Policy`; API responses are `no-store`. SPA file serving blocks `../` traversal.

## Still your responsibility
Run behind HTTPS (reverse proxy), restrict network access to the plant LAN, keep `.env` and `backend/data` out of version control, rotate `AUTH_SECRET_KEY` if exposed (all sessions end), and schedule off-machine copies of `backend/data/backups`.
