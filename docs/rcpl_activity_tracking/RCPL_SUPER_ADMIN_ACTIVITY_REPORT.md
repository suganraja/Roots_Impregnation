# RCPL Super Admin Activity Report

- **Workspace:** `Administration & Security → Activity, Audit & Reports → SUPER_ADMIN Activity` (`SUPER_ADMIN` only)
- **Endpoints:** `GET /api/activity/role/SUPER_ADMIN`, `GET /api/activity/sessions/SUPER_ADMIN`, `GET /api/activity/timeline/{account_id}`, `GET /api/activity/export.csv?role=SUPER_ADMIN`, `GET /api/activity/export.xlsx?role=SUPER_ADMIN`.
- **RBAC:** Strictly restricted to `SUPER_ADMIN`; `ADMIN` and `USER` receive `HTTP 403`.
