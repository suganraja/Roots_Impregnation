# RCPL Impregnation Monitoring System — Complete Detection Architecture Report

> **Project Root:** `C:\Users\pc\Documents\RCPL-ROOTS\Roots_Impregnation`
> **Mode:** Read-only technical audit (zero production detection files modified during export).

---

## 1. Detection Architecture & Execution Flow
Two detection pipelines share the same centralized YOLO detector (`backend/app/detection/detector.py`):
- **Global LIVE (5-camera production):**
  `RTSP (CAM-01..05)` → `CameraStreamSession._capture_loop()` (`backend/app/services/camera_stream.py`) → bounded 1-slot raw frame buffer (`_orig_frame`) → `CameraWorker._run()` (`backend/app/services/global_live_runtime.py`) → `Detector.detect_with_metrics()` / `detect()` → `ByteTrackSession.update()` → 3-observation `_stable_class()` → `ZoneSet.best_zone()` polygon crossing → `GlobalLiveCoordinator.observe_frame()` (`backend/app/services/global_live_coordinator.py`) → `GlobalLivePersistence` → WebSocket/REST → `GlobalLiveDashboard.jsx`.
- **Video Analysis (uploaded MP4 / isolated live):**
  `AnalysisSession._run()` (`backend/app/detection/pipeline.py`) → `Detector.detect()` → `ByteTrackSession.update()` → `ProcessEngine.process_frame()` (`backend/app/events/engine.py`) → `DbSink` → `overlay.draw()`.

## 2. Model Loading & Inference Pipeline
- Single shared model instance loaded lazily by `get_model()` in `backend/app/detection/detector.py` under `_model_lock`.
- Serialized via strict FIFO `_FairInferLock` to prevent any camera worker from starving the others.
- Runs under `torch.inference_mode()` with CPU thread capping (`_configure_cpu_threads()` — caps to ~60% of host cores, max 12, leaving headroom for MJPEG streaming threads).
- `model_info()` exposes `loaded`, `model_path`, `size_bytes`, `sha256`, `task`, `architecture`, `raw_classes`, `classes`, `class_ids`, `ignored_classes`, `filter_class_ids`, `imgsz`, `conf_threshold`, `iou_threshold`, `device`, and `preprocessing_version` (`"ultralytics-letterbox-v1"`).

## 3. Class Mapping Correctness
Verified against current `backend/models/best.pt` (SHA-256: `a5be3bae63c8cdee337345b9d2a119b9d2a119c863fc18e6ff4446b56b598625cdba3af8`, task: `detect`, architecture: `DetectionModel`, `imgsz: 640`):
- Raw ID `0` (`loaded_basket`) → **`"loaded_basket"`**
- Raw ID `1` (`empty_basket`) → **`"unloaded_basket"`**
- Two-layer filtering: `classes=[0, 1]` passed into `model.predict()` **and** pre/post filtering in `ByteTrackSession.update()`. Any invalid class ID (`2`, `99`, etc.) is dropped.
- Strict startup validation rejects unexpected class counts or unknown labels.

## 4. Confidence & IoU Configuration
- Centralized in `backend/app/core/config.py` (overridable via `backend/.env`):
  - `conf_threshold = 0.35`, `iou_threshold = 0.5`, `imgsz = 640`, `device = "auto"`, `process_fps = 5.0`.
- Entry/exit rules:
  - `enter_fraction = 0.80`, `exit_fraction = 0.03`, `enter_confirm_s = 2.0`, `exit_confirm_s = 2.0`.
  - Global LIVE Z1 new-basket entry additionally enforces `ENTRY_MIN_CONFIDENCE = 0.80` and `MIN_OBSERVATIONS = 3`.
  - Exit confirmation checks `EXIT_MIN_CONFIDENCE = 0.35` and `get_settings().exit_confirm_s`.

## 5. Frame Processing & FPS Bottlenecks
- CCTV preview decoding and JPEG encoding run in independent `CameraStreamSession` threads (draining `VideoCapture` continuously at native camera FPS with a 1-slot buffer).
- AI inference on CPU runs sequentially across all 5 cameras through `_FairInferLock` (~0.1–0.65 FPS per camera depending on CPU speed).
- Preview frames skipped between slow AI inferences are counted in `CameraWorker._run()` as `dropped_frames` (relabeled **`AI Skipped`** in `GlobalLiveDashboard.jsx` to avoid confusion with RTSP network loss).
- `tank_water_observer` was decoupled into its own `_water_thread` per monitored-zone camera (`CAM-01`, `CAM-03`, `CAM-04`, `CAM-05`) so slow YOLO inference does not mark tanks `Observer Offline`.

