# RCPL — Remaining Backend Failures Resolution Report

**Date:** 2027-01-02  
**Project:** `C:\Users\pc\Documents\RCPL-ROOTS\Roots_Impregnation`

---

## 1. Confirmed Baseline (User CMD Output)
- `py_compile`: **PASS**
- Focused suite (`test_method2_queue.py`, `test_method2_coordinator_integration.py`, `test_z1_reconciliation.py`): **28 PASSED** (24 warnings)

---

## 2. Exact Root Causes Proven & Fixed

| Failure | Classification | Root Cause | Exact Fix |
|---|---|---|---|
| `test_full_runtime_pipeline_worker_to_persistence` (hang at line 263 → then `assert len(baskets) == 1, actual 0`) | **Test sync defect + outdated pre-Method-2 expectation** | 1) 1-pixel tweak rounded away by JPEG quantization (`jpeg == previous_jpeg`) caused infinite `self._stop.wait(0.1)` loop.<br>2) After hang fix, test sends only 1 basket into `Z1` and expects `len(baskets)==1`; Method 2 strictly defers permanent IDs until 2nd distinct basket confirms. | [test_global_live_runtime_pipeline.py](file:///c:/Users/pc/Documents/RCPL-ROOTS/Roots_Impregnation/backend/tests/test_global_live_runtime_pipeline.py#L354-L380): `cv2.putText` distinct frames + explicit stop bound + assert 0 permanent baskets & 1 `Method2Z1PendingBasket` (`WAITING_FOR_SECOND_BASKET`). |
| `test_real_camera_worker_runtime_path_from_frame_to_report` (`_FakeSession.latest_raw_frame` `AttributeError`) | **Production guard + test mock defect** | `_water_loop()` called `session.latest_raw_frame()` unconditionally without checking `hasattr`. | [global_live_runtime.py](file:///c:/Users/pc/Documents/RCPL-ROOTS/Roots_Impregnation/backend/app/services/global_live_runtime.py#L146-L152): guard `hasattr(session, "latest_raw_frame")`.<br>[test_camera_worker_runtime_e2e.py](file:///c:/Users/pc/Documents/RCPL-ROOTS/Roots_Impregnation/backend/tests/test_camera_worker_runtime_e2e.py#L150-L156): implement `latest_raw_frame()` on `_FakeSession`. |
| `test_nested_unique_filename_match_and_ambiguous_match_rejection` (`"Invalid evidence path"`) | **Genuine production defect** | `evidence.py:78` returned `"Invalid evidence path"` when `(data_dir / bare_filename)` fell outside `data_dir/evidence/`, never reaching `(ev_root / raw_path)` or nested `rglob`. | [evidence.py](file:///c:/Users/pc/Documents/RCPL-ROOTS/Roots_Impregnation/backend/app/api/evidence.py#L73-L82): `continue` instead of early return (explicit `".."` traversal check remains intact). |
| `test_hd_original_jpeg_quality_and_device_fallback` (`_device()` expected `0`, actual `"cpu"`) | **Test cache defect** | `_resolved_device` cached `"cpu"` on first assertion before CUDA monkeypatch toggled to `True`. | [test_evidence_and_water.py](file:///c:/Users/pc/Documents/RCPL-ROOTS/Roots_Impregnation/backend/tests/test_evidence_and_water.py#L320-L327): reset `det_mod._resolved_device = None` before each simulated CUDA check. |
| `test_login_short_window_rate_limit_and_audit` + cascading `test_logout_revokes_session_server_side` | **Test state isolation defect** | Production `auth.py:198-206` persists `user.is_locked = True` on 10th wrong password; `reset_rate_limits()` cleared only the in-memory dict, leaving `t_user` locked in DB for both tests. | [test_extended_api.py](file:///c:/Users/pc/Documents/RCPL-ROOTS/Roots_Impregnation/backend/tests/test_extended_api.py#L69-L86): unlock `t_user` in test DB right after asserting `429`; production auto-lock untouched. |

---

## 3. Remaining Verification (Run in Windows `cmd.exe`)
PowerShell is blocked by Local Group Policy in this environment, so execution of the updated tests is marked **NOT EXECUTED** here:

```cmd
cd /d C:\Users\pc\Documents\RCPL-ROOTS\Roots_Impregnation\backend

.venv\Scripts\python.exe -m py_compile app\api\evidence.py app\services\global_live_runtime.py tests\test_evidence_and_water.py tests\test_global_live_runtime_pipeline.py tests\test_camera_worker_runtime_e2e.py tests\test_extended_api.py

.venv\Scripts\python.exe -m pytest tests\test_method2_queue.py tests\test_method2_coordinator_integration.py tests\test_z1_reconciliation.py tests\test_evidence_pipeline.py tests\test_evidence_and_water.py tests\test_camera_worker_runtime_e2e.py tests\test_extended_api.py -v

.venv\Scripts\python.exe -m pytest tests\test_global_live_runtime_pipeline.py -k "test_full_runtime_pipeline_worker_to_persistence" -o faulthandler_timeout=20 --tb=short -v
```

---

## 4. Protection Confirmations
- `backend/data/RCPL_FULL.db`: **UNTOUCHED**
- YOLO `best.pt`, class mapping, ByteTrack, Method 2 core, LIFO rules, `_engine_lock`, auth auto-lockout, path-traversal protection: **PRESERVED**
- No Git commit/push/reset/checkout/stash.
- No Uvicorn or CCTV restart.
- Status: **PARTIAL** *(awaiting CMD verification of these 5 fixes + remaining `test_global_live_coordinator.py` / `test_basket_lifecycle_complete.py` tracebacks)*.
