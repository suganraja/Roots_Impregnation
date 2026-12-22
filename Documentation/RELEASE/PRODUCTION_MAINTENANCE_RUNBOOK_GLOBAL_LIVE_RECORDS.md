# RCPL — Authorized-Operations Handoff: Global LIVE Records 404 Resolution

**Project:** `C:\Users\pc\Documents\ROOTS\Roots_Impregnation`
**Current Backend Entry Point (Source):** `app.main:app` (`FastAPI(..., version="1.1.0")` in `backend/app/main.py`, referenced by `backend/main.py`)
**Target Route Requiring Verification:** `GET /api/global-live/runtime/records` (defined in `backend/app/api/global_live_runtime.py`)
**Production Verification Status:** **NOT VERIFIED** *(awaiting authorized administrator review and post-maintenance evidence)*

---

## 1. Handoff Summary & Suspected Cause

- **Observed Symptom:** The Global LIVE Records section displays `"Global LIVE Records unavailable — backend API route may be unavailable."` (previously surfaced as bare `"Not found"` before the frontend error-scoping fix), while `Operational summary` continues to load.
- **Confirmed Source & Isolated Status:**
  - `GET /api/global-live/runtime/records` is registered in `backend/app/api/global_live_runtime.py` and included in `backend/app/main.py` before the SPA catch-all route.
  - Isolated API regression tests (`test_global_live_records_route.py`, `test_final_acceptance.py`: **6 passed**) and isolated browser E2E (`127.0.0.1:8001` / `127.0.0.1:5174`) confirm that the current codebase serves `GET /api/global-live/runtime/records` with HTTP `200 OK` and the 10-column schema.
- **Authorized Administrator Review Required:**
  - The 404 symptom is consistent with a suspected stale running backend process that has not yet loaded the updated `app.api.global_live_runtime` router.
  - Any review, restart, or deployment of the production runtime must be performed **independently by the authorized production administrator** under the organization's approved maintenance and change-control process.
  - This document intentionally provides **no** executable commands to inspect, stop, start, copy, or modify production services, `backend/data/RCPL_FULL.db` (or WAL/SHM), port `8000`, `frontend/dist`, or camera/PLC configurations.

---

## 2. Verification Scope Distinction

| Verification Layer | Status | Evidence Basis |
|---|---|---|
| **Source-Level Inspection** | **VERIFIED** | `GET /api/global-live/runtime/records` registered in `global_live_runtime.py` and included before SPA catch-all in `main.py`; query params & JSON contract match `GlobalLiveDashboard.jsx`. |
| **Isolated Synthetic & Browser E2E** | **PASS (Isolated)** | `test_global_live_records_route.py` + `test_final_acceptance.py` (**6 passed**); isolated `127.0.0.1:8001` / `5174` E2E verified 404 error scoping, retry recovery, and `200 OK` records rendering. |
| **Production Runtime Verification** | **NOT VERIFIED** | Production environment was not accessed or modified; status remains `NOT VERIFIED` until an authorized operator supplies post-maintenance evidence. |

---

## 3. Post-Maintenance Acceptance Criteria (For Authorized Operator Sign-Off)

After the authorized production administrator completes change-control maintenance and confirms the running service reflects the current `app.main:app` source and updated frontend assets:

1. **Authenticated API Check:**
   - Authenticated `GET /api/global-live/runtime/records` returns **HTTP 200** (not 404).
   - Empty datasets return HTTP 200 with `items: []`, `filtered_count: 0`, and `total: 0`.
2. **Schema Verification:**
   - Response includes all **10 exact columns**:
     `Batch ID`, `Basket ID`, `Camera`, `Current Zone`, `Entry Time`, `Exit Time`, `Actual Time / Duration`, `Duration Limit`, `Process Status`, `Tracking Status`.
3. **Global LIVE UI (`/live`) Verification:**
   - Global LIVE Records table displays persisted records (or `"No Global LIVE records."` when empty).
   - No `"Global LIVE Records unavailable — backend API route may be unavailable."` banner is shown.
   - `Operational summary` KPI cards remain functional and accurate.
4. **Evidence Recording:**
   - Record operator name, date/time (IST), and observed HTTP `200` / UI evidence before changing production status from `NOT VERIFIED`.
