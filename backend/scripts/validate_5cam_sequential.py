"""RCPL 5-Camera Strict Sequential Recorded-Video Validation Script.

Runs the REAL production detection & Method 2 pipeline strictly one camera at a time:
  CAM-01 -> CAM-02 -> CAM-03 -> CAM-04 -> CAM-05

Safety guarantees:
  - Uses an isolated SQLite DB under validation_output/rcpl_validation.db.
  - Opens backend/data/RCPL_FULL.db strictly READ-ONLY (mode=ro) ONLY to copy saved zone polygons.
  - NEVER modifies RCPL_FULL.db, camera credentials, water monitoring, or running Uvicorn/CCTV.
  - Generates ZERO fake detections, events, or permanent IDs.
"""
from __future__ import annotations

import csv
import json
import os
import sqlite3
import sys
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path

import cv2
import numpy as np

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

PROJECT_ROOT = BACKEND_DIR.parent
OUT_ROOT = PROJECT_ROOT / "validation_output"
PROD_DB_PATH = BACKEND_DIR / "data" / "RCPL_FULL.db"
VAL_DB_PATH = OUT_ROOT / "rcpl_validation.db"

VIDEO_ORDER: list[tuple[str, str]] = [
    ("CAM-01", r"C:\Users\pc\AppData\Local\Temp\a4e4e768-f2c2-4f7c-83fe-e15a2ccdb5ff_session_20261230_102904.zip.5ff\session_20261230_102904\CAM-01.mp4"),
    ("CAM-02", r"C:\Users\pc\AppData\Local\Temp\26e116b7-21c1-4fda-8c1d-d8f422940996_session_20261230_102904.zip.996\session_20261230_102904\CAM-02.mp4"),
    ("CAM-03", r"C:\Users\pc\AppData\Local\Temp\6da854cc-6edf-4e0f-93e4-aab25198b8bb_session_20261230_102904.zip.8bb\session_20261230_102904\CAM-03.mp4"),
    ("CAM-04", r"C:\Users\pc\AppData\Local\Temp\79a6c6a8-89eb-4afb-bb18-d7cc671e2c56_session_20261230_102904.zip.c56\session_20261230_102904\CAM-04.mp4"),
    ("CAM-05", r"C:\Users\pc\AppData\Local\Temp\542869a7-4c07-4acd-9c54-e4745580a9f8_session_20261230_102904.zip.9f8\session_20261230_102904\CAM-05.mp4"),
]

# Keep isolated timeline clearly labeled as playback time (not factory clock time)
PLAYBACK_START_UTC = datetime(2026, 12, 30, 10, 29, 4)


def validate_inputs() -> list[dict]:
    meta_list = []
    missing = []
    for cam_id, raw_path in VIDEO_ORDER:
        p = Path(raw_path)
        if not p.is_file():
            missing.append((cam_id, raw_path, "FILE_NOT_FOUND"))
            continue
        cap = cv2.VideoCapture(str(p))
        if not cap.isOpened():
            missing.append((cam_id, raw_path, "CANNOT_OPEN_VIDEO"))
            continue
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        nframes = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        ok_first, _ = cap.read()
        cap.release()
        if not ok_first or w <= 0 or h <= 0:
            missing.append((cam_id, raw_path, "CORRUPTED_OR_UNREADABLE_FIRST_FRAME"))
            continue
        duration_s = round(nframes / fps, 2) if fps > 0 else None
        meta_list.append({
            "camera_id": cam_id,
            "path": str(p),
            "size_bytes": p.stat().st_size,
            "width": w,
            "height": h,
            "fps": round(fps, 3),
            "frame_count": nframes,
            "duration_s": duration_s,
            "valid": True,
        })
    if missing:
        print("INPUT VALIDATION FAILED:")
        for cam_id, path, reason in missing:
            print(f"  {cam_id}: {reason} -> {path}")
        raise SystemExit(2)
    return meta_list


