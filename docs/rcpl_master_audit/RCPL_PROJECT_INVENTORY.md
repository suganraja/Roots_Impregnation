# RCPL Project Inventory

- **Project Root:** `C:\Users\pc\Documents\RCPL-ROOTS\Roots_Impregnation`
- **Backend:** FastAPI + SQLAlchemy + SQLite (`backend/app/main.py`, `backend/main.py`)
- **Frontend:** React + Vite (`frontend/src/App.jsx`, `frontend/src/pages/*`, `frontend/src/components/*`)
- **Primary Database:** `backend/data/RCPL_FULL.db` (SQLite, WAL mode, foreign keys ON, append-only audit triggers)
- **Production Model:** `backend/models/best.pt` (2-class YOLO: `loaded_basket`, `empty_basket`)

## Core Backend Routers (`backend/app/api/`)
- `auth.py` — Login, logout, `/me`, JWT cookie session, Argon2 hashing, rate limiting, lockout/expiry enforcement
- `users.py` — User CRUD, overview, username check, unlock, force logout, bulk status, audit logs, CSV/XLSX exports
- `admins.py` — Admin CRUD, metadata, unlock, force logout, password reset (`SUPER_ADMIN` only)
- `super_admins.py` — **NEW** Super Admin CRUD, last-active protection, unlock, force logout, unified overview (`SUPER_ADMIN` / `ADMIN` scoped)
- `recovery.py` — Password recovery request submission and review (`ADMIN` scoped to owned users; `SUPER_ADMIN` sees `USER` + `ADMIN`)
- `logs.py` — Scoped user and admin activity logs
- `audit.py` — Append-only global audit log search, facets, and CSV export (`SUPER_ADMIN` only)
- `cameras.py`, `global_live.py`, `global_live_runtime.py`, `video_analysis_5cam.py`, `batches.py`, `evidence.py`, `digital_log.py`, `machines.py`, `shifts.py`, `analytics.py`, `system_settings.py`, `backup.py`, `notifications.py`, `help_support.py`, `profile.py`, `connection.py`, `water_monitoring.py`, `master_dashboard.py`, `uploads.py`, `sessions.py`, `memory_video.py`

## Key Frontend Routes (`frontend/src/App.jsx`)
- `/administration` — **NEW** unified `Administration & Security` module (7 internal tabs)
- Legacy routes preserved for backward compatibility: `/users`, `/admins`, `/logs`, `/audit`, `/recovery-requests`
- Core operations routes untouched: `/`, `/live`, `/video`, `/camera`, `/zones`, `/batches`, `/basket-evidence`, `/notifications`, `/digital-dashboard`, `/reports`, `/settings`, `/backup`, `/profile`, `/help`, `/connection`
