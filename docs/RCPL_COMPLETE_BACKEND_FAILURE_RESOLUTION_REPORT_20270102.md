# RCPL — Complete Backend Test Failure Resolution Report

**Date:** 2027-01-02  
**Project:** `C:\Users\pc\Documents\RCPL-ROOTS\Roots_Impregnation`

---

## 1. Environment & Protection Status
- **PowerShell 5.1:** Blocked by Local Group Policy in this agent environment; no `cmd.exe` tool is available.
- **Zero unexecuted checks claimed as PASS:** Every test not executed inside this environment is marked **NOT EXECUTED** or **PARTIALLY VERIFIED**.
- **Protected untouched:** `backend/data/RCPL_FULL.db`, original `best.pt`, class mapping, ByteTrack, Method 2 core, LIFO rules, `_engine_lock`, Git state, running Uvicorn/CCTV.

---

## 2. Proven Production Defects Fixed
1. **P0 — `UNIQUE constraint failed: method2_z1_pending_baskets.temp_track_id`** *(Fixed + alias resolution hardened)*
   - `backend/app/services/global_live_coordinator.py` (`_create_z1_basket`):
     - Checks `existing_holder` before overwriting `pending_first.temp_track_id`.
     - If already held by a historical `CONFIRMED` row, keeps `pending_first.temp_track_id` unchanged and records the alias in `metadata_json["relinked_track_ids"]`.
     - **Alias resolution hardened:** Subsequent observations & `both_visible` checks now match both `pending_first.temp_track_id` and every alias in `metadata_json["relinked_track_ids"]`, preventing duplicate alias ownership or false slot-2 confirmation.
   - `backend/app/services/method2_engine.py` (`confirm_z1_pair_and_create_batch`):
     - Disambiguates historical `CONFIRMED` collisions with `f"{second_temp_track_id}#{batch_id}:{basket2_id}"` while rejecting collisions against active waiting/timeout rows.
2. **P0 — `NameError: name 'waiting_event' is not defined` in `_resolve_or_hold()`** *(Fixed)*
   - Removed stray `if waiting_event: hub.publish(waiting_event)` in `global_live_coordinator.py`.
   - Regression test added: `test_resolve_or_hold_cross_camera_handoff_no_name_error`.
3. **P1 — Z4 Single-Capacity Concurrent Entry Race** *(Fixed & 5× PASS)*
   - `db.flush(); db.commit()` executed inside `with _engine_lock:` in `method2_engine.py`.
4. **P1 — Z1 Safe Manual Absence Reconciliation** *(Implemented)*
   - `list_z1_occupants()`, `reconcile_basket_absent()`, `GET /z1-occupants`, `POST /baskets/{basket_id}/reconcile-absent`, `GlobalIdentityReviews.jsx` modal, and `test_z1_reconciliation.py` (with real `_seed_admin_user()` FK fixture).

---

## 3. Outdated Pre-Method-2 Tests & Pending Traceback Groups
| Group | Status | Exact Reason / Next Step |
|---|---|---|
| **Method 2 Queue & Coordinator Integration + Z1 Reconciliation** | **NOT EXECUTED** *(after latest alias/UNIQUE/FK edits)* | Run focused CMD block below first. |
| **Basket Lifecycle (`test_scenario_a` .. `j`, `test_coordinator_events_...`)** | **PARTIALLY VERIFIED** | Pre-Method-2 tests expecting immediate permanent Basket IDs on 1st Z1 basket contradict approved Method 2 deferred ID creation; exact tracebacks needed before updating individual tests. |
| **Global Live Coordinator (`test_z1_allocates_two_baskets_and_rejects_third`, etc.)** | **PARTIALLY VERIFIED** | `test_z1_allocates_two_baskets_and_rejects_third` explicitly asserts `first is not None` on 1st Z1 call (`test_global_live_coordinator.py:140-178`). |
| **Camera Worker (`test_real_camera_worker_runtime_path_from_frame_to_report`)** | **NOT EXECUTED** | `FakeSession.latest_raw_frame` mock gap; needs traceback for `Z1` vs `Z2`. |
| **Runtime Hang (`test_full_runtime_pipeline_worker_to_persistence`)** | **NOT EXECUTED** | Earlier suite halted at ~298s; run with `-s -o faulthandler_timeout=20` to dump the exact blocking thread stack. |
| **Auth / Shifts / Reports / Notifications / Support / Evidence / GPU** | **NOT EXECUTED** | Predates Z1 reconciliation; run with `--tb=short -q` to capture exact assertion diffs before modifying any code. |
| **Frontend production build (`npm run build`)** | **PASS** *(earlier user CMD run)* | Rebuild if further frontend changes occur. |
| **Live CCTV / Uvicorn (`reload=False`)** | **BLOCKED** | Awaiting approved restart after focused tests pass. |

---

## 4. Exact CMD Verification Block (Run in Windows `cmd.exe`)
Run this in order — first verify all Method 2 + Z1 reconciliation tests, then capture compact tracebacks for the remaining groups + any hang stack:

```cmd
cd /d C:\Users\pc\Documents\RCPL-ROOTS\Roots_Impregnation\backend

.venv\Scripts\python.exe -m py_compile app\services\global_live_coordinator.py app\services\method2_engine.py app\api\global_live_runtime.py tests\test_method2_queue.py tests\test_method2_coordinator_integration.py tests\test_z1_reconciliation.py

.venv\Scripts\python.exe -m pytest tests\test_method2_queue.py tests\test_method2_coordinator_integration.py tests\test_z1_reconciliation.py -v

.venv\Scripts\python.exe -m pytest tests\test_global_live_coordinator.py -k "z1_allocates or new_z1_batch or observe_frame_exit or camera_loss or end_to_end_two_basket" --tb=short -q

.venv\Scripts\python.exe -m pytest tests -k "test_full_runtime_pipeline_worker_to_persistence" -o faulthandler_timeout=20 --tb=short -s

.venv\Scripts\python.exe -m pytest tests -k "login_short_window or logout_revokes or shift_crud or reports_and_shift or notifications_from_real or support_ticket or hd_original_jpeg or nested_unique_filename or real_camera_worker" --tb=short -q
```

Paste the CMD output back here so every remaining failure can be fixed strictly from real traceback evidence (zero guessing, zero weakening of Method 2 / LIFO / security rules).
