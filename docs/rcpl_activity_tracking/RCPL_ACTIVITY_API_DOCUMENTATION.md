# RCPL Activity API Documentation

| Method | Endpoint | Auth / RBAC | Purpose |
|---|---|---|---|
| `POST` | `/api/activity/event` | Any authenticated | Record sanitized, deduplicated client interaction or page navigation |
| `GET` | `/api/activity/role/{role}` | Role-scoped | Filterable, sortable, paginated role-wise activity (`USER`, `ADMIN`, `SUPER_ADMIN`, `ALL`) |
| `GET` | `/api/activity/timeline/{account_id}` | Owner / Admin / Super Admin | Chronological individual account timeline (`oldest` / `newest`) + `tracking_available_from` |
| `GET` | `/api/activity/sessions/{role}` | `ADMIN` (Users) / `SUPER_ADMIN` (All) | Login & session history with IP, browser, OS, safe `session_ref`, status |
| `GET` | `/api/activity/export.csv` | `ADMIN` / `SUPER_ADMIN` | Filtered role-wise CSV export |
| `GET` | `/api/activity/export.xlsx` | `ADMIN` / `SUPER_ADMIN` | Filtered role-wise XLSX export |
