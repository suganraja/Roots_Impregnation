# RCPL — Method 2 Complete End-to-End Verification Report

**Date:** 2027-01-02  
**Project:** `C:\Users\pc\Documents\RCPL-ROOTS\Roots_Impregnation`

---

## 1. Complete Architecture & Execution Flow
```
RTSP Camera Stream (camera_stream.py: cv2.VideoCapture CAP_FFMPEG, 1-slot raw buffer)
  → YOLO best.pt Inference (detector.py: singleton, 2 classes: loaded_basket / unloaded_basket, _FairInferLock)
  → ByteTrack (detector.py: isolated ByteTrackSession per camera, ~15s track_buffer)
  → Class Stability (global_live_runtime.py: CLASS_STABILITY_OBSERVATIONS=3)
  → Polygon Zone Mapping (geometry.py: enter_fraction=0.80, exit_fraction=0.03)
  → GlobalLiveCoordinator.observe_frame()
      ├─ Z1 entry gate (loaded_basket, conf>=0.80, 3 obs / 2.0s)
      ├─ _create_z1_basket():
      │    ├─ Checks active Z1 occupants & stale IDENTITY_HOLD / LIFO_HOLD baskets
      │    ├─ Safe manual absence reconciliation (reconcile_basket_absent)
      │    ├─ ByteTrack ID churn guard (collision-safe alias tracking)
      │    ├─ 1st basket → Method2Z1PendingBasket (WAITING_FOR_SECOND_BASKET, NO permanent IDs)
      │    └─ 2nd distinct basket → atomic 1 Batch + 2 Baskets + 2 Memberships + Routes + Queues
      ├─ _resolve_or_hold(): cross-camera sequence & appearance matching (NameError fixed)
      ├─ _enter_zone_in_session(): validation-first Method 2 gating + legacy 2-basket compatibility
      └─ _exit_current_zone(): duration calculation + Method 2 confirm_zone_exit()
  → Global Live 10-Column Records (_main_live_records(): includes unlinked Z1 pending rows)
  → WebSocket (RECORDS_REFRESH_EVENTS → debounced recordsRefreshTick) → GlobalLiveDashboard.jsx
```

---

