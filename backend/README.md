# Backend

FastAPI service, AI detection pipeline, database layer, and WebSocket API.

## Requirements

- Python 3.12
- [uv](https://docs.astral.sh/uv/)
- The CPU PyTorch index is configured in `pyproject.toml`.

## Setup

`uv sync` creates and installs the backend virtual environment. The secret setup creates `backend/.env` from `.env.example` and generates local keys while preserving valid existing keys. Keep `.env` private.

### Linux

```bash
cd backend
uv sync
source .venv/bin/activate
uv run scripts/ensure_env_secrets.py
```

### Windows (PowerShell)

```powershell
Set-Location backend
uv sync
.venv\Scripts\Activate.ps1
uv run scripts/ensure_env_secrets.py
```

For Windows Command Prompt, activate with `.venv\Scripts\activate.bat` instead. Activation is optional when using `uv run`.

Create the first Super Admin only once, from `backend/`:

```sh
uv run scripts/create_super_admin.py
```

## Run

Start the backend from `backend/`. These commands work in Linux and Windows PowerShell:

```sh
uv run main.py
```

The API is available at http://127.0.0.1:8000. Keep this terminal running. The frontend dev server runs separately from `frontend/`.

## Tests

Run backend tests from `backend/`:

```bash
uv run pytest tests -q
```

The model/video tests require `models/best.pt`; sample-video checks are skipped when the sample video is absent.

## Key paths

- Application code: `app/`
- Tests: `tests/`
- Setup and admin scripts: `scripts/`
- Environment template: `.env.example`
- Database and application data: `data/`