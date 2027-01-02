# RCPL — Final Contract Alignment Report

**Date:** 2027-01-02  
**Project:** `C:\Users\pc\Documents\RCPL-ROOTS\Roots_Impregnation`

---

## 1. Exact Test Files Aligned (Zero Production Code Weakened)
1. **`backend/tests/test_camera_worker_runtime_e2e.py`** *(previously edited)*
   - `_FakeSession.latest_raw_frame()` advances `state["idx"]`, advances `sim_clock["t"]`, and calls `state["done"].set()` so `CameraWorker._run()` finishes all simulated frames and verifies `Z1 -> Z2`.
2. **`backend/tests/test_e2e_complete_workflow.py`**
   - Aligned both baskets to the real Method 2 default routes:
     - Slot 1 (`b1`): `Z1 -> Z3 -> Z4 -> Z5`
     - Slot 2 (`b2`): `Z1 -> Z2 -> Z4 -> Z5`
   - Removed duplicate `Z4` re-entry (`DUPLICATE_COMPLETED_ENTRY`) and unconfigured `Z6 -> Z7` (`UNEXPECTED_BASKET_IN_ZONE`).
   - Added explicit assertion `batch_row.status == "COMPLETED"`.
3. **`backend/tests/test_extended_api.py` (`test_reports_and_shift_mapping`)**
   - Verified the 10-column batch-grouped CSV contract (`BATCH-TEST-1`, `2026-10-05`, basket count `3`) instead of legacy individual `RCPL-TEST-i` rows.
4. **`backend/tests/test_extended_api.py` (`test_notifications_from_real_events_and_read_state`)**
   - Verified real `notify()` deduplication (`first` creates row, duplicate `dedupe_key` returns `None`, count == `1`).
   - Preserved existing `notifications.py` `ANOMALY` policy, RBAC visibility, and per-user read state.

---

## 2. Static Analysis vs. Actual Test Results
- **Confirmed PASS (prior user CMD runs):**
  - `tests/test_evidence_pipeline.py`: **7/7 PASS**
  - `tests/test_evidence_and_water.py`: **7/7 PASS**
  - `tests/test_global_live_runtime_pipeline.py::test_full_runtime_pipeline_worker_to_persistence`: **1/1 PASS**
  - `tests/test_method2_queue.py`, `tests/test_method2_coordinator_integration.py`, `tests/test_z1_reconciliation.py`: **28/28 PASS**
- **NOT EXECUTED in this environment (PowerShell blocked by Local Group Policy):**
  - Re-run of `test_camera_worker_runtime_e2e.py`, `test_e2e_complete_workflow.py`, `test_extended_api.py`, and full backend suite.

Run in Windows `cmd.exe`:
```cmd
cd /d C:\Users\pc\Documents\RCPL-ROOTS\Roots_Impregnation\backend
.venv\Scripts\python.exe -m py_compile tests\test_camera_worker_runtime_e2e.py tests\test_e2e_complete_workflow.py tests\test_extended_api.py
.venv\Scripts\python.exe -m pytest tests\test_camera_worker_runtime_e2e.py tests\test_e2e_complete_workflow.py tests\test_extended_api.py -v
.venv\Scripts\python.exe -m pytest tests\test_method2_queue.py tests\test_method2_coordinator_integration.py tests\test_z1_reconciliation.py tests\test_evidence_pipeline.py tests\test_evidence_and_water.py -v
```

---

## 3. Protection Confirmations
- Production DB (`RCPL_FULL.db`), YOLO `best.pt`, ByteTrack, Method 2 core, LIFO rules, `.env`, camera settings, Git state, and running Uvicorn/CCTV: **UNTOUCHED**.
- No `skip`, `xfail`, commit, or push performed.
