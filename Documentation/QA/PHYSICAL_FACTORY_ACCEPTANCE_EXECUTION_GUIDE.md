# RCPL — Physical Factory Acceptance Test (FAT) Execution Guide & Event Contract Reconciliation

**Date:** 2026-12-22
**Project:** `C:\Users\pc\Documents\ROOTS\Roots_Impregnation`
**Status:** **PREPARED FOR AUTHORIZED PLANT EXECUTION (`FAT-03`–`FAT-20` NOT TESTED)**

---

## 1. Industrial Event Contract Reconciliation

### 1.1 Source Audit: `GlobalLiveCoordinator` vs Legacy Event Engine

| Event / Code | Source Location | Implemented? | Actual Behavior | WebSocket Event | UI / Report Surface |
|---|---|---|---|---|---|
| `Z1_LIFO_VIOLATION` | `backend/app/services/global_live_coordinator.py:1010-1046` | **YES** | Persisted in `GlobalBasketEvent.event_type` when Slot 1 attempts to exit Z1 before Slot 2's persisted Z1 exit. Latches `tracking_status = "LIFO_HOLD"` and `process_state["z1_lifo_violation"]`. | `"event": "lifo_violation"` (`tracking_status: "LIFO_HOLD"`) | UI (`GlobalLiveDashboard.jsx:750-754`): `Z1 LIFO hold latched at ...`, `Tracking Status = LIFO_HOLD`; Report: `Z1_LIFO_VIOLATION` in event timeline & `LIFO_HOLD` in tracking status. |
| `VIP_LIFO_ORDER_NOT_SATISFIED` | Spec / FAT-12 terminology | **NO** (Not in `engine.py` or `global_live_coordinator.py`) | Conceptual/spec name for the exact same business condition as `Z1_LIFO_VIOLATION`. | N/A | N/A |
| `CAPACITY_REJECTED` | `backend/app/services/global_live_coordinator.py:374` | **YES** | Persisted when a *new* Z1 basket sighting is rejected because Z1 already holds 2 active baskets (Z1 capacity = 2). | `"event": "capacity_rejected"` | Persisted in `GlobalBasketEvent` / timeline. |
| `TRANSITION_REJECTED` | `backend/app/services/global_live_coordinator.py:1255-1269` | **YES** | Persisted by `_reject_transition()` when an *existing* basket's transition to a target zone fails route, LIFO order, or target-zone capacity (e.g., Z2–Z7 capacity = 1). | `"event": "transition_rejected"` | Persisted in `GlobalBasketEvent` with `{"reason": "Factory route, LIFO order, or capacity validation failed", ...}`. |
| `TARGET_ZONE_FULL` | Spec / FAT-11 terminology | **NO** (Not in `engine.py` or `global_live_coordinator.py`) | Conceptual/spec name for the target-zone capacity-full case handled by `TRANSITION_REJECTED` (Z2–Z7) and `CAPACITY_REJECTED` (Z1). | N/A | N/A |
| `ZONE_ENTER` / `ZONE_EXIT` | `global_live_coordinator.py` vs `events/engine.py:474,488` | **YES** (Both) | `GlobalLiveCoordinator` emits `ZONE_ENTER` and `ZONE_EXIT`; legacy `events/engine.py` emits `ZONE_ENTRY` and `ZONE_EXIT`. | `"event": "zone_transition"` | Global LIVE tables, details, and PDF/XLSX/CSV reports use `GlobalLiveCoordinator` (`ZONE_ENTER`, `ZONE_EXIT`). |

### 1.2 Relationship & Compatibility Implications
- **Identical Business Conditions:**
  - `Z1_LIFO_VIOLATION` (implemented) ≡ `VIP_LIFO_ORDER_NOT_SATISFIED` (spec).
- **Overlapping / Granular Conditions:**
  - `CAPACITY_REJECTED` (new Z1 basket beyond capacity 2) and `TRANSITION_REJECTED` (existing basket blocked from entering occupied Z2–Z7 or invalid route) together cover `TARGET_ZONE_FULL` (spec).
