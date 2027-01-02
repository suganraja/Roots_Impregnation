# RCPL Detection & Zone Entry Problem Investigation — Clearcam Technical Solution Comparison

**Date:** 2027-01-02  
**Mode:** READ-ONLY AUDIT (zero source code, DB, model, or runtime changes)  
**Reference Repository:** `https://github.com/roryclear/clearcam.git`  
**Project:** `C:\Users\pc\Documents\RCPL-ROOTS\Roots_Impregnation`

---

## Executive Summary

We compared RCPL's actual production pipeline against the architectural patterns used in **Clearcam** (`roryclear/clearcam`):
- **YOLOv9 detection (`tinygrad`)** vs. RCPL's **Ultralytics YOLO (`best.pt`)** in `backend/app/detection/detector.py`.
- **OC-SORT multi-object tracking** vs. RCPL's **ByteTrack** (`ByteTrackSession`) in `backend/app/detection/detector.py`.
- **FFmpeg RTSP ingestion** vs. RCPL's **OpenCV `cv2.VideoCapture(..., cv2.CAP_FFMPEG)`** in `backend/app/services/camera_stream.py`.
- **RCPL zone-entry & Method 2 pipeline** (`geometry.py` → `global_live_runtime.py` → `global_live_coordinator.py` → `method2_engine.py`).

