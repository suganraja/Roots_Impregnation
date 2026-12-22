# RCPL Roots_Impregnation — Final Production Readiness & Requirements Audit

**Date:** 2026-12-22
**Project:** `C:\Users\pc\Documents\ROOTS\Roots_Impregnation`
**Audit Scope:** Complete software, API, UI, industrial logic, report, security, reliability, and hardware-readiness audit.
**Safety Compliance:** Zero access or modification to `backend/data/RCPL_FULL.db` (or `-wal`/`-shm`), production port `8000`, frontend port `5173`, `frontend/dist`, or physical camera/PLC settings.

---

## 1. Executive Summary & Overall Software Readiness

- **Software & Isolated Integration Readiness:** **PASS (Software & Isolated 5-Camera E2E)**
  - Backend automated suite: **148 passed, 2 skipped, 0 failed, 0 errors** (`pytest -q --tb=short`, `task-666`).
  - Frontend automated suite: **3 test files passed, 20 passed, 0 failed** (`vitest run`).
  - Synthetic AI detection & tracking E2E: **3 passed** (`tests/test_ai_detection_and_tracking_e2e.py`).
  - Coordinator / zone / ID / ownership / persistence suites: **30 passed**.
  - Isolated 5-camera application integration E2E (`127.0.0.1:8001` / `5174`): **PASS** (`CAM-01`..`CAM-05` `ONLINE`, `2560x1440` capture / `640x360` preview, live `StreamImg` refresh on `/live`).
- **Overall Plant / Production Readiness:** **NOT READY FOR FULL PRODUCTION SIGN-OFF (PARTIAL ACCEPTANCE)**
  - Software implementation and isolated synthetic/camera-preview verification are complete, **but** live factory AI accuracy, physical zone polygon triggers, physical basket handoff, physical LIFO/capacity/overdue runs, PLC I/O (`FAT-14`–`FAT-16`), and camera disconnect/reconnect (`FAT-17`) remain **NOT TESTED** on the plant floor.

---

## 2. Requirements Audit Matrix

### 2.1 Global LIVE Requirements

| Requirement | Status | Source References | Evidence |
|---|---|---|---|
| Exact 10-column main table (`Batch ID`, `Basket ID`, `Camera`, `Current Zone`, `Entry Time`, `Exit Time`, `Actual Time / Duration`, `Duration Limit`, `Process Status`, `Tracking Status`) | **PASS** | `frontend/src/components/GlobalLiveDashboard.jsx:616-643`, `backend/app/api/global_live_runtime.py` (`/records`) | `GlobalLiveDashboard.test.jsx` (11 tests) & `test_final_acceptance.py` (`len(payload["columns"]) == 10`) |
| One row per Batch–Basket relationship; all historical & current records; no hidden date cutoff | **PASS** | `backend/app/api/global_live_runtime.py` (`/records`), `frontend/src/components/GlobalLiveDashboard.jsx` | Verified in `test_final_acceptance.py` & `test_ai_detection_and_tracking_e2e.py` |
| No hardcoded KPI values (7 operational KPI cards sourced from backend) | **PASS** | `frontend/src/components/GlobalLiveDashboard.jsx:445-456`, `backend/app/api/global_live_runtime.py:811` (`process_status`) | Cards bind to `process?.active_batches_count`, `active_baskets_count`, `in_progress_visits_count`, `completed_baskets_count`, `identity_hold_count`, `overdue_visits_count`, and live `cameras` array |
| Backend pagination, filtering, search, and sorting (with `422` on invalid `sort_by`) | **PASS** | `backend/app/api/global_live_runtime.py` (`/records`), `frontend/src/components/GlobalLiveDashboard.jsx:526-593` | Verified in `test_final_acceptance.py` (`search_batch`, `search_basket`, `sort_by=invalid_field -> 422`) |
| Batch & Basket IDs open details; full chronological movement & re-entry history (`1st Entry`, `2nd Entry`, ...) | **PASS** | `frontend/src/components/GlobalLiveDashboard.jsx:626-633`, `backend/app/api/global_live_runtime.py` (`/batches/{id}/details`, `/baskets/{id}/movement-history`) | Verified in `test_final_acceptance.py` (`[visit["visit_no"] ... ] == [1, 2]`) |
| Active duration & 10-minute overdue calculation | **PASS** | `backend/app/api/global_live_runtime.py:811`, `frontend/src/components/GlobalLiveDashboard.jsx:452,640` | Verified in `test_final_acceptance.py` & `GlobalLiveDashboard.test.jsx` |

