# RCPL Z1 Safe Reconciliation — Implementation Report

**Date:** 2027-01-02  
**Project:** `C:\Users\pc\Documents\RCPL-ROOTS\Roots_Impregnation`  
**Design Reference:** `docs/RCPL_Z1_SAFE_RECONCILIATION_DESIGN_20270102.md`

---

## 1. Exact Modified & Added Files
1. `backend/app/services/global_live_coordinator.py`
   - Added `list_z1_occupants()` (read-only list of `ACTIVE` baskets in `Z1` with age & linked pending review IDs).
   - Added `reconcile_basket_absent()` (atomic, fail-closed manual reconciliation setting `status="RECONCILED_ABSENT"`, `current_zone=None`, `tracking_status="RECONCILED_ABSENT"`).
2. `backend/app/api/global_live_runtime.py`
   - Added `ReconcileAbsentPayload` Pydantic schema.
   - Added `GET /api/global-live/runtime/z1-occupants` (authenticated read-only).
   - Added `POST /api/global-live/runtime/baskets/{basket_id}/reconcile-absent` (`ADMIN` / `SUPER_ADMIN` only).
3. `frontend/src/pages/GlobalIdentityReviews.jsx`
   - Added **Z1 Active Occupants** section displaying Basket ID, Batch ID, Tracking Status, Last Seen, Time in Z1, Pending Review IDs, and **Reconcile Absent** button (admin only).
   - Added **Reconcile Absent** modal enforcing both required checkboxes (`physical_verification`, `"This action does not create a physical exit or complete the batch."`) and operator reason (`>= 15` chars).
4. `backend/tests/test_z1_reconciliation.py` *(new isolated temp SQLite test suite — 12 tests)*

---

## 2. Database Schema Changes
**None (zero migration).** Uses existing `GlobalBasket.status` (`String(24)`), `GlobalBasket.tracking_status` (`String(24)`), `GlobalBasket.process_state` (JSON), `GlobalBasketEvent`, `GlobalIdentityReview`, and `AuditLog` tables.

---

## 3. New API Routes & Payloads
- `GET /api/global-live/runtime/z1-occupants`
  - Returns `{ "items": [ { basket_id, batch_id, zone_id, camera_id, status, tracking_status, review_required, review_reason, first_seen_at, entered_z1_at, last_seen_at, time_in_z1_s, pending_review_ids } ] }`.
- `POST /api/global-live/runtime/baskets/{basket_id}/reconcile-absent` (`ADMIN` / `SUPER_ADMIN` only)
  - Body: `{ "basket_id": "...", "zone_id": "Z1", "physical_verification": true, "acknowledge_no_auto_exit": true, "reason": ">= 15 chars" }`
  - Returns `200` on commit; `403` for non-admin; `404` if missing; `422` if unverified / short reason / mismatched ID; `409` if not `ACTIVE` in `Z1` or recently seen live on camera (`<= STILL_IN_TANK_SECONDS`).

---

## 4. `RECONCILED_ABSENT` Safety Audit & Transaction Guarantees
- **Not counted as `COMPLETED`:** `_report_status()`, `process_status()`, `_evaluate_basket_completion()`, and `_evaluate_batch_completion()` all strictly check `status == "COMPLETED"`.
- **No false `ZONE_EXIT`:** Appends `MANUAL_RECONCILED_ABSENT` only; `GlobalZoneVisit.exit_at` remains untouched (`None`).
- **Cannot re-enter tracking or be confirmed via review:** `_create_z1_basket()`, `_resolve_or_hold()`, `_enter_zone_in_session()`, `_heartbeat()`, and `resolve_review()` all require `status == "ACTIVE"`.
- **LIFO protected:** Preserves `process_state["z1_lifo_violation"]` verbatim; never completes basket or batch.
- **Atomic transaction & concurrency:** Entire update (`GlobalBasket` + `GlobalBasketEvent` + sole-candidate `GlobalIdentityReview` + `AuditLog`) runs inside `with self._lock, session_scope() as db:`. Any failure rolls back all writes together.
- **WebSocket strictly post-commit:** `hub.publish({ "event": "basket_reconciled_absent", ... })` executes only after `session_scope()` exits cleanly.
- **Production DB untouched:** Zero reads/writes/migrations executed against `backend/data/RCPL_FULL.db`.
- **YOLO, ByteTrack, Method 2 core & `_engine_lock`:** Preserved untouched.

---

## 5. Validation Status

### First CMD Verification Run (User-Reported)
- Python syntax (`py_compile`): **PASS**
- Frontend production build (`npm run build`): **PASS**
- Method 2 queue tests: **PASS**
- Coordinator integration tests: **PASS**
- Focused tests total: **25 PASSED, 2 FAILED**
  - Failed: `test_lifo_hold_cannot_be_confirmed_or_forged_as_exit` and `test_verified_manual_reconciliation_releases_z1_and_preserves_history`
  - **Root cause (test-only fixture defect):** Both tests passed hardcoded `admin_id=1` into `reconcile_basket_absent()` without seeding a `User` row in the empty isolated temp SQLite database. Real SQLite foreign-key enforcement (`AuditLog.actor_user_id -> users.id`) properly rejected the invalid `actor_user_id=1`.
  - **Fix applied:** Added `_seed_admin_user()` in `backend/tests/test_z1_reconciliation.py` to insert a real `ADMIN` / `SUPER_ADMIN` `User` row and pass its DB-generated `id`. Production code, FK enforcement, and `AuditLog` integrity remain **unchanged**.

### Re-Verification Commands (Run in Windows `cmd.exe` — **NOT EXECUTED** in this environment due to PowerShell Group Policy block)
```cmd
cd /d C:\Users\pc\Documents\RCPL-ROOTS\Roots_Impregnation\backend
.venv\Scripts\python.exe -m py_compile app\services\global_live_coordinator.py app\api\global_live_runtime.py tests\test_z1_reconciliation.py
.venv\Scripts\python.exe -m pytest tests\test_z1_reconciliation.py tests\test_method2_queue.py tests\test_method2_coordinator_integration.py -v
.venv\Scripts\python.exe -m pytest tests -v

cd /d C:\Users\pc\Documents\RCPL-ROOTS\Roots_Impregnation\frontend
npm run build
```

---

## 6. Remaining Risks & Approvals Needed
1. Execute the CMD verification block above and inspect actual pytest/build output.
2. Live Uvicorn (`reload=False`) must be restarted (with explicit approval) to load the new reconciliation endpoints, `_resolve_or_hold()` fix, and `GL_PIPELINE` logs.
3. Physical plant verification is required before reconciling any real stale basket in `Z1`.
4. No Git commit, push, or runtime restart was performed.
