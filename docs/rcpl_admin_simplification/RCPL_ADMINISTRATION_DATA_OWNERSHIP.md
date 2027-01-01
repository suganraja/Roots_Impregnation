# RCPL Administration Data Ownership

| Data Category | Single Primary Owner | Backing Backend API(s) |
|---|---|---|
| High-level counts & critical alerts | `Overview` | `GET /api/super-admins/overview`, `GET /api/users/overview` |
| `USER` account data & lifecycle | `User Accounts` | `/api/users/*` |
| `ADMIN` account data | `Admin Accounts` | `/api/admins/*` |
| `SUPER_ADMIN` account data | `Super Admin Accounts` | `/api/super-admins/*` |
| Lockouts, recovery queue, expiring/expired, alerts & ack | `Security & Recovery` | `/api/auth/recovery/requests`, `/api/users/?status=LOCKED`, `/api/users/overview`, `POST /api/users/security-notifications/{id}/acknowledge` |
| Chronological auth/audit history & exports | `Activity, Audit & Reports` | `/api/audit` (`SUPER_ADMIN`), `/api/users/audit-logs` (`ADMIN`), `/api/users/export.*`, `/api/audit/export.csv` |

No backend endpoints or database tables were deleted, preserving compatibility with legacy standalone routes and other modules.
