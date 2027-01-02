# RCPL Method 2 — Critical Defect Implementation Report (02 January 2027)

> **Environment Constraint:** Windows PowerShell 5.1 is blocked by Local Group Policy on this host, and no `cmd.exe` tool is exposed in this agent environment. **Zero runtime tests, frontend builds, Git commands, or Uvicorn restarts were executed.**

---

## 1. Exact Files Modified / Created
- **Modified:** `backend/app/services/global_live_coordinator.py`
  - **Defect 1 (HIGH) — Atomic Z1 Pair Creation (`_create_z1_basket`):** Removed the swallowing `try/except` around `confirm_z1_pair_and_create_batch(...)` and re-raised after `logger.exception(...)` so `session_scope()` atomically commits or rolls back **1 `GlobalLiveBatch` + 2 `GlobalBasket` rows + 2 `GlobalLiveBatchMembership` rows + `Method2ExpectedRoute` + `Method2ZoneQueueItem`**. Moved `waiting_event` WebSocket publish strictly *outside* `session_scope()` so subscribers never see uncommitted events.
  - **Defect 2 (HIGH) — Validation-First Zone Entry Gating (`_enter_zone_in_session`):** Checks `has_m2_route` (preserving legacy pre-Method-2 active batches without routes). When a Method 2 route exists for `(batch_id, basket_id)`, `validate_and_activate_zone_entry()` runs **before** closing the prior visit, updating `GlobalBasket.current_zone`, or inserting `ZONE_ENTER`. If `not m2_res.get("accepted")`, returns `_reject_transition(...)` without mutating `GlobalBasket`.
  - **Defect 3 (MEDIUM) — ByteTrack ID Churn Guard (`_create_z1_basket`):** Stores `bbox` and optional `_identity_signature` inside `Method2Z1PendingBasket.metadata_json` on slot 1. Before confirming slot 2, checks:
    - `both_visible`: `pending_first.temp_track_id in visible_track_refs`
    - `same_spot`: `iou(first_bbox, curr_bbox) >= SAME_SPOT_IOU` (`0.60`)
    - `sig_sim`: `signature_similarity(...) >= IDENTITY_MATCH_THRESHOLD` (`0.94`)
    - If `not both_visible and (same_spot or sig_sim >= 0.94)` → treats as ByteTrack ID churn on the same physical basket and relinks `pending_first.temp_track_id` (preserves original Z1 entry timestamp; zero batch created).
    - If `not both_visible and not first_bbox` → emits `z1_second_basket_hold` and refuses to force pair creation.
- **Created:** `backend/tests/test_method2_coordinator_integration.py`
  - **Defect 4 (MEDIUM) — Coordinator-Level `observe_frame()` Integration Tests** (isolated in-memory SQLite DB):
    1. `test_observe_frame_deferred_id_and_id_churn_guard`
    2. `test_z1_pair_confirmation_rolls_back_atomically_on_failure`
    3. `test_camera_loss_preserves_open_visits`

---

## 2. Tests & Build Status (All NOT EXECUTED Here)

| Check | Status | Reason |
|---|---|---|
| `py_compile` on `global_live_coordinator.py` | **NOT EXECUTED** | PowerShell blocked; no `cmd.exe` tool |
| `pytest tests/test_method2_queue.py -v` | **NOT EXECUTED** | PowerShell blocked; no `cmd.exe` tool |
| `pytest tests/test_method2_coordinator_integration.py -v` | **NOT EXECUTED** | PowerShell blocked; no `cmd.exe` tool |
| Full backend test suite | **NOT EXECUTED** | PowerShell blocked; no `cmd.exe` tool |
| Frontend tests & `npm run build` | **NOT EXECUTED** | PowerShell blocked; no `cmd.exe` tool |
| Git diff summary | **NOT EXECUTED** | PowerShell blocked; no `cmd.exe` tool |

### Exact CMD Verification Commands
```cmd
cd /d C:\Users\pc\Documents\RCPL-ROOTS\Roots_Impregnation\backend
.venv\Scripts\python.exe -m py_compile app\services\global_live_coordinator.py app\services\method2_engine.py
.venv\Scripts\python.exe -m pytest tests\test_method2_queue.py tests\test_method2_coordinator_integration.py -v

cd /d C:\Users\pc\Documents\RCPL-ROOTS\Roots_Impregnation\frontend
npm run build
```

---

## 3. Safety Confirmation
- `backend/data/RCPL_FULL.db` was **NOT** modified, reset, or deleted.
- `_engine_lock`, YOLO (`detector.py`), ByteTrack, camera credentials/IPs, and Water Management were **NOT** modified.
- Uvicorn and active CCTV services were **NOT** restarted.
- Git state was **NOT** altered.

## 4. Remaining Risks
- Automated tests, `npm run build`, approved Uvicorn restart (`reload=False`), and physical 5-camera CCTV validation remain pending execution in `cmd.exe`.
- In-process `_engine_lock` covers single-worker Uvicorn; multi-worker deployment would require DB-level row locks.
