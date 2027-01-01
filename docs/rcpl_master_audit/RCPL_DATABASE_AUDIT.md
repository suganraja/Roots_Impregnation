# RCPL Database Audit

- **Engine:** SQLite (`WAL` mode, `foreign_keys=ON`, `busy_timeout=5000ms`, `NullPool` for file DBs)
- **Production Safety Guard:** `init_db()` refuses to silently create an empty SQLite file when the configured DB is missing unless `ALLOW_CREATE_DB=true`.
- **Tables Verified in Models:** `cameras`, `zone_configs`, `batches`, `zone_visits`, `batch_events`, `anomalies`, `video_jobs`, `analysis_sessions`, `digital_logs`, `users`, `review_history`, `audit_logs`, `password_recovery_requests`, `machines`, plus additive tables in `models_ext.py` (`shifts`, `shift_handovers`, `system_settings`, `notifications`, `notification_reads`, `notification_preferences`, `support_tickets`, `revoked_tokens`, `cleaning_verifications`).

## Changes Made in This Pass
- **Zero destructive operations.** No tables dropped, recreated, or truncated.
- **Zero new migrations required** for this pass — `super_admins.py`, `admins.py`, `auth.py`, and `recovery.py` reuse the already-defined additive columns on `users` (`email`, `employee_id`, `department`, `designation`, `must_change_password`, `is_locked`, `failed_login_attempts`, `last_activity_at`, `last_password_reset_at`, `account_expires_at`, `activate_at`).
- Existing users, password hashes, roles, audit logs, recovery requests, Basket IDs, Batch IDs, and impregnation records remain untouched.