def load_zone_configs_readonly() -> dict[str, list[dict]]:
    """Read active Global LIVE zone polygons strictly read-only from RCPL_FULL.db."""
    zones_by_cam: dict[str, list[dict]] = {cam: [] for cam, _ in VIDEO_ORDER}
    if not PROD_DB_PATH.is_file():
        return zones_by_cam
    uri = f"file:{PROD_DB_PATH.as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT camera_id, zone_id, name, process, seq, color, points, frame_width, frame_height, version "
            "FROM global_live_zone_configs WHERE is_active = 1 ORDER BY camera_id, seq"
        ).fetchall()
        for r in rows:
            d = dict(r)
            if isinstance(d["points"], str):
                d["points"] = json.loads(d["points"])
            zones_by_cam.setdefault(d["camera_id"], []).append(d)
    finally:
        conn.close()
    return zones_by_cam


def _fmt_eta(seconds: float | None) -> str:
    if seconds is None or seconds < 0:
        return "—"
    total = int(round(seconds))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}h {m:02d}m {s:02d}s"
    return f"{m}m {s:02d}s"


def draw_annotations(frame: np.ndarray, cam_id: str, frame_idx: int, zone_set, detections: list[dict],
                     events: list[dict]) -> np.ndarray:
    """Annotate frame in-place (caller already finished detection & signature extraction)."""
    out = frame
    h, w = out.shape[:2]
    # Draw configured zone polygons
    for z in zone_set.zones:
        poly = z.poly_for(w, h).astype(np.int32)
        cv2.polylines(out, [poly], True, (255, 180, 0), 2)
        cx, cy = z.centroid(w, h)
        cv2.putText(out, z.zone_id, (int(cx) - 12, int(cy)), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 220, 100), 2)

    # Draw actual detections
    for det in detections:
        x1, y1, x2, y2 = [int(round(v)) for v in det["bbox"]]
        id_status = det.get("identity_status") or "UNCONFIRMED"
        color = (0, 220, 0) if id_status == "CONFIRMED" else (0, 140, 255) if id_status == "UNCONFIRMED" else (0, 0, 230)
        cv2.rectangle(out, (x1, y1), (x2, y2), color, 2)
        label_parts = [f"T{det['tracker_id']}", det.get("class_name", ""), f"{det['confidence']:.2f}"]
        if det.get("zone_id"):
            label_parts.append(det["zone_id"])
        if det.get("basket_id"):
            label_parts.append(f"{det.get('batch_id') or 'PENDING'}/{det['basket_id']}")
        else:
            label_parts.append(id_status)
        label = " | ".join(label_parts)
        ty = max(20, y1 - 6)
        cv2.putText(out, label, (x1, ty), cv2.FONT_HERSHEY_SIMPLEX, 0.48, (255, 255, 255), 2)
        cv2.putText(out, label, (x1, ty), cv2.FONT_HERSHEY_SIMPLEX, 0.48, color, 1)

    header = f"{cam_id} | Frame {frame_idx} | Dets: {len(detections)}"
    if events:
        header += " | Events: " + ",".join(str(e.get("event")) for e in events[:3])
    cv2.rectangle(out, (0, 0), (w, 28), (20, 20, 20), -1)
    cv2.putText(out, header, (8, 19), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 1)
    return out


