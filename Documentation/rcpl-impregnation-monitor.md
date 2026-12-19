# RCPL Impregnation Monitor — codebase skill for coding agents

Purpose: help any coding agent understand this repository quickly, using the project docs as the source of truth. Read this before editing code.

## 1. What this project is

**RCPL Impregnation Monitor** — an AI-powered industrial basket tracking & process monitoring system. It contains a legacy four-zone recorded-video workflow and a separate seven-zone Global LIVE factory workflow. Both use CCTV/video, YOLO detection, tracking, and persisted process events, with distinct process paths.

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

## 4. Legacy video process and Global LIVE factory rules

### Legacy recorded-video process

Zone sequence (fixed): **Z1 VIP → Z2 Drain Tank 1 → Z3 Drain Tank 2 → Z4 Cold Water Tank → Batch Completed**.

The legacy Video Analysis engine retains this four-zone sequence. It is not the Global LIVE factory route.

### Global LIVE seven-zone process

| Camera | Assigned zones |
|---|---|
| CAM-01 | Z1 VIP Tank (capacity 2), Z2 Drain Tank 1 (capacity 1) |
| CAM-02 | Z3 Drain Tank 2 (capacity 1) |
| CAM-03 | Z4 Cold Water 1 (capacity 1) |
| CAM-04 | Z5 Hot Water 1 (capacity 1) |
| CAM-05 | Z6 Cold Water 2 or Z7 Hot Water 2 (capacity 1 each) |

For Global LIVE batches, slot 2 routes to Z2 and slot 1 to Z3. Z6 and Z7 are alternative routes and cannot both be newly configured. Historical records are reported without rewriting them.

Batch creation (only when ALL true):
- Loaded basket (YOLO class 0) detected inside Z1
- ≥ 80% zone-entry overlap
- Confirmed for at least 2 seconds

Batch ID format: `RCPL-YYYYMMDD-NNNN`

Batch statuses: ACTIVE (green) | NEEDS_REVIEW (yellow) | COMPLETED (blue) | INCOMPLETE (red)

YOLO classes: 0 = Loaded Basket (main tracking object), 1 = Empty Basket (detection only, no batch).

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

- `api.jsx`: `api(path, opts)` fetch wrapper (throws Error with `.status` on non-ok), `useAuth` (cookie-based session via `/api/auth/me`), `AuthProvider`, `LiveProvider` (WebSocket auto-reconnect, ping every 20s), `usePoll`, `fmtDur`, and zone constants covering Z1..Z7.
- `App.jsx`, `main.jsx`, `index.css` (Tailwind)
- `components/`, `pages/` — UI pages for dashboard, batches, cameras, settings, etc.

Use the current frontend zone constants for display names and colors; camera ownership and factory capacities are defined by the backend Global LIVE zone definitions.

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

- Preserve existing API contracts, the legacy four-zone video engine, the separate seven-zone Global LIVE rules, YOLO/ByteTrack integration, batch management, and video processing behaviour.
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
