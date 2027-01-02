# RCPL User Activity Report

- **Workspace:** `Administration & Security → Activity, Audit & Reports → USER Activity`
- **Endpoints:** `GET /api/activity/role/USER`, `GET /api/activity/sessions/USER`, `GET /api/activity/timeline/{account_id}`, `GET /api/activity/export.csv?role=USER`, `GET /api/activity/export.xlsx?role=USER`.
- **RBAC:** `USER` can view own records only; `ADMIN` can view owned `USER` accounts; `SUPER_ADMIN` can view all `USER` accounts.
