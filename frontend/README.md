# Frontend

React application built with Vite. In development, Vite proxies `/api` and `/ws` to the backend at `127.0.0.1:8000`.

## Requirements

- Node.js 18+
- npm

## Install

Run from `frontend/` on Linux:

```bash
cd frontend
npm ci
```

On Windows PowerShell:

```powershell
Set-Location frontend
npm ci
```

`npm ci` installs the locked Node dependencies. The frontend does not need its own `.env` file for local development; Vite proxies API and WebSocket requests to the backend.

## Development

Start the backend in another terminal first. From `frontend/`, run the same command on Linux or Windows:

```bash
npm run dev
```

Open http://localhost:5173.

## Tests and build

```bash
npm test
npm run build
```

Tests live in `tests/`; production assets are generated in `dist/`.
