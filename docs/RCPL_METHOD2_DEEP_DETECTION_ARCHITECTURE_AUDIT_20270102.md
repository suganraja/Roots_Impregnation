# RCPL Method 2 — Deep Detection Architecture Audit (02 January 2027)

> **Audit Mode:** Strictly read-only. Zero source files, database records, services, or camera configurations were modified.  
> **Statuses Used:** `VERIFIED` (confirmed directly from inspected source), `NOT VERIFIED` (runtime/hardware/uninspected), `INFERRED` (architectural implication from verified code).

---

## 1. Executive Summary
- The RCPL Impregnation Monitoring System uses a **single shared YOLO model** (`best.pt`, strictly 2 classes: `loaded_basket` and `unloaded_basket`, rejecting `crane_hook` or extra classes), **FIFO-fair inference locking** (`_FairInferLock`), **per-camera isolated ByteTrack sessions** (`ByteTrackSession`), **class stabilization** (`CLASS_STABILITY_OBSERVATIONS = 3`), **polygon zone detection** (`ZoneSet`), and **persistent Global Basket Identity** (`GlobalLiveCoordinator`).
- **Method 2 (Strict Z1 Deferred Permanent IDs + Pre-Assigned Batch Queue + Zone Waiting State)** is wired directly into `GlobalLiveCoordinator` (`_create_z1_basket()`, `_enter_zone_in_session()`, `_exit_current_zone()`), with the primary live UI mounted inside `GlobalLiveDashboard.jsx` (`/live`).
- **Critical Reality Check:** Static source wiring is `VERIFIED`, while runtime tests (`pytest`, `npm run build`), Uvicorn restart (`reload=False`), and physical 5-camera CCTV validation remain `NOT VERIFIED` due to the environment's Group Policy PowerShell block and lack of `cmd.exe` / live camera access.

---

## 2. Complete Detection File Inventory

| Exact File Path | Purpose | Status |
|---|---|---|
| `backend/app/detection/detector.py` | Singleton YOLO model loading (`get_model`), `_FairInferLock`, `_configure_cpu_threads`, `valid_bbox`, `Detector.detect`, `ByteTrackSession` | Active (`VERIFIED`) |
| `backend/app/services/global_live_runtime.py` | `CameraWorker` (5 threads, `_run`, `_water_loop`), `_stable_class`, `_zones_for`, frame/AI rate control | Active (`VERIFIED`) |
| `backend/app/services/global_live_coordinator.py` | `GlobalLiveCoordinator`: `observe_frame`, `_guard_identities`, `_stamp_identities`, `_create_z1_basket`, `_resolve_or_hold`, `_enter_zone_in_session`, `_exit_current_zone`, `mark_camera_lost`, `_evaluate_basket_completion`, `_evaluate_batch_completion` | Active (`VERIFIED`) |
| `backend/app/batch_manager/global_live_persistence.py` | `GlobalLivePersistence`: atomic `create_batch`, `create_coordinated_basket`, `open_visit`, `close_visit`, `record_event`, `create_identity_review` | Active (`VERIFIED`) |
| `backend/app/services/method2_engine.py` | `_engine_lock`, `register_z1_first_basket`, `confirm_z1_pair_and_create_batch`, `generate_expected_route`, `sync_formed_batch_to_method2`, `validate_and_activate_zone_entry`, `confirm_zone_exit`, `handle_z1_timeouts`, `get_method2_dashboard_snapshot` | Active (`VERIFIED`) |
| `backend/app/database/global_live_models.py` | `GlobalBasket`, `GlobalLiveBatch`, `GlobalLiveBatchMembership`, `GlobalZoneVisit`, `GlobalBasketLink`, `GlobalBasketEvent`, `GlobalIdentityReview`, `GlobalLiveZoneConfig`, `GlobalLiveZoneConfigHistory`, `GlobalLiveCameraZoneAssignment`, `TankWaterCycle`, `TankWaterEvent` | Active (`VERIFIED`) |
| `backend/app/database/method2_models.py` | `Method2Z1PendingBasket`, `Method2ExpectedRoute`, `Method2ZoneQueueItem`, `Method2ExceptionEvent` | Active (`VERIFIED`) |
| `backend/app/services/process_rules.py` | Single source of truth for `WATER_STAGES`, `PAIRED_COLD_FOR_HOT`, `auto_route_allows`, `route_done`, `limit_state` | Active (`VERIFIED`) |
| `backend/app/api/global_live_runtime.py` | Authenticated `/api/global-live/runtime/*` REST APIs & reports | Active (`VERIFIED`) |
| `backend/app/api/method2.py` | Authenticated `/api/method2/*` REST APIs | Active (`VERIFIED`) |
| `backend/app/api/water_monitoring.py` | Authenticated `/api/global-live/water/*` REST APIs | Active (`VERIFIED`) |
| `frontend/src/components/GlobalLiveDashboard.jsx` | Primary `/live` dashboard (5 CCTV cards, `#19E112` bounding boxes, zone overlays, Water Monitoring, Global LIVE Records, `<Method2Queue />`) | Active (`VERIFIED`) |
| `frontend/src/pages/Method2Queue.jsx` | Method 2 VIP Tank, 7 zone waiting queues, batch progress, open exceptions | Active (`VERIFIED`) |

