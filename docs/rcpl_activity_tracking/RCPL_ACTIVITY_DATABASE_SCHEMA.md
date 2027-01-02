# RCPL Activity Database Schema

Reuses the existing append-only `audit_logs` table (no new table or migration required):
- `id`: Event ID (PK)
- `actor_user_id`: FK → `users.id` (nullable)
- `actor_username`: Actor username
- `action`: Event type (`LOGIN`, `LOGOUT`, `PAGE_VIEW`, `BUTTON_CLICK`, `USER_CREATED`, etc.)
- `resource_type`: Module / entity type
- `resource_id`: Target record ID or route
- `details` (JSON): `actor_role`, `module`, `page`, `route`, `previous_page`, `description`, `result`, `failure_reason`, `related_record_id`, `ip`, `browser`, `os`, `session_ref`, sanitized `meta`
- `created_at`: Timestamp (indexed)

Protected by SQLite triggers `audit_logs_no_update` and `audit_logs_no_delete`.
