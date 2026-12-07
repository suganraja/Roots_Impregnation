# Deployment

## Local development (Linux)

Requirements: Python 3.12, `uv`, Node.js 18+, and npm.

Prepare the backend once:

```bash
cd backend
uv sync
uv run scripts/ensure_env_secrets.py
uv run scripts/create_super_admin.py
```

The admin creation command is only for first-time setup. Keep `.env` and database files private.

Start the backend from `backend/`:

```bash
uv run main.py
```

In another terminal, start the frontend:

```bash
cd frontend
npm ci
npm run dev
```

Open http://localhost:5173. For single-port operation, run `npm run build` in `frontend/`; FastAPI then serves the built UI at http://localhost:8000.

## Database

The default SQLite database is `backend/data/RCPL _FULL.db`. Keep a backup before first start; new tables are added automatically and existing ones are preserved. The previous `rcpl.db` is not used by default.

## HTTPS and backups

For production, put nginx/Caddy or another trusted reverse proxy in front, set `COOKIE_SECURE=true`, and forward WebSocket `/ws`. Use the Data Backup & Recovery page and copy `backend/data/backups` off-machine regularly.

## Tests

Run backend tests from `backend/` with `uv run pytest tests -q`. Run frontend tests from `frontend/` with `npm test`.
