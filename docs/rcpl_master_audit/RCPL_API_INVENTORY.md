# RCPL API Inventory (Administration & Security)

## Authentication (`/api/auth`)
- `POST /api/auth/login` — Enhanced with lock/expiry/activation checks, failed attempt persistence, and auto-lockout
- `GET /api/auth/me`
- `POST /api/auth/logout`

## User Management (`/api/users`) — `ADMIN` (owned) / `SUPER_ADMIN`
- `GET /api/users/overview`
- `GET /api/users/check-username`
- `GET /api/users/audit-logs`
- `GET /api/users/export.csv`
- `GET /api/users/export.xlsx`
- `GET /api/users/`
- `GET /api/users/{user_id}`
- `POST /api/users/`
- `PATCH /api/users/{user_id}`
- `POST /api/users/{user_id}/reset-password`
- `POST /api/users/{user_id}/unlock`
- `POST /api/users/{user_id}/force-logout`
- `POST /api/users/bulk-status`

## Admin Management (`/api/admins`) — `SUPER_ADMIN` only
- `GET /api/admins/`
- `POST /api/admins/` (extended with optional metadata)
- `PATCH /api/admins/{admin_id}` (extended with optional metadata)
- `POST /api/admins/{admin_id}/reset-password` (sets `last_password_reset_at`, `must_change_password`)
- `POST /api/admins/{admin_id}/unlock` *(NEW)*
- `POST /api/admins/{admin_id}/force-logout` *(NEW)*

## Super Admin Management (`/api/super-admins`) — **NEW**
- `GET /api/super-admins/overview` (`ADMIN` / `SUPER_ADMIN` scoped)
- `GET /api/super-admins/` (`SUPER_ADMIN` only)
- `GET /api/super-admins/{sa_id}` (`SUPER_ADMIN` only)
- `POST /api/super-admins/` (`SUPER_ADMIN` only)
- `PATCH /api/super-admins/{sa_id}` (`SUPER_ADMIN` only, protects last active Super Admin)
- `POST /api/super-admins/{sa_id}/reset-password` (`SUPER_ADMIN` only)
- `POST /api/super-admins/{sa_id}/unlock` (`SUPER_ADMIN` only)
- `POST /api/super-admins/{sa_id}/force-logout` (`SUPER_ADMIN` only)

## Recovery, Activity & Audit
- `POST /api/auth/recovery/requests`, `GET /api/auth/recovery/requests`, `PATCH /api/auth/recovery/requests/{request_id}` (`SUPER_ADMIN` now sees `USER` + `ADMIN`)
- `GET /api/logs/users`, `GET /api/logs/admins`
- `GET /api/audit`, `GET /api/audit/facets`, `GET /api/audit/export.csv`
