# RCPL User Accounts API Documentation

All endpoints require `ADMIN` or `SUPER_ADMIN` role (`ADMIN` is strictly scoped to `USER` accounts they created; `USER` accounts cannot access any endpoint).

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/api/users/overview` | Counts (incl. `expired_accounts`), departments, `expiring_soon`, `expired_accounts`, real `security_notifications` (with ack state), trends |
| `GET` | `/api/users/` | Backend-paginated, filtered, sorted user list (`q`, `department`, `status`, `created_from`, `created_to`, `sort`, `page`, `page_size`) |
| `GET` | `/api/users/{user_id}` | Full user metadata + account change history (`AuditLog`) |
| `GET` | `/api/users/check-username?username=` | Live username availability check |
| `POST` | `/api/users/` | Create account (`role="USER"` enforced server-side) |
| `PATCH` | `/api/users/{user_id}` | Update profile, status, `must_change_password`, `activate_at`, `account_expires_at` |
| `POST` | `/api/users/{user_id}/reset-password` | Reset password, set `last_password_reset_at` (invalidates older JWTs) |
| `POST` | `/api/users/{user_id}/unlock` | Clear lock & reset `failed_login_attempts` |
| `POST` | `/api/users/{user_id}/force-logout` | Clear `last_activity_at` & log `USER_FORCE_LOGOUT` |
| `POST` | `/api/users/bulk-status` | Bulk `activate`, `deactivate`, or `unlock` |
| `POST` | `/api/users/security-notifications/{event_id}/acknowledge` | Append `SECURITY_NOTIFICATION_ACK` audit record |
| `GET` | `/api/users/audit-logs` | Filtered, paginated user activity & auth logs (`q`, `user_q`, `action`, `date_from`, `date_to`, `page`, `page_size`) |
| `GET` | `/api/users/export.csv` | Filtered CSV export (`report_type`, `q`, `department`, `status`, `date_from`, `date_to`) |
| `GET` | `/api/users/export.xlsx` | Filtered XLSX export (Users + Activity Log sheets) |
