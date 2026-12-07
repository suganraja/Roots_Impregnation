# RCPL Impregnation Monitor — codebase skill for coding agents

Purpose: help any coding agent understand this repository quickly, using the project docs as the source of truth. Read this before editing code.

## 1. What this project is

**RCPL Impregnation Monitor** — an AI-powered industrial basket tracking & process monitoring system. It watches loaded baskets through a four-stage impregnation process (Z1 → Z2 → Z3 → Z4) using CCTV/RTSP video, a custom YOLO model (`backend/models/best.pt`), ByteTrack tracking, and a real-time process engine. Results are stored in SQLite (default) / PostgreSQL and shown in a React dashboard.

Key docs (all in `Documentation/`):
- `README.md` — overview, features, stack, setup, security, testing, contributing
- `ARCHITECTURE.md` — modular monolith layout, table ownership, request flow
- `API_REFERENCE.md` — all `/api/*` endpoints grouped by module
- `FEATURE_MATRIX.md` — feature list & module coverage
- `SECURITY.md` — security rules
- `DEPLOYMENT.md` — deployment instructions
- `backend/README.md`, `frontend/README.md` — per-service setup

## 2. Tech stack

Backend (Python 3.10–3.12, `uv`):
- FastAPI (REST), SQLAlchemy ORM, SQLite default / PostgreSQL optional
- OpenCV video processing, Ultralytics YOLO detection, ByteTrack tracking
- WebSocket real-time updates, openpyxl Excel reports, pytest
- Entrypoint: `backend/main.py` (also `uv run main.py`)

Frontend (React + Vite + Tailwind CSS, `npm`):
- `frontend/src/api.jsx` — fetch helper + AuthProvider + LiveProvider (WebSocket) + zone constants
- Built to `frontend/dist`, served by FastAPI on one port (`http://localhost:8000`) or dev at `:5173`

## 3. Backend module map (`backend/app/`)

| Module | Responsibility |
|---|---|
| `api/` | Thin HTTP routers (one per feature): auth, users, admins, logs, recovery, cameras, uploads, sessions, batches, digital_log, machines, shifts, analytics, audit, system_settings, backup, notifications, help_support, profile, connection, sidebar_settings |
| `core/` | Config, runtime DB-backed settings, audit helper |
| `database/` | `models.py` (existing tables), `models_ext.py` (new additive tables only), `session.py` (engine, migrations, audit triggers) |
| `detection/` | YOLO + ByteTrack pipeline (`detector.py` loads `best.pt` once at startup) |
| `tracking/` | Tracker association |
| `zones/` | Zone geometry + zone store (`ensure_camera` creates default cameras CAM-01..CAM-05) |
| `events/` | Process engine / zone state machine |
| `batch_manager/` | DB sink + queries for batches |
| `reports/` | Excel writers |
| `websocket/` | Connection hub |
| `services/` | Shared services |
| `scripts/` | `generate_secret.py`, `create_super_admin.py`, `ensure_env_secrets.py`, `reset_admin_password.py` |

Request flow: browser → `/api/*` (session cookie) → dependency `get_current_user` / `require_roles` → handler → `session_scope()` transaction → audit write in same transaction.

## 4. Four-zone process & batch logic (critical business rules)

Zone sequence (fixed): **Z1 VIP → Z2 Drain Tank 1 → Z3 Drain Tank 2 → Z4 Cold Water Tank → Batch Completed**.

Batch creation (only when ALL true):
- Loaded basket (YOLO class 2) detected inside Z1
- ≥ 80% zone-entry overlap
- Confirmed for at least 2 seconds

Batch ID format: `RCPL-YYYYMMDD-NNNN`

Batch statuses: ACTIVE (green) | NEEDS_REVIEW (yellow) | COMPLETED (blue) | INCOMPLETE (red)

YOLO classes: 0 = Crane Hook (supplementary evidence), 1 = Empty Basket (detection only, no batch), 2 = Loaded Basket (main tracking object).

Tracking reliability rules:
- Basket disappearance is NOT automatically a zone exit; hidden baskets keep their batch identity
- Ambiguous tracker identity → manual review
- Duplicate events prevented by DB constraints
- Out-of-order zone transitions are flagged
- Empty baskets never create production batches
- Durations computed from event timestamps

