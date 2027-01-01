# RCPL Security Audit

## Verified Controls (Code Inspection)
- **Password Hashing:** Argon2 via `pwdlib` (`PasswordHash((Argon2Hasher(),))`) with timing-equalizer dummy hash (`_DUMMY_HASH`) for unknown usernames.
- **Session Cookies:** Signed JWT (`HS256`), `HttpOnly`, `SameSite=Lax`, `Secure` when HTTPS or configured.
- **Server-side Logout:** `RevokedToken` table stores revoked `jti` values checked in `get_current_user()` and WebSocket authentication.
- **Security Headers Middleware:** `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: same-origin`, `Permissions-Policy`, and `Cache-Control: no-store` on `/api/*`.
- **Append-only Audit Log:** SQLite triggers `audit_logs_no_update` and `audit_logs_no_delete` block modification/deletion of `audit_logs`.
- **No Secrets Exported:** CSV/XLSX exports never include `password_hash`, JWTs, or `.env` secrets.

## Hardening Implemented in This Pass
- Enforced `is_locked`, `activate_at`, and `account_expires_at` checks during login (`auth.py`).
- Persisted `failed_login_attempts` on failed logins; auto-locks non-`SUPER_ADMIN` accounts once `max(configured_limit, 10)` attempts are reached.
- Invalidated older JWT cookies in `get_current_user()` when `token.iat + 2s < user.last_password_reset_at`.
- Strictly restricted `/api/super-admins/` CRUD and `/api/admins/` CRUD to `SUPER_ADMIN`.
- Protected the last active `SUPER_ADMIN` account from deactivation (`HTTP 409`).

## Residual Risks / Follow-ups
- Full multi-device immediate `force-logout` requires an additive `token_version` column on `users` embedded in JWTs.
- Production `backend/main.py` runs with `reload=False`; Uvicorn must be restarted (with approval) to load the updated Python code.