---

## 3. Architecture Diagrams (Mermaid)

### A. Complete Detection Execution Pipeline
```mermaid
flowchart TD
    CAM["5 CCTV Streams (CAM-01..CAM-05)"] --> CAP["camera_stream_manager.latest_raw_frame()"]
    CAP --> CW["CameraWorker._run()"]
    CW --> DET["Detector.detect() [FIFO _FairInferLock]"]
    DET --> YOLO["best.pt (loaded_basket / unloaded_basket)"]
    YOLO --> BT["ByteTrackSession.update() [per camera session]"]
    BT --> STAB["_stable_class() [3 observations]"]
    STAB --> ZONE["ZoneSet polygon check"]
    ZONE --> COORD["GlobalLiveCoordinator.observe_frame()"]
    COORD --> GUARD["_guard_identities() [crossing & overlap guard]"]
    COORD --> Z1["_create_z1_basket() [Deferred IDs]"]
    COORD --> ENT["_enter_zone_in_session() [Z2..Z7]"]
    COORD --> EXT["_exit_current_zone() [physical exit]"]
    Z1 --> M2["method2_engine.py [_engine_lock]"]
    ENT --> M2
    EXT --> M2
    M2 --> DB[("SQLite RCPL_FULL.db")]
    COORD --> WS["hub.publish() WebSocket"]
    DB --> API["/api/global-live/runtime/* & /api/method2/*"]
    API --> UI["GlobalLiveDashboard.jsx (/live)"]
```

### B. Temporary Identity to Permanent Basket ID Lifecycle
```mermaid
flowchart LR
    T1["CAM-01 ByteTrack ID (session:tid1)"] --> S1["Z1 Confirmation (3 obs, >=2s, conf>=0.80)"]
    S1 --> P1["Method2Z1PendingBasket<br/>WAITING_FOR_SECOND_BASKET<br/>batch_id=NULL, basket_id=NULL"]
    T2["CAM-01 Distinct Track (session:tid2)"] --> S2["Z1 Confirmation (distinct track)"]
    P1 --> ATOM["Atomic Pair Confirmation"]
    S2 --> ATOM
    ATOM --> B["1 GlobalLiveBatch (BATCH-...)"]
    B --> BK1["Slot 1: BASKET-... (preserves t1) → Z3"]
    B --> BK2["Slot 2: BASKET-... (preserves t2) → Z2"]
    BK1 --> RT["Method2ExpectedRoute + Method2ZoneQueueItem"]
    BK2 --> RT
```

### C. Five-Camera & Seven-Zone Association
```mermaid
flowchart LR
    C1["CAM-01"] --> Z1["Z1: VIP Tank (cap 2)"]
    C1 --> Z2["Z2: Drain Tank 1 (cap 1, Slot 2)"]
    C2["CAM-02"] --> Z3["Z3: Drain Tank 2 (cap 1, Slot 1)"]
    C3["CAM-03"] --> Z4["Z4: Cold Water 1 (cap 1)"]
    C4["CAM-04"] --> Z5["Z5: Hot Water 1 (cap 1)"]
    C5["CAM-05"] --> Z6["Z6: Cold Water 2 (cap 1)"]
    C5 --> Z7["Z7: Hot Water 2 (cap 1)"]
```

### D. File-to-File Dependency Architecture
```mermaid
flowchart TD
    MAIN["app/main.py"] --> GLR["global_live_runtime.py"]
    MAIN --> M2API["api/method2.py"]
    MAIN --> GLAPI["api/global_live_runtime.py"]
    MAIN --> M2SCHED["method2-z1-timeout-scheduler"]
    GLR --> DET["detection/detector.py"]
    GLR --> GLC["global_live_coordinator.py"]
    GLC --> GLP["global_live_persistence.py"]
    GLC --> M2ENG["method2_engine.py"]
    M2API --> M2ENG
    M2SCHED --> M2ENG
    M2ENG --> PR["process_rules.py"]
    M2ENG --> M2MOD["database/method2_models.py"]
    GLP --> GLMOD["database/global_live_models.py"]
```

### E. Detection Event to Method 2 Database Persistence
```mermaid
flowchart LR
    OBS["Confirmed Observation"] --> SW{"Zone?"}
    SW -->|Z1 Slot 1| PEND["method2_z1_pending_baskets"]
    SW -->|Z1 Slot 2| PAIR["global_live_batches + global_baskets<br/>+ method2_expected_routes + method2_zone_queue_items"]
    SW -->|Z2..Z7 Enter| VAL["validate_and_activate_zone_entry()"]
    VAL -->|OK| PROC["queue_state = PROCESSING"]
    VAL -->|Wrong/Unknown| EXC["method2_exception_events (HOLD/EXCEPTION)"]
    SW -->|Exit| EXIT["confirm_zone_exit() → duration_s + COMPLETED"]
```

---

