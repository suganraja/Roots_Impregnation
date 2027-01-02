# RCPL Method 2 — Second-Pass Technical Review (02 January 2027)

> **Audit Mode:** Strictly read-only. Zero source files, database records, Git state, services, or camera configurations were modified.

---

## 1. Verification of First-Pass Report Against Actual Source

| Area | First-Pass Claim | Second-Pass Verdict | Evidence |
|---|---|---|---|
| YOLO 2-class enforcement | `loaded_basket` / `unloaded_basket`, rejects `crane_hook` | **VERIFIED** | `backend/app/detection/detector.py:14-60` |
| Actual `best.pt` weights metadata | Model matches expected classes | **NOT VERIFIED** | Cannot execute Python against `best.pt` (PowerShell blocked; no `cmd.exe`) |
| Fair inference locking | FIFO `_FairInferLock` across 5 cameras | **VERIFIED** | `backend/app/detection/detector.py:85-106` |
| ByteTrack cross-camera isolation | One `ByteTrackSession` per camera worker | **VERIFIED** | `backend/app/detection/detector.py:187-215`, `global_live_runtime.py:73` |
| Strict Z1 deferred permanent IDs | Zero permanent IDs on slot 1 | **VERIFIED (Static)** | `backend/app/services/global_live_coordinator.py` (`_create_z1_basket`) |
| Camera loss cannot close visits | `mark_camera_lost()` never calls `confirm_zone_exit()` | **VERIFIED** | `backend/app/services/global_live_coordinator.py:456-499` |
| All 5 Mermaid diagrams match code | Accurate representation of inspected modules | **VERIFIED** | Minor nuance: diagram E implies `validate_and_activate_zone_entry()` gates entry, whereas currently it runs *after* `GlobalBasket.current_zone` update |

---

## 2. Genuine Defects & Safeguard Gaps Identified

### Defect 1 — **HIGH**: Swallowed Exception Breaks Z1 Pair Atomicity
- **File:** `backend/app/services/global_live_coordinator.py` (`_create_z1_basket`)
- **Finding:** `confirm_z1_pair_and_create_batch()` is wrapped in `try ... except Exception: logger.exception(...)`. If it fails after `create_batch()` and `create_coordinated_basket()` have already flushed, the transaction still commits — leaving 1 `GlobalLiveBatch` and 2 `GlobalBasket` rows with **missing** `Method2ExpectedRoute` and `Method2ZoneQueueItem` rows.
- **Status:** `VERIFIED`
- **Recommended Fix:** Remove the swallowing `try/except` on `confirm_z1_pair_and_create_batch()` so `session_scope()` rolls back all tables atomically on failure.

### Defect 2 — **HIGH**: `_enter_zone_in_session()` Ignores `validate_and_activate_zone_entry()` Result
- **File:** `backend/app/services/global_live_coordinator.py` (`_enter_zone_in_session`)
- **Finding:** Method 2 validation runs *after* `GlobalBasket.current_zone` is updated and `ZONE_ENTER` is recorded, and its return dict (`{"accepted": False, "status": "EXCEPTION" | "HOLD" | "WAITING"}`) is discarded. Thus a rejected Method 2 entry still transitions `GlobalBasket.current_zone`.
- **Status:** `VERIFIED`
- **Recommended Fix:** Either gate `_enter_zone_in_session()` on `accepted == True` (before mutating `GlobalBasket`) or explicitly document Method 2 as advisory-only during shadow validation.

### Defect 3 — **MEDIUM**: ByteTrack ID Churn on Slot 1 Could Trigger Premature Pair Confirmation
- **File:** `backend/app/services/global_live_coordinator.py` (`_create_z1_basket`)
- **Finding:** While `pending_first.temp_track_id != track_ref` prevents a track from confirming itself, if ByteTrack loses and re-assigns a **new** `track_id` to the *same* physical basket inside Z1, it passes the string inequality check.
- **Status:** `INFERRED`
- **Recommended Fix:** Compare bbox/appearance against `pending_first.metadata_json` (or require 2 simultaneous visible tracks inside Z1) before treating a new `temp_track_id` as a distinct second basket.

### Defect 4 — **MEDIUM**: `test_method2_queue.py` Does Not Cover Full `GlobalLiveCoordinator.observe_frame()` Path
- **File:** `backend/tests/test_method2_queue.py`
- **Finding:** Tests exercise `method2_engine` functions directly, not the end-to-end `observe_frame() → _create_z1_basket() → _enter_zone_in_session() → _exit_current_zone()` integration.
- **Status:** `VERIFIED`
- **Recommended Fix:** Add a coordinator-level integration test with synthetic detections and an isolated in-memory SQLite DB.

### Defect 5 — **LOW**: `best.pt` Weights Metadata & All Runtime Checks Unexecuted
- **Status:** `NOT VERIFIED` (PowerShell blocked; no `cmd.exe` or live CCTV access).

---

## 3. Prioritized Correction List
1. **P1 (Defect 1):** Stop swallowing errors from `confirm_z1_pair_and_create_batch()` so Z1 pair creation is truly atomic across both `global_*` and `method2_*` tables.
2. **P1 (Defect 2):** Decide shadow-mode vs strict-gating for `validate_and_activate_zone_entry()` inside `_enter_zone_in_session()`.
3. **P2 (Defect 3):** Guard Z1 slot-2 confirmation against same-basket ByteTrack ID churn (require distinct bbox/simultaneous visibility).
4. **P2 (Defect 4):** Add coordinator-level integration test through `observe_frame()`.
5. **P3 (Defect 5):** Run `py_compile`, `pytest`, `npm run build`, and live 5-camera validation in `cmd.exe`.