## 6. ByteTrack Integration
- One independent `ByteTrackSession` per camera worker / analysis session (IDs never leak across cameras).
- Uses Ultralytics `bytetrack.yaml` with `track_buffer = max(30, int(15 * max(fps, 1)))`.
- Empty detections still call `tracker.update(empty_boxes, frame)` to age lost tracks properly.
- Boxes clipped and validated via `valid_bbox()` (finite, positive area, confidence in `[0, 1]`).

## 7. Tracker ID Stability
- Camera-local ByteTrack IDs are **never** treated as Global Basket IDs.
- Persistent identity is stored in `GlobalBasket` (`BASKET-YYYYMMDD-NNNN`) and `GlobalBasketLink` (`camera_id`, `local_track_id`, `link_generation`).
- Coordinator uses `_stable_class()` (3 consecutive observations), `SAME_SPOT_IOU = 0.60`, appearance cosine similarity (`IDENTITY_MATCH_THRESHOLD = 0.94`, `IDENTITY_MATCH_MARGIN = 0.05`, bbox area ratio `dim_sim >= 0.25`), and `GlobalIdentityReview` for ambiguous cases.

## 8. Camera-to-Detection Integration
- `CAM-01`: `Z1, Z2` | `CAM-02`: `Z3` | `CAM-03`: `Z4` | `CAM-04`: `Z5` | `CAM-05`: `Z6, Z7`.
- `CameraWorker.snapshot()` merges live `camera_stream_manager.status()` (`camera_stream_status`, `frame_age_ms`, `reconnect_count`, `consecutive_read_failures`, `camera_fps`, `last_frame_at`, `sequence`) so slow AI inference never masks healthy camera streams.
- `StreamImg.jsx` uses jittered exponential backoff (`1s → 8s + 0..250ms`) on both `/api/global-live/cameras/<id>/stream` and `/api/cameras/<id>/stream`.

## 9. False Detection & Missed Detection Risks
- **False detections:** Mitigated by 3-observation class stability, `ENTRY_MIN_CONFIDENCE = 0.80` for new Z1 baskets, polygon `enter_fraction = 0.80`, and `enter_confirm_s = 2.0`.
- **Missed detections:** Risk increases when CPU inference FPS drops below ~1 FPS (fast hoist moves between frames) or during occlusion/glare/steam; `MAX_OBSERVATION_GAP = 3.0` helps tolerate slow frame spacing.
- **Note on 2-class model:** Current `best.pt` has no `crane_hook` class; if a crane hook strongly resembles a basket, only confidence/polygon/stability rules suppress false positives.

## 10. Duplicate or Unused Detection Implementations
- Single centralized `Detector` and `ByteTrackSession` in `backend/app/detection/detector.py` — no duplicate YOLO loader.
- Two consumers (`global_live_runtime.py` for 5-camera Global LIVE and `pipeline.py` for Video Analysis) have distinct persistence sinks (`GlobalLivePersistence` vs. `DbSink`) by design.
- Legacy `zone_configs` (Video Analysis) coexists with `global_live_zone_configs` (Global LIVE) — intentional separation.

## 11. Missing Dependencies & Potential Bugs
- **Video Analysis frame accounting (`backend/app/detection/pipeline.py`):** `decoded_frames` / `skipped_frames` fields exist in `__init__` and `frame_accounting()`, but post-Git-discard the per-frame increment lines inside `_run()` should be re-added.
- **HTTP/1.1 browser limit:** 5 persistent MJPEG streams consume 5 of 6 browser connections per origin; opening two monitoring tabs simultaneously saturates connections.
- **CPU inference throughput:** Optional `use_round_robin_scheduler` flag exists in `config.py` (default `False` — FIFO active) for future benchmarking.
- **`backend/.env` blocker:** `AUTH_SECRET_KEY` is still a placeholder string; must be replaced before production startup.

## 12. Files Recommended for Next-Phase Improvement
1. `backend/app/detection/pipeline.py` — restore `decoded_frames += 1` / `skipped_frames += 1` increments inside `_run()`.
2. `backend/tests/test_detector_3class.py` — optionally rename to `test_detector_2class.py` once command references are updated.
3. `backend/app/services/global_live_runtime.py` — expose separate `ai_skipped_frames` vs. `stream_dropped_frames` fields for complete telemetry clarity.
4. `frontend/src/components/GlobalLiveDashboard.jsx` — keep monitoring in a single tab (or adopt HTTP/2 / snapshot relay) to avoid exhausting 6 HTTP/1.1 browser connections.
