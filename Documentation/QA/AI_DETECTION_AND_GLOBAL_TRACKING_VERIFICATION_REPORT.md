# RCPL — AI Detection & Global Basket Tracking Verification Report

**Date:** 2026-12-22
**Project:** `C:\Users\pc\Documents\ROOTS\Roots_Impregnation`
**Scope:** Isolated synthetic verification of YOLO detection classes, 7-zone polygon scaling, entry/exit debounce, Global Basket ID continuity, industrial tank rules, and Global LIVE REST/WebSocket integration.
**Safety:** Executed strictly against isolated synthetic test databases (`tests/conftest.py` temp DB). Zero access to `backend/data/RCPL_FULL.db` (or WAL/SHM), production port `8000`, `frontend/dist`, or physical camera/PLC hardware.

---

## 1. Implementation Audit Summary

| Layer | Source File | Audited Symbols / Rules | Status |
|---|---|---|---|
| Detection & Classes | `backend/app/detection/detector.py` | `_SEMANTIC_CLASSES` maps `"loaded basket" -> "loaded_basket"`, `"unloaded basket" -> "unloaded_basket"`, `"empty basket" -> "unloaded_basket"`; any other class (including `crane_hook`) raises `RuntimeError`. `valid_bbox()` rejects NaN, inverted, and zero-area bounding boxes. | Audited |
| Zone Geometry | `backend/app/zones/geometry.py` | `Zone.poly_for(width, height)` scales original-pixel polygons via `sx = width / self.frame_width`, `sy = height / self.frame_height`. `ZoneSet.best_zone()` returns the zone with maximum overlap. | Audited |
| Camera-to-Zone Ownership | `backend/app/zones/store.py` | `CAMERA_ZONE_MAP` & `ZONE_DEFINITIONS`: `CAM-01` (`Z1`, `Z2`), `CAM-02` (`Z3`), `CAM-03` (`Z4`), `CAM-04` (`Z5`), `CAM-05` (`Z6`, `Z7`). | Audited |
| Debounce & Class Stability | `backend/app/services/global_live_runtime.py`, `backend/app/services/global_live_coordinator.py` | `CLASS_STABILITY_OBSERVATIONS = 3`, `CONFIRM_SECONDS = 2.0`, `MIN_OBSERVATIONS = 3`, `MAX_OBSERVATION_GAP = 1.25`. | Audited |
| Coordinator & Industrial Rules | `backend/app/services/global_live_coordinator.py` | `GlobalLiveCoordinator.observe_frame()`, `_apply_confirmed_observation()`, `_create_z1_basket()`, `_resolve_or_hold()`. Enforces Z1 capacity = 2, Z2–Z7 capacity = 1, Z1 LIFO exit (`Z1_LIFO_VIOLATION` / `LIFO_HOLD`), `CAPACITY_REJECTED`, `AMBIGUOUS_IDENTITY` (`GlobalIdentityReview`), and `hub.publish` notifications. | Audited |
| Global LIVE REST & Export | `backend/app/api/global_live_runtime.py` | `/api/global-live/runtime/records` (10-column table), `/process/status`, `/batches/{id}/details`, `/baskets/{id}/movement-history`, `/reports/export.*`. | Audited |

---

## 2. Verification Results (Evidence-Based Classification)