### 2.2 Camera and AI Requirements

| Requirement | Status | Source References | Evidence |
|---|---|---|---|
| All 5 camera configurations (`CAM-01`..`CAM-05`) & secret-safe storage | **PASS** | `backend/app/api/cameras.py:27-138`, `backend/app/services/camera_stream.py` | Isolated 5-camera E2E (`connection_configured=true`, `ONLINE` in `/camera`) |
| Correct camera-to-zone mapping (`CAM-01`: Z1/Z2, `CAM-02`: Z3, `CAM-03`: Z4, `CAM-04`: Z5, `CAM-05`: Z6/Z7) | **PASS** (Config) / **NOT TESTED** (Physical) | `backend/app/zones/store.py` (`CAMERA_ZONE_MAP`, `ZONE_DEFINITIONS`) | Verified in `test_ai_detection_and_tracking_e2e.py`; physical plant mapping `FAT-03` is `Not Tested` |
| Live frame refresh (`2560x1440` capture, `640x360` preview, advancing `Last frame` timestamps) | **PASS (Isolated)** | `backend/app/services/camera_stream.py`, `frontend/src/components/StreamImg.jsx` | Verified on `http://127.0.0.1:5174/live` via Chrome CDP (`FACTORY_CAMERA_APPLICATION_INTEGRATION_E2E.md`) |
| YOLO model initialization & semantic classes (`loaded_basket`, `empty_basket` → `unloaded_basket`; `crane_hook` rejected) | **PASS (Synthetic)** | `backend/app/detection/detector.py` (`_SEMANTIC_CLASSES`, `get_model`, `valid_bbox`) | Verified in `test_ai_detection_and_tracking_e2e.py::test_detection_classes_and_crane_hook_exclusion` |
| Global Basket ID distinct from tracker ID; cross-camera identity review on ambiguity; no silent auto-merge | **PASS (Synthetic)** | `backend/app/services/global_live_coordinator.py` (`_resolve_or_hold`, `AMBIGUOUS_IDENTITY`, `GlobalIdentityReview`) | Verified in `test_global_live_coordinator.py` & `test_global_live_ids.py` |
| Real factory AI detection accuracy on live plant baskets/hooks | **NOT TESTED** | `Documentation/QA/PHYSICAL_FACTORY_ACCEPTANCE_CHECKLIST.md` (`FAT-05`) | Requires physical baskets/crane hooks on plant floor |

### 2.3 Industrial Logic

| Requirement | Status | Source References | Evidence |
|---|---|---|---|
| Z1 capacity = 2; Z2–Z7 capacity = 1 | **PASS (Synthetic)** | `backend/app/services/global_live_coordinator.py`, `test_global_live_coordinator.py` | Verified in `test_z1_allocates_two_baskets_and_rejects_third` & `test_ai_detection_and_tracking_e2e.py` |
| Z1 strict LIFO & LIFO violation hold | **PASS (Synthetic)** | `backend/app/services/global_live_coordinator.py:1014-1031` (`Z1_LIFO_VIOLATION`, `LIFO_HOLD`), `backend/app/events/engine.py` | Verified in `test_ai_detection_and_tracking_e2e.py` & `test_global_live_coordinator.py` |
| `VIP_LIFO_ORDER_NOT_SATISFIED` & `TARGET_ZONE_FULL` naming note | **PARTIAL** | `backend/app/services/global_live_coordinator.py:374,1031,1257` vs `backend/app/events/engine.py` | `GlobalLiveCoordinator` persists `Z1_LIFO_VIOLATION` / `LIFO_HOLD` and `CAPACITY_REJECTED` / `TRANSITION_REJECTED`, whereas `VIP_LIFO_ORDER_NOT_SATISFIED` / `TARGET_ZONE_FULL` belong to the legacy event engine |
| Z6/Z7 alternative routing & Z2/Z3 independent routing | **PASS (Synthetic)** | `backend/app/services/global_live_coordinator.py`, `test_global_live_coordinator.py:252-253` | Verified in coordinator suite (`30 passed`) |
| Confirmed zone entry/exit debounce; camera switch alone creates no movement; `In Progress` / `Not Entered` states | **PASS (Synthetic)** | `backend/app/services/global_live_coordinator.py` (`CONFIRM_SECONDS=2.0`, `MIN_OBSERVATIONS=3`, `MAX_OBSERVATION_GAP=1.25`), `backend/app/api/global_live_runtime.py:184-204,293` | Verified in `test_ai_detection_and_tracking_e2e.py` & `test_final_acceptance.py` |

