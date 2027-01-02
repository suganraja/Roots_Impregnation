# RCPL Administration API Documentation

- `GET /api/super-admins/overview` (`ADMIN` / `SUPER_ADMIN` scoped) — returns `users`, `admins`, `super_admins`, `security` (including `total_locked`, `pending_recovery_requests`, `expired_accounts`, `expiring_accounts`, `recent_security_events`), and backward-compatible `counts`.
- `GET /api/super-admins/reports/export.csv` & `/export.xlsx` — complete filtered CSV/XLSX report engine (RBAC enforced).
- `GET/POST /api/super-admins/`, `GET/PATCH /api/super-admins/{sa_id}`, `POST .../reset-password`, `.../unlock`, `.../force-logout` (`SUPER_ADMIN` only).
- `GET/POST /api/admins/`, `PATCH /api/admins/{admin_id}`, `POST .../reset-password`, `.../unlock`, `.../force-logout` (`SUPER_ADMIN` only).
- `GET /api/users/overview`, `GET/POST /api/users/`, `GET/PATCH /api/users/{user_id}`, `POST .../reset-password`, `.../unlock`, `.../force-logout`, `.../bulk-status`, `.../security-notifications/{event_id}/acknowledge`, `GET /api/users/audit-logs`, `GET /api/users/export.csv`, `GET /api/users/export.xlsx`.
- `POST/GET/PATCH /api/auth/recovery/requests` (`SUPER_ADMIN` reviews `USER` + `ADMIN`; `ADMIN` reviews owned `USER` only).
- `POST /api/auth/login`, `GET /api/auth/me`, `POST /api/auth/logout`.
