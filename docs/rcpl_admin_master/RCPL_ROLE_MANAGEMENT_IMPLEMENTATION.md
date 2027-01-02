# RCPL Role Management Implementation

## Overview `Not found` Root Cause
- `backend/main.py` runs Uvicorn with **`reload=False`**.
- The new router `backend/app/api/super_admins.py` (`/api/super-admins/overview`) was registered in `backend/app/main.py`, but the running Uvicorn process had not been restarted yet.
- FastAPI's SPA catch-all returned `HTTP 404: {"detail": "Not found"}` for `/api/super-admins/overview`.
- `AdministrationSecurity.jsx` now displays a clear actionable message on `404` telling the operator to restart Uvicorn when ready — never fake zeros.

## Common Table Structure (USER, ADMIN, SUPER_ADMIN)
Identical columns across all three role tabs:
`ID`, `Full Name`, `Username`, `Employee ID`, `Email`, `Department`, `Designation`, `Status` (`ACTIVE` / `DEACTIVATED` / `LOCKED` / `EXPIRED`), `Last Login`, `Created Date`, `Actions`.

Includes search, status filter, pagination, detail drawer, create/edit modals, reset password, unlock, activate/deactivate, and multi-device force logout.

## RBAC & Last-Active Protection
- `USER`: No access to `/administration` or admin APIs.
- `ADMIN`: Scoped strictly to owned `USER` accounts and `USER` reports.
- `SUPER_ADMIN`: Full access across `USER`, `ADMIN`, and `SUPER_ADMIN`. Last active `SUPER_ADMIN` cannot be deactivated (`HTTP 409` + `Protected` badge).