## 5. Database table ownership (`Documentation/ARCHITECTURE.md`)

Identity: users, password_recovery_requests, revoked_tokens
Production: batches, zone_visits, batch_events, anomalies, review_history
Zones/Cameras/Video: zone_configs, cameras, video_jobs, analysis_sessions
Machines: machines, machine_telemetry, machine_connection_logs
Logs: digital_logs
Shifts: shifts, shift_handovers
Settings: system_settings
Notifications: notifications, notification_reads, notification_preferences
Support: support_tickets
Audit: audit_logs (append-only)
Backup: files + sidecar JSON in `backend/data/backups` (NOT in DB)

Rule: existing tables were NOT altered; new tables are created only if missing. No production data migrated or deleted.

## 6. API reference (from `Documentation/API_REFERENCE.md`)

Interactive docs: `/docs` (Swagger) while server runs.
Public (no cookie): `GET /api/health`, `POST /api/auth/login`, `POST /api/auth/logout`, `POST /api/auth/recovery/requests`.
Everything else needs a session cookie; roles enforced server-side.

Main router groups: authentication, user-management, admin-management, activity-logs, password-recovery, backup, batches, cameras, digital-log, machines, reports, sessions, shifts, analytics, audit, system_settings, notifications, help_support, profile, connection, uploads, logs.

WebSocket: `/ws` — authenticated via session cookie (JWT HS256, type "access"); broadcasts session updates to `LiveProvider` in the frontend.

SPA: when `frontend/dist` exists, FastAPI serves it; unknown non-API paths fall back to `index.html`; real API 404s stay 404.

## 7. Frontend key patterns (`frontend/src/`)

- `api.jsx`: `api(path, opts)` fetch wrapper (throws Error with `.status` on non-ok), `useAuth` (cookie-based session via `/api/auth/me`), `AuthProvider`, `LiveProvider` (WebSocket auto-reconnect, ping every 20s, handles `session` messages), `usePoll`, `fmtDur`, `ZONE_NAMES`/`ZONE_COLORS` (Z1..Z4).
- `App.jsx`, `main.jsx`, `index.css` (Tailwind)
- `components/`, `pages/` — UI pages for dashboard, batches, cameras, settings, etc.

Zone color mapping differs slightly between docs (README: Z1 blue, Z2 teal, Z3 purple, Z4 orange) and frontend (`api.jsx`: Z1 #3b82f6, Z2 #f59e0b, Z3 #a855f7, Z4 #06b6d4). Follow the frontend constants when touching UI.

## 8. How to run & test

Backend (from `backend/`):
```
uv sync
source .venv/bin/activate
uv run scripts/ensure_env_secrets.py
uv run scripts/create_super_admin.py   # create first Super Admin once
uv run main.py                          # server on :8000
uv run pytest tests -q                  # tests
uv run tests/e2e_sample_video.py /path/to/video.mp4 /path/to/output
```

Frontend (from `frontend/`):
```
npm ci
npm run dev     # :5173
npm run build   # then FastAPI serves dist on :8000
```

Secrets: `.env` is created by `ensure_env_secrets.py`; never commit `.env`, API keys, passwords, or camera RTSP credentials. Preserve the existing camera encryption key when a DB holds encrypted camera credentials.

## 9. Rules when editing (do not break)

- Preserve existing API contracts, four-zone tracking engine, YOLO/ByteTrack integration, batch management, and video processing behaviour.
- New DB tables only; never alter existing tables; additive migrations via `models_ext.py` / `session.py`.
- Keep `.env` and secrets out of git; never expose camera RTSP credentials in frontend responses.
- SAP integration is NOT active (future capability only) — do not assume SAP connectivity.
- One SQLite database, module-owned tables; audit write happens in the same transaction as the change.
- When adding a route: add router in `backend/app/main.py`, document it, keep role enforcement via `require_roles`.
- Frontend calls backend through `api.jsx`; keep `ZONE_NAMES`/`ZONE_COLORS` consistent.

## 10. Safety & security recap (`Documentation/SECURITY.md`)

- Never upload/publish `.env`, API keys, passwords, DB credentials
- Keep encryption keys secure; don't expose RTSP credentials in frontend
- Role-based access; login lockout; server-side logout; audit logging
- Backup/restore files live in `backend/data/backups`