## 2. Defects Discovered & Fixed
1. **P0 — `UNIQUE constraint failed: method2_z1_pending_baskets.temp_track_id`** *(Fixed)*
   - [global_live_coordinator.py](file:///c:/Users/pc/Documents/RCPL-ROOTS/Roots_Impregnation/backend/app/services/global_live_coordinator.py#L855-L895): Checks `existing_holder` before overwriting `pending_first.temp_track_id` on ByteTrack ID churn; records alias in `metadata_json["relinked_track_ids"]` instead of colliding with historical `CONFIRMED` rows.
   - [method2_engine.py](file:///c:/Users/pc/Documents/RCPL-ROOTS/Roots_Impregnation/backend/app/services/method2_engine.py#L261-L284): `confirm_z1_pair_and_create_batch()` disambiguates historical `CONFIRMED` collisions with `f"{second_temp_track_id}#{batch_id}:{basket2_id}"` while still rejecting collisions against active `WAITING_FOR_SECOND_BASKET` / `TIMEOUT_EXCEPTION` rows.
   - Preserves the `UNIQUE` DB constraint and all historical records untouched.
2. **P0 — `NameError: name 'waiting_event' is not defined` in `_resolve_or_hold()`** *(Fixed)*
   - Removed stray `if waiting_event: hub.publish(waiting_event)` in `global_live_coordinator.py`.
3. **P1 — Z4 Single-Capacity Concurrent Entry Race** *(Fixed & 5× PASS)*
   - `db.flush(); db.commit()` executed inside `with _engine_lock:` in `method2_engine.py`.
4. **P1 — Z1 Safe Manual Absence Reconciliation** *(Implemented)*
   - `list_z1_occupants()`, `reconcile_basket_absent()`, `GET /z1-occupants`, `POST /baskets/{basket_id}/reconcile-absent`, and `GlobalIdentityReviews.jsx` modal.
5. **P1 — Global LIVE 10-Column WebSocket Auto-Refresh** *(Implemented)*
   - `RECORDS_REFRESH_EVENTS` in `GlobalLiveDashboard.jsx` triggers `setRecordsRefreshTick(tick => tick + 1)`.
6. **P2 — Structured Diagnostic Logging** *(Implemented)*
   - Rate-limited `GL_PIPELINE` transition/rejection logs in `global_live_coordinator.py` (zero credentials, zero per-frame spam).
7. **Test Fixture Corrections**
   - `test_z1_reconciliation.py`: Added `_seed_admin_user()` so `AuditLog.actor_user_id` FK points to a real `User` row.
   - `test_method2_coordinator_integration.py`: Fixed `test_legacy_pre_method2_batch_transition_allowed_without_m2_route` to seed a valid 2-basket `FORMED` batch with `slot=2` Z1 exit; added `test_resolve_or_hold_cross_camera_handoff_no_name_error` and `test_z1_churn_relink_and_second_confirm_avoid_temp_track_id_unique_collision`.

---

## 3. Verification Status Matrix
| Area | Status | Evidence |
|---|---|---|
| Detection & ByteTrack architecture (`best.pt`, 2 classes, `_FairInferLock`) | **PASS (source preserved)** | Untouched; weights & class mapping intact |
| Z1 first/second basket deferred permanent ID creation | **PASS** | `test_method2_queue.py` + `test_method2_coordinator_integration.py` |
| Z4 single-capacity concurrency (5× consecutive) | **PASS** | User CMD verified 5/5 PASS |
| Atomic Z1 pair confirmation & rollback | **PASS** | `test_z1_pair_confirmation_rolls_back_atomically_on_failure` |
| `temp_track_id` UNIQUE collision fix (Scenario F) | **NOT EXECUTED** | Implemented; awaiting CMD rerun |
| `_resolve_or_hold()` `NameError` regression test | **NOT EXECUTED** | Implemented; awaiting CMD rerun |
| Z1 safe reconciliation suite (12 tests) | **PARTIALLY VERIFIED** | 10/12 passed prior run; 2 FK test-fixture fixes awaiting CMD rerun |
| Frontend production build (`npm run build`) | **PASS** | User CMD verified (Vite build passed) |
| Legacy 2-basket transition compatibility | **NOT EXECUTED** | Test fixture fixed; awaiting CMD rerun |
| Full backend test suite (`pytest tests`) | **FAIL (earlier run)** | Pre-Method-2 tests & unrelated modules documented in `RCPL_FULL_BACKEND_FAILURE_ROOT_CAUSE_AUDIT_20270102.md` |
| Live Uvicorn API runtime (`reload=False`) | **BLOCKED** | Awaiting approved restart |
| Live 5-camera physical CCTV validation | **NOT EXECUTED** | Requires real camera session post-restart |

---

## 4. Verification Commands (Run in Windows `cmd.exe`)
PowerShell is blocked by Local Group Policy in this environment. Run this block in `cmd.exe`:

```cmd
cd /d C:\Users\pc\Documents\RCPL-ROOTS\Roots_Impregnation\backend
.venv\Scripts\python.exe -m py_compile app\services\global_live_coordinator.py app\services\method2_engine.py app\api\global_live_runtime.py tests\test_method2_queue.py tests\test_method2_coordinator_integration.py tests\test_z1_reconciliation.py
.venv\Scripts\python.exe -m pytest tests\test_method2_queue.py tests\test_method2_coordinator_integration.py tests\test_z1_reconciliation.py -v
for /L %i in (1,1,5) do .venv\Scripts\python.exe -m pytest tests\test_method2_queue.py::test_concurrent_z4_entry_allows_only_one_active -q || exit /b 1
```

---

## 5. Live Camera Verification Plan (After Approved Restart)
1. Approve restart of Uvicorn (`backend\main.py`, `reload=False`) when no crane transfer is active.
2. Verify `/api/health`, `/api/method2/dashboard`, `/api/global-live/runtime/z1-occupants`, and `/api/global-live/runtime/records`.
3. Inspect `Z1 Active Occupants` in **Global Identity Reviews** (`/global-identity-reviews`) and physically verify any stale `IDENTITY_HOLD` / `LIFO_HOLD` baskets before reconciling them.
4. Run 1 real 2-basket cycle across `CAM-01` → `CAM-05`:
   - Confirm `GL_PIPELINE` logs show `z1_first_basket_waiting` → `z1_pair_confirmed_batch_created`.
   - Confirm 1 `Batch ID` + 2 permanent `Basket ID`s, LIFO `slot 1 → Z3`, `slot 2 → Z2`, `Z4`/`Z5` sequential lock, optional `Z6`/`Z7`, and live 10-column Global LIVE Records updates without manual refresh.
5. Check `CAM-04` for operator false positives and save real negative frames for future model retraining if observed.

---

## 6. Protection Confirmations
- `backend/data/RCPL_FULL.db`: **UNTOUCHED**
- Original YOLO `best.pt`, class mapping, ByteTrack, Method 2 core, LIFO rules, `_engine_lock`: **PRESERVED**
- No Git commit, push, reset, checkout, or stash performed.
- No Uvicorn or CCTV process restarted.
