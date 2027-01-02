# RCPL Method 2 — Critical Defect Fix Plan (02 January 2027)

> **Mode:** Planning only. Zero source files, database records, Git state, or services were modified. **Awaiting approval before implementing.**

---

## Plan 1 — Defect 1 (HIGH): Atomic Z1 Pair Creation

- **Target:** `backend/app/services/global_live_coordinator.py` → `_create_z1_basket()`
- **Callers:** `GlobalLiveCoordinator._apply_confirmed_observation()` (called by `observe_frame()` inside `self._lock`).
- **Transaction Boundary:** Single `with self._lock, session_scope() as db:` block. `session_scope()` automatically commits on normal exit and executes `s.rollback()` on any raised exception (`backend/app/database/session.py:150-161`).
- **Root Cause:** `confirm_z1_pair_and_create_batch(...)` is currently wrapped in `try ... except Exception: logger.exception(...)`. Swallowing the error lets `session_scope()` commit `GlobalLiveBatch` + 2 `GlobalBasket` rows + memberships + links **without** `Method2ExpectedRoute` or `Method2ZoneQueueItem` rows.
- **Proposed Change:**
  1. Remove the swallowing `try/except` around `confirm_z1_pair_and_create_batch(...)` (log via `logger.exception(...)` then `raise`).
  2. Emit `hub.publish(...)` events **only after** `session_scope()` exits cleanly so subscribers never see uncommitted batches.
  3. On rollback, verify `Method2Z1PendingBasket` slot 1 remains in `WAITING_FOR_SECOND_BASKET` with `linked_batch_id=None`, `linked_basket_id=None`.
- **Locks & Concurrency:** `self._lock` (RLock) → `method2_engine._engine_lock` (RLock) — consistent lock order, zero deadlock risk.
- **Backward Compatibility Risk:** Low. Legacy `FORMING` fallback remains unchanged.
- **Test Cases:**
  1. Simulate exception inside `confirm_z1_pair_and_create_batch()` (monkeypatch) → assert `GlobalLiveBatch`, `GlobalBasket`, `GlobalLiveBatchMembership`, `Method2ExpectedRoute`, `Method2ZoneQueueItem` counts are all `0`, and slot-1 pending row remains `WAITING_FOR_SECOND_BASKET`.
  2. Normal pair confirmation → assert 1 batch, 2 baskets, 2 memberships, 8 route rows (`Z1, Z3/Z2, Z4, Z5`), and queue rows all committed together.
- **Rollback Strategy:** Revert the single `try/except` block in `_create_z1_basket()`.

---

## Plan 2 — Defect 2 (HIGH): Validation-First Entry Gating in `_enter_zone_in_session()`

- **Target:** `backend/app/services/global_live_coordinator.py` → `_enter_zone_in_session()`
- **Callers:** `_enter_zone()` (via `_apply_confirmed_observation()` inside `observe_frame()`).
- **Transaction Boundary:** `with session_scope() as db:` inside `_enter_zone()`.
- **Root Cause:** Currently `validate_and_activate_zone_entry()` runs *after* `basket.current_zone` is updated and `ZONE_ENTER` is inserted, and its return dict (`accepted`) is ignored.
- **Proposed Change:**
  1. For `zone_id != "Z1"` when the basket has a Method 2 queue row (skip gating for legacy pre-Method-2 batches with zero `Method2ExpectedRoute` rows):
     - Call `m2_res = validate_and_activate_zone_entry(...)` **before** closing the previous visit or mutating `basket.current_zone`.
     - If `not m2_res["accepted"]`:
       - Do **not** update `basket.current_zone`, `visited_zones`, `route`, or insert `ZONE_ENTER`.
       - Record `HOLD` / `EXCEPTION` / `WAITING` state cleanly via `_reject_transition(...)` (reusing existing event key conventions) and return the rejection event.
     - Only when `m2_res["accepted"] is True`: proceed with `_close_current_visit()`, `_insert_visit()`, `basket.current_zone = zone_id`, and `ZONE_ENTER`.
- **Backward Compatibility Risk:** Medium. Legacy batches created before Method 2 have no `Method2ExpectedRoute` rows — guarding on `has_method2_route` prevents blocking legacy active baskets.
- **Test Cases:**
  1. Wrong basket (`BASKET-001` slot 1 entering `Z2`) → `GlobalBasket.current_zone` unchanged, `UNEXPECTED_BASKET_IN_ZONE` exception created.
  2. Occupied single-capacity tank (`Z4`) → second basket rejected with `status="WAITING"`, `GlobalBasket.current_zone` unchanged.
  3. Legacy batch without Method 2 routes → still transitions normally without blocking.
  4. Valid expected basket → both `GlobalBasket.current_zone` and `Method2ZoneQueueItem.queue_state="PROCESSING"` update together.
- **Rollback Strategy:** Move the Method 2 call back to post-update advisory mode.

---

## Plan 3 — Medium: Z1 ByteTrack ID Churn Guard

- **Target:** `backend/app/services/global_live_coordinator.py` (`_create_z1_basket`) and `method2_engine.py` (`register_z1_first_basket`).
- **Root Cause:** Checking only `pending_first.temp_track_id != track_ref` cannot distinguish a ByteTrack ID reset on the *same* physical basket from a distinct second basket.
- **Proposed Change:**
  1. Store `bbox` and optional `_identity_signature` inside `Method2Z1PendingBasket.metadata_json` on slot 1 (via `register_z1_first_basket`).
  2. Before confirming slot 2, require **either**:
     - `pending_first.temp_track_id in visible_track_refs` (both physical baskets simultaneously visible in Z1!), **OR**
     - `iou(pending_first_bbox, detection["bbox"]) < SAME_SPOT_IOU` **and** appearance is not clearly identical.
  3. If the old track disappeared and the new track occupies the same spot → re-link `pending_first.temp_track_id = track_ref` instead of minting a premature 2-basket batch!
- **Test Cases:**
  1. Track 1 enters Z1, disappears, track 2 appears at same bbox → updates pending record, zero batch created.
  2. Track 1 and Track 2 simultaneously visible at distinct bboxes → confirms 1 batch + 2 baskets.

---

## Plan 4 — Medium: Full `observe_frame()` Coordinator Integration Tests

- **Target:** New tests in `backend/tests/test_method2_coordinator_integration.py` (using isolated in-memory SQLite DB, zero impact on `RCPL_FULL.db`).
- **Test Scenarios:**
  1. First Z1 track observed for 3 frames / ≥2s / conf≥0.80 → 0 rows in `global_live_batches` & `global_baskets`, 1 row in `method2_z1_pending_baskets`.
  2. Second distinct Z1 track observed → 1 `GlobalLiveBatch`, 2 `GlobalBasket` rows, 2 `GlobalLiveBatchMembership` rows, LIFO routes (`B1→Z3`, `B2→Z2`).
  3. Camera loss (`mark_camera_lost()`) → open visits preserved, zero false exits.
  4. Full `Z3`/`Z2` → `Z4` → `Z5` → confirmed exits → batch `COMPLETED`.
  5. Simulated `confirm_z1_pair_and_create_batch()` failure → full rollback (0 partial rows).

---

## Recommended Implementation Order (After Approval)
1. **Plan 1** (Defect 1: Z1 atomic rollback)
2. **Plan 2** (Defect 2: validation-first gating with legacy guard)
3. **Plan 3** (Z1 ByteTrack ID churn guard)
4. **Plan 4** (`observe_frame()` coordinator integration tests)
5. User executes `py_compile`, `pytest`, and `npm run build` in `cmd.exe`.