### 2.4 Reports & Letterhead

| Requirement | Status | Source References | Evidence |
|---|---|---|---|
| Separate Batch & Basket Production Reports with exact headings (`PRODUCTION QUALITY & PROCESS RECORD`, `BATCH PRODUCTION REPORT`, `BASKET PRODUCTION REPORT`, `REPORT INFORMATION`) | **PASS** | `backend/app/api/global_live_runtime.py:1128,1431,1595,1910` | Verified in `test_final_acceptance.py::test_acceptance_batch_and_basket_reports_pdf_headings_and_ids` |
| Report IDs (`RPT BT-YYYYMMDD-UNIT`, `RPT BS-YYYYMMDD-UNIT`) & `Asia/Kolkata` timestamps | **PASS** | `backend/app/api/global_live_runtime.py:42`, `test_final_acceptance.py:194-220` | Verified idempotency + `new_report=true` generation in `test_final_acceptance.py` |
| PDF, Excel (`.xlsx`), and CSV exports (`scope=all` & `scope=page`) | **PASS** | `backend/app/api/global_live_runtime.py`, `test_final_acceptance.py:148-184` | Generated `global_live.csv`, `global_live.xlsx`, `global_live.pdf` verified |
| Official RCPL Letter Pad reused without fabrication | **PASS** | `backend/app/reports/letterhead.py:1-80` (`ROOTS CAST PRIVATE LIMITED`, `roots-company-logo-removebg-preview.png`) | Shared across Batch Management (`batches.py`) and Global LIVE (`global_live_runtime.py`) |

### 2.5 Security & Reliability

| Requirement | Status | Source References | Evidence |
|---|---|---|---|
| Authentication & role permissions (`get_current_user`, `require_roles("ADMIN", "SUPER_ADMIN")`) | **PASS** | `backend/app/api/global_live_runtime.py:38,710-777,941-958`, `backend/app/api/cameras.py:27` | Read endpoints require authenticated user; mutating/admin endpoints require `ADMIN` or `SUPER_ADMIN` |
| API error handling & input validation | **PASS** | `backend/app/api/global_live_runtime.py`, `backend/app/api/cameras.py:131` | Invalid `sort_by` returns `422`; invalid config returns `400` |
| WebSocket reconnection & timer/AbortController cleanup | **PASS** | `frontend/src/components/GlobalLiveDashboard.jsx:291-349` | `clearTimeout(timer)`, `refreshController.current?.abort()`, `unsubscribe()` on unmount |
| Camera timeout, stale-frame detection & resource release | **PASS** | `backend/app/services/camera_stream.py:137-222,285,374,406-407` | Open/read timeouts (`CAP_PROP_OPEN_TIMEOUT_MSEC`, `CAP_PROP_READ_TIMEOUT_MSEC`), `stale_after`, `capture.release()` |
| Secret masking (encrypted passwords, no plaintext secrets in API/logs) | **PASS** | `backend/app/api/cameras.py:17,57,126`, `FACTORY_CAMERA_APPLICATION_INTEGRATION_E2E.md` | Passwords stored encrypted (`password_encrypted`), omitted from `GET /api/cameras` |
| Transaction safety, concurrent camera locking & duplicate event prevention | **PASS** | `backend/app/services/global_live_coordinator.py:56,71,268,469,779,1255,1557` | `threading.RLock()` + `session_scope()` + unique `event_key` in `_insert_event()` |
| Camera disconnect/reconnect resilience under live stream drop | **NOT TESTED** | `Documentation/QA/PHYSICAL_FACTORY_ACCEPTANCE_CHECKLIST.md` (`FAT-17`) | Requires authorized physical stream disconnect/reconnect test |

