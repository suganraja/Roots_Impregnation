# RCPL Final Production Readiness

## Current Status: **Code Complete — Pending Runtime Verification**
Production readiness is **NOT** claimed until the CMD build, Python compilation, Uvicorn restart, and browser/RBAC checks listed below pass.

## Completed & Statically Verified
- **Unified Administration & Security Module (`AdministrationSecurity.jsx`)** simplified to **6 distinct, zero-overlap sections**:
  1. `Overview` (high-level counts + critical alerts; explicit loading/error states)
  2. `User Accounts` (`<UsersPage embedded />`, no duplicate tabs or KPI strip)
  3. `Admin Accounts` (`SUPER_ADMIN` only)
  4. `Super Admin Accounts` (`SUPER_ADMIN` only, last-active protection)
  5. `Security & Recovery` (locked accounts, recovery queue, alerts w/ ack, expiring/expired)
  6. `Activity, Audit & Reports` (single chronological `audit_logs` table + CSV/XLSX exports)
- **Backend Hardening:** `auth.py` (lockout, activation, expiry, failed attempts, password-reset session invalidation, matching `secure` flag on cookie delete), `users.py` (pagination, filtering, sorting, security notifications + ack, 8 filtered CSV/XLSX exports), `admins.py` (metadata, unlock, force-logout), `super_admins.py` (CRUD + last-active guard + overview), `recovery.py` (`SUPER_ADMIN` reviews `USER` + `ADMIN`).
- **Logout Bug Fixed:** `App.jsx` `<ConfirmDialog>` props fixed (`open`, `children`, `confirmLabel`) + `api.jsx` duplicate-click guard, cross-tab logout sync, and history cleanup.
- **Safety:** `RCPL_FULL.db`, existing accounts/hashes, audit history, CCTV streams, YOLO, ByteTrack, basket/batch tracking, and Water Management were **not modified**.

## Implemented But NOT Runtime-Verified
- Backend Python syntax/import checks (`py_compile`).
- Frontend Vite production build (`npm run build`).
- Live RBAC negative tests and `SUPER_ADMIN` last-active `409` test.
- Browser UI walkthrough across all 6 sections and Logout flow.

## Remaining Open Item
- **Multi-device immediate `force-logout`:** Currently clears `last_activity_at` and invalidates older JWTs on password reset (`iat < last_password_reset_at`). Full immediate invalidation of all existing JWT cookies on `force-logout` without password reset requires an additive `token_version` column on `users` embedded in JWTs.

## Go-Live Steps (Execute in `cmd.exe`)
1. Back up `backend\data\RCPL_FULL.db`.
2. Run `py_compile` on backend API files.
3. Run `npm run build` in `frontend\`.
4. Restart Uvicorn (`Ctrl+C`, then `.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000`).
5. Verify `/administration`, Logout, exports, and RBAC in the browser.
