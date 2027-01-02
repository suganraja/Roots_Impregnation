# RCPL Admin Activity Report

- **Workspace:** `Administration & Security → Activity, Audit & Reports → ADMIN Activity` (`SUPER_ADMIN` only)
- **Endpoints:** `GET /api/activity/role/ADMIN`, `GET /api/activity/sessions/ADMIN`, `GET /api/activity/timeline/{account_id}`, `GET /api/activity/export.csv?role=ADMIN`, `GET /api/activity/export.xlsx?role=ADMIN`.
- **RBAC:** `ADMIN` may view only their own activity; `SUPER_ADMIN` can view all `ADMIN` activity.