---

## 3. Incomplete Requirements, Risks & Blockers

1. **Completed Requirements:**
   - Global LIVE 10-column single-table UI, KPI wiring, search/filter/sort/pagination, Batch/Basket details, movement & re-entry history, PDF/XLSX/CSV reports with shared RCPL Letter Pad, isolated 5-camera configuration & `/live` preview, and isolated synthetic AI/coordinator E2E.
2. **Incomplete / Unverified Requirements:**
   - **Physical Camera & Zone FAT (`FAT-03`–`FAT-13`):** Camera-to-zone physical mapping, live YOLO accuracy on real baskets/crane hooks, physical cross-camera handoff, physical LIFO/capacity/10-min overdue behavior.
   - **PLC Integration (`FAT-14`–`FAT-16`):** PLC credentials/access not available; connectivity, I/O signals, and recovery untested.
   - **Camera Disconnect/Reconnect (`FAT-17`) & Physical Run Audit/Report Sign-Off (`FAT-18`–`FAT-20`):** Not yet executed on plant floor.
3. **Bugs & Technical Risks:**
   - **Event-Code Naming Alignment (`PARTIAL`):** `GlobalLiveCoordinator` emits `Z1_LIFO_VIOLATION` / `CAPACITY_REJECTED`, whereas legacy requirements/tests also reference `VIP_LIFO_ORDER_NOT_SATISFIED` / `TARGET_ZONE_FULL`. Operators/consumers should treat `Z1_LIFO_VIOLATION` (`LIFO_HOLD`) and `CAPACITY_REJECTED` as the canonical Global LIVE event names.
   - **Test-Fixture Coupling:** `test_final_acceptance.py` hardcodes `BATCH-20261222-001` in the session-scoped temp DB; any future test inserting `2026-12-22` seq `1` must clean up after itself (as `test_ai_detection_and_tracking_e2e.py` now does).
   - **Camera Verification Latency:** Earlier isolated ONVIF/RTSP probe latency measured `2.3–3.2 s` (`ACTUAL_FACTORY_CAMERA_VERIFICATION_REPORT.md`), whereas cached stream snapshot acquisition measured `3.7–6.8 ms`.
4. **Production Integration & Physical FAT Blockers:**
   - PLC credentials/access unavailable (`FAT-14`–`FAT-16`).
   - Physical plant floor access required for `FAT-03`–`FAT-13` and `FAT-17`–`FAT-20`.
   - Production `RCPL_FULL.db`, port `8000`, and `frontend/dist` intentionally untouched until authorized cutover.

---

## 4. Exact Next Actions & Final Acceptance Recommendation

1. **Execute Physical Camera & Zone FAT (`FAT-03`–`FAT-13`, `FAT-17`)** on the plant floor using live baskets and crane hooks, following `Documentation/QA/PHYSICAL_FACTORY_ACCEPTANCE_EXECUTION_GUIDE.md` (Templates A–G, I–J) and recording evidence in `Documentation/QA/PHYSICAL_FACTORY_ACCEPTANCE_CHECKLIST.md`.
2. **Execute PLC FAT (`FAT-14`–`FAT-16`)** once PLC credentials/hardware access are provided (Template H).
3. **Complete Audit & Report Physical Run (`FAT-18`–`FAT-20`)** and obtain authorized plant engineer sign-off.
4. **Event Contract Alignment:** See `Documentation/QA/PHYSICAL_FACTORY_ACCEPTANCE_EXECUTION_GUIDE.md` Section 1 for the reconciled canonical event contract (`Z1_LIFO_VIOLATION` / `LIFO_HOLD`, `CAPACITY_REJECTED`, `TRANSITION_REJECTED`, `ZONE_ENTER`, `ZONE_EXIT`) and optional backward-compatible alias mapping (`VIP_LIFO_ORDER_NOT_SATISFIED`, `TARGET_ZONE_FULL`).
5. **Final Acceptance Recommendation:** **CONDITIONAL / PARTIAL ACCEPTANCE** — Software, UI consolidation, reports, and isolated 5-camera preview are verified and ready for **supervised physical Factory Acceptance Testing (FAT)**, **not** unattended production cutover until `FAT-03`–`FAT-20` pass.
