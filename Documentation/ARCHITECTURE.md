# Architecture (modular monolith)

```
frontend/  React + Vite + Tailwind  ->  built to frontend/dist, served by FastAPI on one port
backend/app/
  api/         HTTP routers (thin): auth, users, admins, logs, recovery, cameras, uploads, sessions, batches,
               digital_log, machines | NEW: shifts, analytics (reports), audit, system_settings, backup,
               notifications, help_support, profile, connection
  core/        config, runtime_settings (DB-backed settings), audit helper
  database/    models.py (existing tables), models_ext.py (new additive tables), session.py (engine, migrations, audit triggers)
  detection/   YOLO + ByteTrack pipeline      tracking/  association      zones/  geometry + store
  events/      process engine (zone state machine)    batch_manager/  DB sink + queries
  reports/     Excel writers      websocket/  hub
backend/tests/ pytest (engine, zones, report rows, API, extended API)
backend/scripts/ generate_secret.py, create_super_admin.py, ensure_env_secrets.py
```

## Table ownership
| Module | Tables |
|---|---|
| Identity | users, password_recovery_requests, revoked_tokens |
| Production | batches, zone_visits, batch_events, anomalies, review_history |
| Zones / Cameras / Video | zone_configs, cameras, video_jobs, analysis_sessions |
| Machine connectivity | machines, machine_telemetry, machine_connection_logs |
| Logs | digital_logs |
| Shifts | shifts, shift_handovers |
| Settings | system_settings |
| Notifications | notifications, notification_reads, notification_preferences |
| Support | support_tickets |
| Audit | audit_logs (append-only) |
| Backup | files + sidecar JSON in `backend/data/backups` (deliberately not in the DB) |

One SQLite database, module-owned tables. Existing tables were **not altered** by this build; new tables are created only if missing. No production data is migrated or deleted.

## Request flow
Browser -> `/api/*` (cookie) -> router dependency `get_current_user` / `require_roles` -> handler -> `session_scope()` (transaction) -> audit write in the same transaction.