**Bottom line:** Clearcam should **not** replace RCPL's YOLO model, ByteTrack tracker, or Method 2/LIFO zone logic. However, **three specific Clearcam-aligned engineering techniques** address RCPL's highest-impact failure modes:
1. **Explicit RTSP-over-TCP & low-latency FFmpeg options** (`rtsp_transport;tcp`, `fflags;nobuffer`, `max_delay`) to reduce stream freezes and packet-loss corruption in `camera_stream.py`.
2. **Stationary-object / occlusion-aware track & bbox gating** (Clearcam's OC-SORT observation-centric recovery philosophy) — *without* replacing ByteTrack — by auditing `enter_fraction` (`0.80`), `ENTRY_MIN_CONFIDENCE` (`0.80`), and class-stability jitter (`CLASS_STABILITY_OBSERVATIONS = 3`).
3. **Clearer separation of stale held Z1 baskets vs. new physical arrivals** and **operator-configurable diagnostics** (without weakening identity or LIFO rules).

---

## PART A — Detection Comparison (Clearcam YOLOv9 vs. RCPL `detector.py`)

| Dimension | Clearcam (YOLOv9) | RCPL (`backend/app/detection/detector.py` & `config.py`) | Gap / Impact |
|---|---|---|---|
| **Model & Classes** | General COCO YOLOv9 (person, car, etc.) on `tinygrad` (Apple Silicon / AMD / NV) | Custom singleton `best.pt` strictly enforcing 2 classes: `loaded_basket`, `unloaded_basket` (`detector.py:24-60`). | RCPL cannot filter operators (`person`) natively; a person misclassified as `loaded_basket` (e.g., `CAM-04`) passes straight through. |
| **Confidence Filtering** | Tunable per-class detection confidence thresholds | Two-tier threshold: `conf_threshold = 0.35` (`config.py:56`) in YOLO/ByteTrack, then **`ENTRY_MIN_CONFIDENCE = 0.80`** (`global_live_coordinator.py:45`) for new Z1 entry. | **High impact:** Detections at `0.50–0.79` render boxes (`IDENTITY PENDING`) on `CAM-01` yet silently never satisfy the Z1 entry gate. |
| **Frame Preprocessing / Resize** | Standard letterbox resize to model input size | Native raw frame from `latest_raw_frame()` (zero JPEG round-trip), Ultralytics letterbox `imgsz = 640` (`config.py:58`), `iou_threshold = 0.5`. | Clean; no extra resize loss inside `detector.py`. |
| **Scheduling & Concurrency** | Hardware-accelerated local inference loop | Shared `_FairInferLock` FIFO lock (`detector.py:86-108`) across 5 camera workers; CPU thread cap `min(12, max(1, (cpus*3)//5))`; `min_ai_interval = 1.0 / camera_preview_fps` (default 5 FPS). | FIFO prevents starvation, but on CPU-only hosts 5 cameras share 1 lock — frame gaps of 2–10s can occur, delaying `MIN_OBSERVATIONS = 3` / `CONFIRM_SECONDS = 2.0s`. |
| **Missed Detection Handling** | Frame-level detection feed to tracker | Class stability filter `_stable_class()` requires 3 consecutive identical class observations (`CLASS_STABILITY_OBSERVATIONS = 3`, `global_live_runtime.py:30-45`). | Brief flicker between `loaded_basket` and `unloaded_basket` drops frames before they reach `observe_frame()`. |

---

## PART B — Tracking Comparison (Clearcam OC-SORT vs. RCPL ByteTrack)

*(Constraint: ByteTrack is **not** replaced.)*

| Dimension | Clearcam (OC-SORT) | RCPL (`ByteTrackSession`, `detector.py:186-215`) | Assessment |
|---|---|---|---|
| **Track ID Stability** | Observation-Centric Kalman recovery + momentum consistency (reduces drift after occlusion) | ByteTrack 2-stage IoU association (`bytetrack.yaml`) with `track_buffer = max(30, int(15 * max(fps, 1)))` (~15s). | Good baseline; low inference FPS on CPU stretches real time between updates, increasing ID churn. |
| **Overlapping Objects** | Observation-centric direction/momentum association | Pure IoU matching; RCPL adds `_guard_identities()` (`CROSSING_IOU = 0.30`, `LOOK_ALIKE_THRESHOLD = 0.90`) in `global_live_coordinator.py` to latch `IDENTITY_HOLD` rather than silently swap IDs. | Safe against silent swaps, but held baskets remain `status="ACTIVE"` in `Z1` and block new arrivals if unresolved. |
| **Stationary Tracking** | Explicitly tracks stationary objects across temporary misses | `same_spot_match()` (`SAME_SPOT_IOU = 0.60`, `SAME_SPOT_MAX_SECONDS = 30`) + Plan 3 ByteTrack ID churn guard in `_create_z1_basket()`. | Already handles Z1 churn on pending first basket; extend telemetry before tuning thresholds. |
| **Confirmation** | Tracker-side hit streaks | Dual gate: `CLASS_STABILITY_OBSERVATIONS = 3` in runtime + `MIN_OBSERVATIONS = 3` / `CONFIRM_SECONDS = 2.0s` + `ENTRY_MIN_CONFIDENCE = 0.80` in coordinator. | Safe against false entries, but adds latency & silent rejection when confidence hovers around `0.70–0.79`. |

---

## PART C — Camera Reliability Comparison (Clearcam FFmpeg vs. RCPL `camera_stream.py`)

| Dimension | Clearcam (FFmpeg) | RCPL (`backend/app/services/camera_stream.py:210-226, 309-435`) | Gap / Recommendation |
|---|---|---|---|
| **RTSP Transport** | Explicit TCP transport option (avoids UDP packet loss/macroblock corruption) | `cv2.VideoCapture(source, cv2.CAP_FFMPEG, [OPEN_TIMEOUT, READ_TIMEOUT])` — **does NOT explicitly force `rtsp_transport;tcp`**. | **High value:** On industrial Wi-Fi/switches, UDP drops cause gray smeared frames and false `No frames received`. Test `OPENCV_FFMPEG_CAPTURE_OPTIONS="rtsp_transport;tcp|fflags;nobuffer|max_delay;500000"`. |
| **Buffering / Latency** | Direct FFmpeg pipe with minimal buffering | `capture.set(cv2.CAP_PROP_BUFFERSIZE, 1)` + continuous `capture.read()` drain without sleeping (`camera_stream.py:356-367`). | Good design; `nobuffer` at FFmpeg demuxer layer further reduces latency. |
| **Timeouts & Reconnect** | Process restart on stream stall | `camera_open_timeout_ms = 5000`, `camera_read_timeout_ms = 5000`, exponential backoff up to `camera_reconnect_max_s = 15.0`, clears cached ONVIF URI on open failure (`camera_stream.py:331-334`). | Already solid; also logs sanitized errors without leaking credentials. |
| **Multi-camera Load** | Separate reader per camera | Dedicated daemon thread per camera + bounded 1-slot raw frame buffer (`_orig_frame`) + independent JPEG throttle. | Well isolated; camera freeze detection triggers `mark_camera_lost()` without closing open visits. |

---

## PART D — RCPL Zone Entry Trace & Exact Failure Points

```
Camera Frame (camera_stream.py: latest_raw_frame)
  → YOLO Inference (detector.py: conf=0.35, iou=0.5, imgsz=640, _FairInferLock)
  → ByteTrack (detector.py: ByteTrackSession, ~15s buffer)
  → Class Stability (global_live_runtime.py: 3 consecutive identical class frames)
  → Zone Polygon Mapping (geometry.py: fraction_inside >= enter_fraction=0.80)
  → GlobalLiveCoordinator.observe_frame()
      ├─ [FAIL POINT 1] class_name != "loaded_basket" (unlinked detection silently dropped)
      ├─ [FAIL POINT 2] Z1 confidence < ENTRY_MIN_CONFIDENCE (0.80) or streak < 3 obs / 2.0s
      ├─ [FAIL POINT 3] _create_z1_basket(): older ACTIVE IDENTITY_HOLD / LIFO_HOLD baskets
      │                 in Z1 force AMBIGUOUS_IDENTITY review or Z1_CAPACITY_FULL (2/2)
      ├─ register_z1_first_basket() → Method2Z1PendingBasket
      ├─ confirm_z1_pair_and_create_batch() → 1 Batch + 2 Baskets (atomic)
      └─ _resolve_or_hold() [FIXED: removed stray `waiting_event` NameError]
  → _enter_zone_in_session() → _transition_allowed() → validate_and_activate_zone_entry()
  → GlobalZoneVisit + Method2ZoneQueueItem + WebSocket → Global LIVE 10-column table
```

**Where each issue happens:**
- **Missed entry:** `enter_fraction = 0.80` (`config.py:69`) is very strict when a basket is partially occluded by a crane hook/operator or near the polygon edge; combined with `ENTRY_MIN_CONFIDENCE = 0.80`, valid baskets stall silently.
- **Blocked entry (`IDENTITY UNCERTAIN`):** Stale `ACTIVE` baskets in `Z1` holding `IDENTITY_HOLD` / `LIFO_HOLD` block `register_z1_first_basket()` via `uncertain_candidates` (`global_live_coordinator.py:609`).
- **Incorrect entry / false positive:** `best.pt` has only 2 basket classes; operator bodies misclassified as `loaded_basket` inside a polygon can trigger noise if confidence is high.
- **Duplicate entry:** Well-guarded by unique `event_key` in `global_basket_events`, idempotent `generate_expected_route()`, and Plan 3 ByteTrack ID churn guard.

---

## PART E — Prioritized Recommendations (Awaiting Approval Before Implementation)

| Issue | Root Cause Evidence | RCPL Current | Clearcam Technique | Proposed Solution | Expected Benefit | Risk | Affected Files | Required Tests |
|---|---|---|---|---|---|---|---|---|
| **1. RTSP freezes / macroblock corruption** | `camera_stream.py:213` omits explicit TCP transport | `cv2.CAP_FFMPEG` with timeouts only | Explicit FFmpeg TCP + low-latency flags | Add configurable `OPENCV_FFMPEG_CAPTURE_OPTIONS` (`rtsp_transport;tcp\|fflags;nobuffer\|max_delay;500000`) | Eliminates UDP drops & reduces corrupted frames | Low (fallback to default if camera rejects TCP) | `camera_stream.py`, `config.py` | Multi-camera reconnect & frame-age check |
| **2. Silent Z1 entry misses** | `ENTRY_MIN_CONFIDENCE = 0.80` + `enter_fraction = 0.80` + 3-frame class stability | Hardcoded `0.80` & `0.80` | Per-class tunable thresholds | Make `ENTRY_MIN_CONFIDENCE` env-configurable (keep default `0.80` until real `GL_PIPELINE` confidences are measured) | Tune accurately from live CCTV evidence | Low if gated by real logs | `config.py`, `global_live_coordinator.py` | Unit test verifying config override + rejection tests |
| **3. Stale `IDENTITY_HOLD` / `LIFO_HOLD` blocking Z1** | `_create_z1_basket()` includes old held Z1 baskets in `occupying` / `uncertain_candidates` | Manual operator review only | Clear separation of stale tracks | Audit live DB rows first; resolve verified stale reviews via operator API (never auto-delete) | Immediately unblocks new Z1 batches | Low (zero rule weakening) | Operator workflow / DB audit only | `test_observe_frame_deferred_id_and_id_churn_guard` |
| **4. CPU inference lag across 5 cameras** | Single `_FairInferLock` shared by 5 workers | CPU inference capped at 12 threads | Hardware acceleration (`NV` / GPU) | Enable CUDA (`DEVICE=0`) if NVIDIA GPU is present; measure via `runtime_device_info()` | Lower latency, tighter ByteTrack ID stability | None if validated with existing `best.pt` | `.env` / deployment config only | 5-camera latency & `inference_fps` benchmark |
| **5. Operator false positive (`CAM-04`)** | 2-class `best.pt` has no `person` class | Accepts any box matching basket classes | Multi-class COCO model | Collect real `CAM-04` false-positive frames as negative examples for future `best.pt` retraining (do **not** replace model now) | Removes false boxes on operators | Medium if retrained hastily | Future model release | Offline evaluation on recorded CCTV clips |

---

## Strict Compliance Statement
- **No source files modified** during this audit.
- **No dependencies installed.**
- **No changes** to YOLO weights, ByteTrack, Method 2, `RCPL_FULL.db`, Git state, or running Uvicorn/CCTV.
- **Created only:** `docs/RCPL_DETECTION_ENTRY_CLEARCAM_SOLUTION_AUDIT_20270102.md`.
- **Awaiting explicit user approval** before implementing any recommendation above.
