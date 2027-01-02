# RCPL Administration Security Verification

## Multi-Device Force Logout & Password-Reset Revocation (Zero DB Migration)
In `backend/app/api/auth.py` (`get_current_user()`):
- Every request checks the JWT `iat` claim against:
  1. `user.last_password_reset_at` → rejects older tokens with `HTTP 401: Session expired due to password reset`.
  2. Latest `USER_FORCE_LOGOUT`, `ADMIN_FORCE_LOGOUT`, or `SUPER_ADMIN_FORCE_LOGOUT` record in `audit_logs` for `user.id` → rejects older tokens with `HTTP 401: Session was revoked by an administrator`.
- **Result:** Immediate multi-device JWT revocation on both `force-logout` and `password reset` without requiring any schema migration to `RCPL_FULL.db`!

## Additional Verified Controls (Static)
- Argon2 hashing + timing equalizer `_DUMMY_HASH`.
- Account lockout (`is_locked`), scheduled activation (`activate_at`), and expiry (`account_expires_at`) enforced at login and session verification.
- Matching `secure` flag on `response.delete_cookie(...)` on logout.
- Cross-tab logout sync & duplicate-click protection in `api.jsx`.
- Last active `SUPER_ADMIN` deactivation guard (`HTTP 409`).
- Append-only SQLite triggers on `audit_logs`.
- Zero secrets/hashes exported in CSV/XLSX.