- **Compatibility Implication:**
  - Existing backend tests (`test_global_live_coordinator.py`, `test_ai_detection_and_tracking_e2e.py`) and UI (`GlobalLiveDashboard.jsx`) already bind to `Z1_LIFO_VIOLATION`, `LIFO_HOLD`, `CAPACITY_REJECTED`, `TRANSITION_REJECTED`, `ZONE_ENTER`, and `ZONE_EXIT`. Changing persisted `event_type` strings directly would break existing reports and tests.

### 1.3 Recommended Canonical Event Contract
1. **Keep Canonical Persisted Codes:** `ZONE_ENTER`, `ZONE_EXIT`, `Z1_LIFO_VIOLATION`, `CAPACITY_REJECTED`, `TRANSITION_REJECTED`, `AMBIGUOUS_IDENTITY`, `IDENTITY_LINK_CONFIRMED`, `BASKET_CREATED`.
2. **Optional Future Backward-Compatible Aliases (if external PLC/SCADA consumers require spec names):**
   - Expose `"alert_code": "VIP_LIFO_ORDER_NOT_SATISFIED"` in `Z1_LIFO_VIOLATION` payloads/exports as an alias alongside `Z1_LIFO_VIOLATION`.
   - Expose `"alert_code": "TARGET_ZONE_FULL"` in `TRANSITION_REJECTED` / `CAPACITY_REJECTED` payloads when rejection reason is zone capacity full.
   - **No code changes applied yet** so existing verified behavior remains intact until physical FAT confirms consumer needs.

---

## 2. Engineer Safety & Execution Rules

**MANDATORY:** Physical FAT tests (`FAT-03`–`FAT-20`) may be executed **ONLY** by an authorized factory engineer.

- **DO NOT** operate machine outputs, hoists, valves, or actuators outside authorized production/FAT procedures.
- **DO NOT** modify PLC ladder logic, registers, or network configuration.
- **DO NOT** disconnect production cameras without explicit plant supervisor authorization.
- **DO NOT** change camera credentials, IP addresses, or `backend/data/RCPL_FULL.db` during tests.
- **DO NOT** simulate real basket movements without factory authorization.
- **DO NOT** mark any `FAT-03`–`FAT-20` item `PASS` based on synthetic or software-only tests.

---

## 3. Physical FAT Execution Procedures (`FAT-03`–`FAT-20`)