def main() -> None:
    print("=== STAGE 1: VALIDATING ALL 5 INPUT VIDEOS ===")
    inputs = validate_inputs()
    for m in inputs:
        print(f"  OK {m['camera_id']}: {m['width']}x{m['height']} @ {m['fps']}fps, {m['frame_count']} frames, {m['duration_s']}s")

    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    if VAL_DB_PATH.exists():
        VAL_DB_PATH.unlink()

    os.environ["DATABASE_URL"] = f"sqlite:///{VAL_DB_PATH.as_posix()}"
    os.environ["ALLOW_CREATE_DB"] = "true"

    from app.core.config import get_settings
    from app.database.global_live_models import (
        GlobalBasket,
        GlobalBasketEvent,
        GlobalIdentityReview,
        GlobalLiveBatch,
        GlobalLiveBatchMembership,
        GlobalZoneVisit,
    )
    from app.database.method2_models import (
        Method2ExceptionEvent,
        Method2ExpectedRoute,
        Method2Z1PendingBasket,
        Method2ZoneQueueItem,
    )
    from app.database.session import init_db, session_scope
    from app.detection.detector import ByteTrackSession, Detector, EXPECTED_CLASSES, get_model, runtime_device_info
    from app.services.global_live_coordinator import GlobalLiveCoordinator
    from app.services.global_live_runtime import CLASS_STATE_TTL_SECONDS, _stable_class
    from app.api.global_live_runtime import _main_live_records
    from app.tracking.association import appearance_signature
    from app.zones.geometry import Zone, ZoneSet

    settings = get_settings()
    init_db(f"sqlite:///{VAL_DB_PATH.as_posix()}")
    get_model()
    dev_info = runtime_device_info()
    print(
        f"Inference device: {dev_info['selected_device']} "
        f"(cuda_available={dev_info['cuda_available']}, gpu={dev_info.get('gpu_name') or 'none'})",
        flush=True,
    )
    zones_by_cam = load_zone_configs_readonly()
    coord = GlobalLiveCoordinator()
    detector = Detector()

    all_cam_summaries = []
    timeline_cursor = PLAYBACK_START_UTC

    for meta in inputs:
        cam_id = meta["camera_id"]
        cam_dir = OUT_ROOT / cam_id
        cam_dir.mkdir(parents=True, exist_ok=True)
        out_mp4 = cam_dir / f"{cam_id}_processed.mp4"
        out_csv = cam_dir / f"{cam_id}_events.csv"
        out_json = cam_dir / f"{cam_id}_summary.json"

        print(f"\n=== SEQUENTIAL PROCESSING: {cam_id} ({meta['path']}) ===", flush=True)
        zone_rows = zones_by_cam.get(cam_id, [])
        zone_objs = [
            Zone(r["zone_id"], r["name"], r["process"], r["seq"], r["color"],
                 r["points"], r["frame_width"], r["frame_height"])
            for r in zone_rows if len(r.get("points", [])) >= 3
        ]
        zone_set = ZoneSet(zone_objs)
        zone_versions = {r["zone_id"]: int(r.get("version", 1)) for r in zone_rows}

        fps = meta["fps"] if meta["fps"] > 0 else 5.0
        tracker = ByteTrackSession(fps)
        tracker_session = str(uuid.uuid4())
        class_states: dict = {}
        prev_zone_by_track: dict[int, str] = {}

        cap = cv2.VideoCapture(meta["path"])
        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        writer = cv2.VideoWriter(str(out_mp4), fourcc, fps, (meta["width"], meta["height"]))

        decoded_frames = 0
        processed_frames = 0
        output_frames = 0
        failed_frames: list[dict] = []
        raw_detections_count = 0
        unique_tracks: set[int] = set()
        cam_events: list[dict] = []

        # Timestamp & profiling trackers
        prev_pos_ms: float | None = None
        missing_ts_count = 0
        dup_ts_count = 0
        ts_deltas: list[float] = []
        t_cam_start = time.perf_counter()
        t_decode = t_infer = t_track = t_coord = t_write = 0.0
        total_expected = meta["frame_count"] or 0
        last_media_s = 0.0

        while True:
            t0 = time.perf_counter()
            ok, frame = cap.read()
            t1 = time.perf_counter()
            if not ok or frame is None:
                break
            t_decode += (t1 - t0)
            frame_idx = decoded_frames
            decoded_frames += 1

            # Preserve exact source media timestamp (ms) when available and strictly increasing
            pos_ms = float(cap.get(cv2.CAP_PROP_POS_MSEC) or 0.0)
            fallback_s = frame_idx / fps
            if frame_idx > 0 and pos_ms <= 0.0:
                missing_ts_count += 1
                media_s = fallback_s
            elif prev_pos_ms is not None and pos_ms <= prev_pos_ms:
                dup_ts_count += 1
                media_s = max(last_media_s + (1.0 / fps), fallback_s)
            else:
                if prev_pos_ms is not None:
                    ts_deltas.append(pos_ms - prev_pos_ms)
                prev_pos_ms = pos_ms
                media_s = pos_ms / 1000.0
            last_media_s = media_s
            sim_dt = timeline_cursor + timedelta(seconds=media_s)

            try:
                ti0 = time.perf_counter()
                boxes = detector.detect(frame, settings.conf_threshold, settings.iou_threshold)
                ti1 = time.perf_counter()
                tracked = tracker.update(boxes, frame)
                ti2 = time.perf_counter()
                t_infer += (ti1 - ti0)
                t_track += (ti2 - ti1)

                h, w = frame.shape[:2]
                class_states = {
                    tid: val for tid, val in class_states.items()
                    if media_s - val[3] <= CLASS_STATE_TTL_SECONDS
                }

                detections = []
                for item in tracked:
                    unique_tracks.add(int(item["track_id"]))
                    stable_cid = _stable_class(class_states, item["track_id"], item["cls"], media_s)
                    if stable_cid is None:
                        continue
                    label = EXPECTED_CLASSES.get(stable_cid)
                    if label not in {"loaded_basket", "unloaded_basket"}:
                        continue
                    bbox = [float(v) for v in item["bbox"]]
                    if float(item["conf"]) < settings.conf_threshold:
                        continue
                    zone_id, frac = zone_set.best_zone(bbox, w, h)
                    prev_z = prev_zone_by_track.get(item["track_id"])
                    if prev_z and prev_z in zone_set.by_id:
                        if zone_set.by_id[prev_z].fraction_inside(bbox, w, h) > settings.exit_fraction:
                            assigned_zone = prev_z
                        else:
                            assigned_zone = zone_id if frac >= settings.enter_fraction else None
                    else:
                        assigned_zone = zone_id if frac >= settings.enter_fraction else None
                    if assigned_zone:
                        prev_zone_by_track[item["track_id"]] = assigned_zone
                    else:
                        prev_zone_by_track.pop(item["track_id"], None)

                    sig = appearance_signature(frame, bbox)
                    detections.append({
                        "camera_id": cam_id,
                        "tracker_session": tracker_session,
                        "tracker_id": int(item["track_id"]),
                        "class_name": label,
                        "class_id": stable_cid,
                        "confidence": float(item["conf"]),
                        "bbox": bbox,
                        "zone_id": assigned_zone,
                        "zone_config_version": zone_versions.get(assigned_zone) if assigned_zone else None,
                        "timestamp": sim_dt.isoformat(timespec="milliseconds") + "Z",
                        "_identity_signature": sig.tolist() if sig is not None else None,
                    })

                raw_detections_count += len(detections)
                tc0 = time.perf_counter()
                events = coord.observe_frame(cam_id, detections)
                tc1 = time.perf_counter()
                t_coord += (tc1 - tc0)
                for ev in events:
                    cam_events.append(ev)

                tw0 = time.perf_counter()
                draw_annotations(frame, cam_id, frame_idx, zone_set, detections, events)
                writer.write(frame)
                t_write += (time.perf_counter() - tw0)
                processed_frames += 1
                output_frames += 1
            except Exception as exc:
                failed_frames.append({"frame_idx": frame_idx, "error": f"{type(exc).__name__}: {exc}"})

            if processed_frames % 100 == 0 or (total_expected and decoded_frames == total_expected):
                elapsed = time.perf_counter() - t_cam_start
                proc_fps = processed_frames / elapsed if elapsed > 0 else 0.0
                avg_inf_ms = (t_infer / processed_frames) * 1000.0 if processed_frames else 0.0
                pct = (decoded_frames / total_expected * 100.0) if total_expected else 0.0
                eta_s = ((total_expected - decoded_frames) / proc_fps) if (total_expected and proc_fps > 0) else None
                print(
                    f"{cam_id} | {decoded_frames}/{total_expected or '?'} | {pct:5.2f}% | "
                    f"Source: {fps:.2f} FPS | Processing: {proc_fps:.2f} FPS | "
                    f"Avg Infer: {avg_inf_ms:.1f} ms | ETA: {_fmt_eta(eta_s)} | Dets: {raw_detections_count}",
                    flush=True,
                )

        cap.release()
        writer.release()
        total_cam_s = time.perf_counter() - t_cam_start

        # Verify output video FPS, frame count, and duration
        out_cap = cv2.VideoCapture(str(out_mp4))
        out_fps_actual = round(float(out_cap.get(cv2.CAP_PROP_FPS) or 0.0), 3)
        out_frames_actual = int(out_cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        out_cap.release()
        out_duration_s = round(out_frames_actual / out_fps_actual, 2) if out_fps_actual > 0 else None

        is_vfr = False
        if len(ts_deltas) > 10:
            expected_ms = 1000.0 / fps
            is_vfr = any(abs(d - expected_ms) > max(5.0, expected_ms * 0.15) for d in ts_deltas)

        # Advance timeline cleanly between cameras (source duration + 5s handoff window)
        timeline_cursor = timeline_cursor + timedelta(seconds=last_media_s + 5.0)

        with out_csv.open("w", newline="", encoding="utf-8") as f:
            cols = ["event", "camera_id", "zone_id", "batch_id", "basket_id", "from_zone", "to_zone", "timestamp"]
            w_csv = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
            w_csv.writeheader()
            for ev in cam_events:
                w_csv.writerow(ev)

        denom = max(1, processed_frames)
        summary = {
            **meta,
            "is_vfr": is_vfr,
            "missing_timestamps": missing_ts_count,
            "duplicate_timestamps": dup_ts_count,
            "decoded_frames": decoded_frames,
            "processed_frames": processed_frames,
            "output_frames": output_frames,
            "output_frames_verified": out_frames_actual,
            "output_fps_verified": out_fps_actual,
            "output_duration_s": out_duration_s,
            "frame_count_match": (decoded_frames == processed_frames == output_frames == out_frames_actual),
            "failed_frames": failed_frames[:50],
            "failed_frame_count": len(failed_frames),
            "total_processing_time_s": round(total_cam_s, 2),
            "processing_fps": round(processed_frames / total_cam_s, 2) if total_cam_s > 0 else 0.0,
            "stage_avg_ms": {
                "decode": round((t_decode / denom) * 1000.0, 2),
                "inference": round((t_infer / denom) * 1000.0, 2),
                "tracking": round((t_track / denom) * 1000.0, 2),
                "coordinator": round((t_coord / denom) * 1000.0, 2),
                "annotate_write": round((t_write / denom) * 1000.0, 2),
            },
            "stable_detections": raw_detections_count,
            "unique_track_ids": sorted(unique_tracks),
            "unique_track_count": len(unique_tracks),
            "events_emitted": len(cam_events),
            "zones_configured": [z.zone_id for z in zone_set.zones],
            "output_mp4": str(out_mp4),
            "output_events_csv": str(out_csv),
            "timeline_note": "Source media timestamps anchored to playback-relative UTC start (not wall-clock processing time).",
        }
        out_json.write_text(json.dumps(summary, indent=2), encoding="utf-8")
        all_cam_summaries.append(summary)
        print(
            f"  DONE {cam_id}: decoded={decoded_frames} proc={processed_frames} out={out_frames_actual} "
            f"(match={summary['frame_count_match']}) | src_fps={fps:.2f} out_fps={out_fps_actual:.2f} "
            f"proc_fps={summary['processing_fps']:.2f} | src_dur={meta['duration_s']}s out_dur={out_duration_s}s "
            f"| total={total_cam_s:.1f}s | stages_ms={summary['stage_avg_ms']}",
            flush=True,
        )

    # Final global report from isolated validation DB
    with session_scope() as db:
        live_rows = _main_live_records(db)
        public_cols = [
            "Batch ID", "Basket ID", "Camera", "Current Zone", "Entry Time",
            "Exit Time", "Actual Time / Duration", "Duration Limit",
            "Process Status", "Tracking Status",
        ]
        csv_path = OUT_ROOT / "FINAL_GLOBAL_REPORT.csv"
        with csv_path.open("w", newline="", encoding="utf-8") as f:
            w_csv = csv.DictWriter(f, fieldnames=public_cols, extrasaction="ignore")
            w_csv.writeheader()
            for r in live_rows:
                w_csv.writerow(r)

        global_summary = {
            "generated_at": datetime.utcnow().isoformat() + "Z",
            "validation_db": str(VAL_DB_PATH),
            "production_db_touched": False,
            "timeline_note": "Playback-relative UTC timeline (not factory wall-clock time).",
            "cameras": all_cam_summaries,
            "totals": {
                "global_live_batches": db.query(GlobalLiveBatch).count(),
                "global_baskets": db.query(GlobalBasket).count(),
                "global_live_batch_memberships": db.query(GlobalLiveBatchMembership).count(),
                "global_zone_visits": db.query(GlobalZoneVisit).count(),
                "global_basket_events": db.query(GlobalBasketEvent).count(),
                "global_identity_reviews_pending": db.query(GlobalIdentityReview).filter_by(status="PENDING").count(),
                "method2_z1_pending_baskets": db.query(Method2Z1PendingBasket).count(),
                "method2_expected_routes": db.query(Method2ExpectedRoute).count(),
                "method2_zone_queue_items": db.query(Method2ZoneQueueItem).count(),
                "method2_open_exceptions": db.query(Method2ExceptionEvent).filter_by(status="OPEN").count(),
            },
            "global_live_records_count": len(live_rows),
        }
        (OUT_ROOT / "FINAL_GLOBAL_SUMMARY.json").write_text(json.dumps(global_summary, indent=2), encoding="utf-8")

    # Simple PDF report
    try:
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
        from reportlab.lib import colors

        pdf_path = OUT_ROOT / "FINAL_GLOBAL_REPORT.pdf"
        doc = SimpleDocTemplate(str(pdf_path), pagesize=landscape(A4))
        st = getSampleStyleSheet()
        story = [
            Paragraph("RCPL 5-Camera Sequential Video Validation Report", st["Title"]),
            Paragraph("Isolated Validation DB — Production RCPL_FULL.db Untouched", st["Normal"]),
            Spacer(1, 10),
            Table(
                [["Camera", "Src FPS", "Proc FPS", "Src Frames", "Proc Frames", "Out Frames", "Out FPS", "Src Dur (s)", "Out Dur (s)", "Time (s)"]]
                + [[c["camera_id"], c["fps"], c["processing_fps"], c["frame_count"],
                    c["processed_frames"], c["output_frames_verified"], c["output_fps_verified"],
                    c["duration_s"], c["output_duration_s"], c["total_processing_time_s"]]
                   for c in all_cam_summaries],
                style=TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                                  ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey)]),
            ),
            Spacer(1, 10),
            Paragraph(f"Totals: {json.dumps(global_summary['totals'])}", st["Normal"]),
        ]
        doc.build(story)
        print(f"\nPDF written: {pdf_path}")
    except Exception as exc:
        print(f"PDF generation skipped: {exc}")

    print(f"CSV written: {OUT_ROOT / 'FINAL_GLOBAL_REPORT.csv'}")
    print(f"JSON written: {OUT_ROOT / 'FINAL_GLOBAL_SUMMARY.json'}")
    print("VALIDATION RUN COMPLETE (Production DB untouched).")


if __name__ == "__main__":
    main()