| Area | Verification Method | Evidence | Classification |
|---|---|---|---|
| Detection classes (`loaded_basket`, `empty_basket` → `unloaded_basket`, `crane_hook` rejected, `valid_bbox`) | `tests/test_ai_detection_and_tracking_e2e.py::test_detection_classes_and_crane_hook_exclusion` | `_SEMANTIC_CLASSES` & `valid_bbox` assertions | **PASS (Synthetic)** |
| 7-zone polygon scaling & camera ownership (`CAM-01`..`CAM-05` → `Z1`..`Z7`) | `tests/test_ai_detection_and_tracking_e2e.py::test_seven_zone_polygon_scaling_and_ownership` | Scaled polygon coordinates & `CAMERA_ZONE_MAP` checks | **PASS (Synthetic)** |
| Debounce (`CONFIRM_SECONDS=2.0`, `MIN_OBSERVATIONS=3`, `MAX_OBSERVATION_GAP=1.25`) | `tests/test_ai_detection_and_tracking_e2e.py::test_synthetic_end_to_end_pipeline_debounce_continuity_lifo_and_rest_api` | Single frame does not create `GlobalBasket`; 4 frames at `0.8s` intervals confirm `Z1` entry | **PASS (Synthetic)** |
| Z1 capacity (2), LIFO violation (`Z1_LIFO_VIOLATION`), valid LIFO exit (`ZONE_EXIT`) | `tests/test_ai_detection_and_tracking_e2e.py` & `tests/test_global_live_coordinator.py` | Basket A & B in `Z1`; Basket A exit triggers `Z1_LIFO_VIOLATION`; Basket B exits cleanly | **PASS (Synthetic)** |
| Cross-camera Global Basket ID continuity, `GlobalIdentityReview` (no silent auto-merge), `CAPACITY_REJECTED`, Z2/Z3 & Z6/Z7 routing | `tests/test_global_live_coordinator.py`, `test_global_live_ids.py`, `test_global_live_ownership.py`, `test_global_live_zone_detector.py`, `test_global_live_persistence_contract.py` | 30 passed in coordinator/ID/ownership/zone/persistence suites | **PASS (Synthetic)** |
| Global LIVE REST API (`/records` 10 columns, `/process/status`) & `hub.publish` | `tests/test_ai_detection_and_tracking_e2e.py` & `tests/test_final_acceptance.py` | `len(rec["columns"]) == 10`, `rec["total"] >= 2`, `active_batches_count >= 1`, `active_baskets_count >= 2` | **PASS (Synthetic)** |
| Five-camera isolated connectivity, ONVIF/RTSP, `2560x1440` frames & `/live` browser preview | Isolated E2E (`127.0.0.1:8001` / `5174`) | `FACTORY_CAMERA_APPLICATION_INTEGRATION_E2E.md` & `ACTUAL_FACTORY_CAMERA_VERIFICATION_REPORT.md` | **PASS (Isolated)** |
| Real factory AI detection accuracy on live baskets/hooks | Physical plant test (`FAT-05`) | Not yet executed on physical floor | **NOT TESTED** |
| Physical zone polygon triggers, handoff, LIFO, capacity & 10-min overdue (`FAT-03`..`FAT-13`) | Physical plant test | Not yet executed on physical floor | **NOT TESTED** |
| PLC connectivity, I/O & recovery (`FAT-14`..`FAT-16`) | Physical plant test | PLC credentials/access not available | **NOT TESTED** |
| Camera disconnect/reconnect (`FAT-17`), audit/report physical run (`FAT-18`..`FAT-20`) | Physical plant test | Pending authorized plant run | **NOT TESTED** |

---

## 3. Full Test Suite Execution Summary

- **Backend (`backend/.venv/Scripts/python.exe -m pytest -q --tb=short`):**
  - **148 passed, 2 skipped, 0 failed, 0 errors** in `19.14s`
  - Includes `tests/test_ai_detection_and_tracking_e2e.py` (`3 passed`) and `tests/test_final_acceptance.py`.
- **Frontend (`frontend`: `npm test` / `vitest run`):**
  - **Test Files: 3 passed (3), Tests: 20 passed (20)** in `312ms`
  - `src/components/globalLiveReport.test.js` (2 tests)
  - `tests/api.test.jsx` (7 tests)
  - `src/components/GlobalLiveDashboard.test.jsx` (11 tests)

---

## 4. Files Changed in This Phase

- `backend/tests/test_ai_detection_and_tracking_e2e.py` — Added/updated isolated synthetic E2E test covering detection classes, `crane_hook` rejection, 7-zone polygon scaling, debounce, Z1 capacity=2, `Z1_LIFO_VIOLATION`, valid LIFO exit, `hub.publish`, `/records` 10-column REST API, `/process/status`, and shared-session DB cleanup.
- `Documentation/QA/AI_DETECTION_AND_GLOBAL_TRACKING_VERIFICATION_REPORT.md` — Created this verification report.