| Test ID | Scope | Preconditions | Safe Execution Procedure | Expected Result |
|---|---|---|---|---|
| `FAT-03` | Physical camera-to-zone mapping | `FAT-01`, `FAT-02` PASS | Place physical marker/basket in each tank (`Z1`–`Z7`) and verify which `CAM-01`..`CAM-05` stream shows it. | Exact 1:1 ownership: `CAM-01` (`Z1,Z2`), `CAM-02` (`Z3`), `CAM-03` (`Z4`), `CAM-04` (`Z5`), `CAM-05` (`Z6,Z7`). |
| `FAT-04` | Zone polygon & entry/exit | `FAT-03` PASS; polygons saved | Move test basket into and out of each saved zone polygon; hold >= 2.5s inside and >= 2.5s outside. | Entry/exit triggers only after debounce (`>=2.0s`, `>=3` obs); no trigger on brief pass-through. |
| `FAT-05` | Live AI basket detection | YOLO model loaded | Present `loaded_basket`, `empty_basket` (`unloaded_basket`), and empty `crane_hook` in camera view. | `loaded_basket` and `unloaded_basket` detected accurately; `crane_hook` never classified as a basket. |
| `FAT-06` | Cross-camera Global Basket ID continuity | `FAT-05` PASS | Move same physical basket from `CAM-01` (`Z1`) to `CAM-02`/`CAM-03`/`CAM-04`/`CAM-05`. | Global Basket ID (`BASKET-...`) persists across cameras; ambiguous matches open `GlobalIdentityReview` without silent merge. |
| `FAT-07` | Confirmed `ZONE_ENTER` / `ZONE_EXIT` | `FAT-06` PASS | Complete tank entry and exit cycle. | Only confirmed `ZONE_ENTER` and `ZONE_EXIT` persisted; no events from camera switching alone. |
| `FAT-08` | Independent visit & re-entry | `FAT-07` PASS | Re-enter same zone with same basket. | New visit (`2nd Entry`) created; `1st Entry` preserved intact. |
| `FAT-09` | Z1 VIP Tank strict LIFO | 2 baskets in `Z1` | Exit Slot 2 (last in) first, then Slot 1 (first in). | Clean `ZONE_EXIT` for both; zero `Z1_LIFO_VIOLATION`. |
| `FAT-10` | Zone capacity (`Z1=2`, `Z2–Z7=1`) | Zones active | Attempt to place 3rd basket in `Z1` or 2nd basket in `Z2`–`Z7`. | Excess entry rejected (`CAPACITY_REJECTED` / `TRANSITION_REJECTED`). |
| `FAT-11` | Occupied target zone rejection | Target zone occupied | Route basket into an occupied `Z2`–`Z7` tank. | `TRANSITION_REJECTED` (spec: `TARGET_ZONE_FULL`) recorded; no double-occupancy. |
| `FAT-12` | Z1 LIFO violation | 2 baskets in `Z1` | Attempt to exit Slot 1 before Slot 2 exits `Z1`. | `Z1_LIFO_VIOLATION` (spec: `VIP_LIFO_ORDER_NOT_SATISFIED`) recorded & `LIFO_HOLD` latched in UI/DB. |
| `FAT-13` | 10-min duration & overdue alert | Open visit active | Leave basket in tank > 10 minutes. | UI & `process/status` transition visit to Overdue (`> 600s`); Limit Reached alert raised. |
| `FAT-14` | PLC connectivity | Authorized PLC access & driver | Test PLC connection in Machine Connection UI. | Machine status reports `ONLINE` with valid read-only telemetry. |
| `FAT-15` | PLC I/O signal verification | `FAT-14` PASS | Observe authorized PLC state transitions. | UI telemetry matches physical PLC input/output states. |
| `FAT-16` | PLC comm-loss & recovery | `FAT-14` PASS | Authorized network disconnect, then reconnect. | Status transitions to `DISCONNECTED` and recovers on reconnect. |
| `FAT-17` | Camera disconnect & reconnect | `FAT-02` PASS | Authorized stream disconnect on test camera, then restore. | Status transitions to `RECONNECTING`/`OFFLINE` and recovers `ONLINE` with fresh frames. |
| `FAT-18` | Event logging & audit history | `FAT-07`–`FAT-17` executed | Inspect Audit Logs & Basket Movement History. | Append-only audit & event records match physical run timestamps. |
| `FAT-19` | Batch & Basket reports | `FAT-07`–`FAT-09` executed | Export Global LIVE CSV/XLSX/PDF and Batch/Basket Production Reports. | Headings (`PRODUCTION QUALITY & PROCESS RECORD`, `BATCH/BASKET PRODUCTION REPORT`), RCPL Letter Pad, and counts match physical run. |
| `FAT-20` | Final authorized sign-off | `FAT-01`–`FAT-19` PASS | Plant engineer reviews all evidence & signs checklist. | Signed FAT acceptance recorded. |

---

## 4. Physical FAT Evidence Templates

### Template A — Five-Camera Physical Mapping (`FAT-03`)
- **Date/Time (IST):** `________________` | **Engineer:** `________________`
- **CAM-01 (`Z1 VIP Tank`, `Z2 Drain Tank 1`):** `[ ] Match  [ ] Mismatch` | **Screenshot/Ref:** `________________`
- **CAM-02 (`Z3 Drain Tank 2`):** `[ ] Match  [ ] Mismatch` | **Screenshot/Ref:** `________________`
- **CAM-03 (`Z4 Cold Water 1`):** `[ ] Match  [ ] Mismatch` | **Screenshot/Ref:** `________________`
- **CAM-04 (`Z5 Hot Water 1`):** `[ ] Match  [ ] Mismatch` | **Screenshot/Ref:** `________________`
- **CAM-05 (`Z6 Cold Water 2`, `Z7 Hot Water 2`):** `[ ] Match  [ ] Mismatch` | **Screenshot/Ref:** `________________`