## 4. YOLO Model Audit (`backend/app/detection/detector.py`)
- **Single model instance:** `_model` protected by `_model_lock` (`VERIFIED`).
- **Strict 2-class enforcement:** `_SEMANTIC_CLASSES` maps `"loaded basket" → "loaded_basket"`, `"unloaded basket" / "empty basket" → "unloaded_basket"`; any other label (including `crane_hook`) raises `RuntimeError` (`VERIFIED`).
- **CPU Thread Tuning:** `_configure_cpu_threads()` caps PyTorch threads at `min(12, max(1, (cpus * 3) // 5))` to avoid starving MJPEG threads (`VERIFIED`).
- **Fair Scheduling:** `_FairInferLock` guarantees FIFO ordering across all 5 camera workers (`VERIFIED`).
- **Device:** Auto-selects CUDA (`0`) if available, otherwise CPU (`VERIFIED`).
- **Actual `.pt` weights metadata at runtime:** `NOT VERIFIED` (cannot run Python here).

---

## 5. ByteTrack Audit (`backend/app/detection/detector.py`)
- **Isolation:** One `ByteTrackSession(fps)` per camera worker (`VERIFIED`).
- **Track Buffer:** `max(30, int(15 * max(fps, 1)))` keeps lost tracks ~15s (`VERIFIED`).
- **Identity Hierarchy:**
  1. YOLO detection (`bbox`, `cls`, `conf`) — frame-local.
  2. ByteTrack `track_id` — camera-session temporary ID (`int`).
  3. Camera tracking ref (`{tracker_session}:{tracker_id}`) — resets on camera reconnect.
  4. Global temporary Z1 record (`Method2Z1PendingBasket`) — unlinked before slot 2 confirms.
  5. Permanent `GlobalBasket.basket_id` + `GlobalLiveBatch.batch_id` — persisted across all 5 cameras via `GlobalBasketLink`.

---

## 6. Failure Scenario Matrix

| Scenario | Protection | Risk | Status |
|---|---|---|---|
| Same basket detected repeatedly in Z1 | `register_z1_first_basket()` idempotent on `temp_track_id`; cannot confirm itself | LOW | `VERIFIED` |
| Two baskets overlap / cross | `_guard_identities()` detects `CROSSING_IOU > 0.30` and calls `_hold_pair()` (`IDENTITY_HOLD`) | MEDIUM | `VERIFIED` |
| Basket temporarily disappears | `ByteTrackSession` keeps ~15s buffer; `MAX_OBSERVATION_GAP = 12.0s`; no exit on disappearance | MEDIUM | `VERIFIED` |
| Camera disconnects | `mark_camera_lost()` never calls `confirm_zone_exit()`; logs `EXIT_WAITING_FOR_CAMERA_EVIDENCE` | LOW | `VERIFIED` |
| Unexpected basket in Z2..Z7 | `validate_and_activate_zone_entry()` logs `UNEXPECTED_BASKET_IN_ZONE` (`EXCEPTION`) | LOW | `VERIFIED` |
| Unknown identity in Z2..Z7 | Returns `HOLD`, records `UNKNOWN_BASKET_IDENTITY` | LOW | `VERIFIED` |
| Duplicate Z1 timeout | `handle_z1_timeouts()` checks for existing `OPEN` `Z1_SECOND_BASKET_TIMEOUT` | LOW | `VERIFIED` |
| Multi-worker concurrent entry | `_engine_lock` protects single-worker Uvicorn only | MEDIUM (multi-worker) | `VERIFIED` |
| DB write failure mid-transaction | `session_scope()` rolls back on exception; `logger.exception(...)` records failure | LOW | `VERIFIED` |
| Physical 5-camera runtime behavior | Requires live cameras & Uvicorn restart | HIGH (untested) | `NOT VERIFIED` |

---

## 7. Test Coverage & Remaining Actions
- **Isolated Unit/Integration Tests (`backend/tests/test_method2_queue.py`):** Covers deferred Z1, duplicate track, timestamp preservation, LIFO `Z3`/`Z2`, wrong/unknown basket, Z4 single-capacity barrier race, duplicate timeout dedup, dynamic `Z6/Z7`, and restart recovery (`NOT VERIFIED` — awaiting `cmd.exe` execution).
- **Recommended Safe Sequence (in `cmd.exe`):**
  1. Backup `RCPL_FULL.db`.
  2. Run `py_compile` & `pytest tests\test_method2_queue.py -v`.
  3. Run `npm run build` in `frontend\`.
  4. Approve Uvicorn restart (`reload=False`).
  5. Perform live 5-camera validation at `/live`.

---

## 8. Final Overall Assessment
The detection, tracking, identity, and Method 2 architecture is **cleanly integrated and statically `VERIFIED` in source**, with zero conflicting duplicate detection pipelines, strict Z1 deferred permanent IDs, verified LIFO drain order (`slot 1 → Z3`, `slot 2 → Z2`), and full privacy/safety protections. **Production readiness remains `NOT VERIFIED`** until `pytest`, `npm run build`, approved Uvicorn restart, and real 5-camera CCTV validation succeed.