### Template B — Live AI Basket Detection (`FAT-05`)
- **Loaded Basket Detection:** `[ ] PASS  [ ] FAIL` | **Confidence Range:** `________`
- **Empty/Unloaded Basket Detection:** `[ ] PASS  [ ] FAIL` | **Confidence Range:** `________`
- **Crane Hook Exclusion (0 false basket detections):** `[ ] PASS  [ ] FAIL` | **Notes:** `________________`

### Template C — Global Basket Identity Continuity (`FAT-06`)
- **Origin Camera/Zone:** `________________` | **Assigned `BASKET-...` ID:** `________________`
- **Destination Camera/Zone:** `________________` | **Persisted `BASKET-...` ID:** `________________`
- **Ambiguity Review Triggered (if tested):** `[ ] Yes  [ ] No  [ ] N/A` | **Silent Auto-Merge Observed?** `[ ] No (PASS)  [ ] Yes (FAIL)`

### Template D — Seven-Zone Entry/Exit & Re-Entry (`FAT-04`, `FAT-07`, `FAT-08`)
- **Zones Tested:** `[ ] Z1  [ ] Z2  [ ] Z3  [ ] Z4  [ ] Z5  [ ] Z6  [ ] Z7`
- **Debounce Confirmed (>= 2.0s):** `[ ] PASS  [ ] FAIL` | **False Trigger on Camera Switch?** `[ ] No (PASS)  [ ] Yes (FAIL)`
- **Re-Entry (`1st Entry` preserved + `2nd Entry` created):** `[ ] PASS  [ ] FAIL`

### Template E — Z1 LIFO & Violation (`FAT-09`, `FAT-12`)
- **Batch ID:** `________________` | **Slot 1 Basket:** `________________` | **Slot 2 Basket:** `________________`
- **Valid LIFO Exit (Slot 2 then Slot 1):** `[ ] PASS  [ ] FAIL`
- **Violation Test (Slot 1 before Slot 2):** `Z1_LIFO_VIOLATION` recorded? `[ ] Yes  [ ] No` | `LIFO_HOLD` latched in UI? `[ ] Yes  [ ] No`

### Template F — Zone Capacity (`FAT-10`, `FAT-11`)
- **Z1 3rd Basket Rejected (`CAPACITY_REJECTED`):** `[ ] PASS  [ ] FAIL`
- **Z2–Z7 2nd Basket Rejected (`TRANSITION_REJECTED`):** `[ ] PASS  [ ] FAIL` | **Zone Tested:** `________`

### Template G — Duration & 10-Minute Overdue (`FAT-13`)
- **Basket ID / Zone:** `________________` | **Entry Time:** `________` | **Duration at 10m+:** `________`
- **Overdue KPI / Status Updated:** `[ ] PASS  [ ] FAIL`

### Template H — PLC Connectivity & I/O (`FAT-14`, `FAT-15`, `FAT-16`)
- **PLC Endpoint (Masked):** `________________` | **Online Status (`FAT-14`):** `[ ] PASS  [ ] FAIL`
- **I/O Telemetry Match (`FAT-15`):** `[ ] PASS  [ ] FAIL` | **Comm-Loss & Recovery (`FAT-16`):** `[ ] PASS  [ ] FAIL`

### Template I — Camera Disconnect/Reconnect (`FAT-17`)
- **Camera ID:** `________` | **Disconnect Time:** `________` | **Status Observed (`RECONNECTING`/`OFFLINE`):** `________`
- **Reconnect Time:** `________` | **Fresh Frame Resumed:** `[ ] PASS  [ ] FAIL`

### Template J — Full Batch-to-Basket Cycle & Reports (`FAT-18`, `FAT-19`, `FAT-20`)
- **Batch ID:** `________________` | **Basket IDs:** `________________`
- **Route Completed (`Z1 -> Z2/Z3 -> Z4 -> Z5 -> Z6/Z7`):** `[ ] PASS  [ ] FAIL`
- **Audit Logs Match (`FAT-18`):** `[ ] PASS  [ ] FAIL`
- **Reports Exported (`FAT-19` — CSV/XLSX/PDF + RCPL Letter Pad):** `[ ] PASS  [ ] FAIL`
- **Authorized Engineer Sign-Off (`FAT-20`):** Name `________________` | Signature `________________` | Date `________________`
