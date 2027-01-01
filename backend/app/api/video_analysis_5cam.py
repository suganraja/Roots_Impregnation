"""Dedicated FastAPI router for isolated 5-Camera Recorded Video Analysis.

Prefix: /api/video-analysis-5cam
Never modifies Live Camera APIs, sessions, or production global_live_* records.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import logging
import os
from pathlib import Path
import shutil
import subprocess
import time
import uuid

logger = logging.getLogger(__name__)

MAX_VIDEO_BYTES = 2 * 1024 * 1024 * 1024  # 2 GB strict limit per camera video

VIDEO_MIME_TYPES = {
    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
    ".avi": "video/x-msvideo",
    ".mkv": "video/x-matroska",
}

SESSION_CAMERA_ZONES = {
    "CAM-01": [
        {"zone_id": "Z1", "name": "VIP Tank", "process": "VIP Tank", "seq": 1, "color": "#EF4444"},
        {"zone_id": "Z2", "name": "Drain Tank 1", "process": "Drain Tank 1", "seq": 2, "color": "#F97316"},
    ],
    "CAM-02": [
        {"zone_id": "Z3", "name": "Drain Tank 2", "process": "Drain Tank 2", "seq": 3, "color": "#EAB308"},
    ],
    "CAM-03": [
        {"zone_id": "Z4", "name": "Cold Water Washing 1", "process": "Cold Water Washing 1", "seq": 4, "color": "#22C55E"},
    ],
    "CAM-04": [
        {"zone_id": "Z5", "name": "Hot Water Washing 1", "process": "Hot Water Washing 1", "seq": 5, "color": "#3B82F6"},
    ],
    "CAM-05": [
        {"zone_id": "Z6", "name": "Cold Water Washing 2", "process": "Cold Water Washing 2", "seq": 6, "color": "#A855F7"},
        {"zone_id": "Z7", "name": "Hot Water Washing 2", "process": "Hot Water Washing 2", "seq": 7, "color": "#EC4899"},
    ],
}

_BROWSER_SAFE_CODECS = {"h264", "avc1", "avc3", "x264", "vp80", "vp90", "av01"}

import cv2
from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm.attributes import flag_modified

from .auth import get_current_user, require_roles
from ..core.config import BACKEND_DIR, get_settings
from ..core.time_utils import utc_now
from ..database.session import session_scope
from ..database.video_analysis_models import (
    FiveCamVideoBasket,
    FiveCamVideoDetection,
    FiveCamVideoEvent,
    FiveCamVideoSession,
    FiveCamVideoUpload,
    FiveCamVideoVisit,
)
from ..services.video_analysis_5cam_engine import (
    FIVE_CAM_IDS,
    REPORT_COLUMNS_10,
    va5_registry,
)
from ..services.va5_playback_service import (
    MJPEG_MEDIA_TYPE,
    PlaybackDecodeError,
    va5_playback_service,
)
from ..services.zone_config_service import get_camera_with_zones
from ..zones.store import ZONE_DEFINITIONS

ALLOWED_EXTS = {".mp4", ".avi", ".mov", ".mkv"}

router = APIRouter(
    prefix="/api/video-analysis-5cam",
    tags=["video-analysis-5cam"],
    dependencies=[Depends(get_current_user)],
)


class CreateSessionBody(BaseModel):
    name: str = Field(default="5-Camera Video Analysis", max_length=120)
    frame_stride: int = Field(default=3, ge=1, le=30)
    conf_threshold: float = Field(default=0.35, ge=0.05, le=0.95)
    iou_threshold: float = Field(default=0.50, ge=0.10, le=0.95)
    start_time_s: float = Field(default=0.0, ge=0.0, le=86400.0)
    end_time_s: float | None = Field(default=None, gt=0.0, le=86400.0)


class UpdateSessionBody(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    frame_stride: int | None = Field(default=None, ge=1, le=30)
    conf_threshold: float | None = Field(default=None, ge=0.05, le=0.95)
    iou_threshold: float | None = Field(default=None, ge=0.10, le=0.95)
    start_time_s: float | None = Field(default=None, ge=0.0, le=86400.0)
    end_time_s: float | None = Field(default=None, gt=0.0, le=86400.0)


class ArchiveSessionBody(BaseModel):
    archived: bool = True


class OffsetBody(BaseModel):
    start_offset_s: float = Field(default=0.0, ge=-86400.0, le=86400.0)


def _check_disk_space(target_dir: Path, required_bytes: int) -> None:
    try:
        usage = shutil.disk_usage(str(target_dir))
        # Leave at least 512 MB safety headroom
        if usage.free < required_bytes + (512 * 1024 * 1024):
            raise HTTPException(
                status_code=507,
                detail="Insufficient disk space for this upload (requires file size + 512 MB headroom).",
            )
    except HTTPException:
        raise
    except OSError:
        pass


def _va5_upload_dir(session_id: str) -> Path:
    d = Path(get_settings().data_dir).resolve() / "va5_uploads" / session_id
    d.mkdir(parents=True, exist_ok=True)
    return d


def _fourcc_str(code: int) -> str:
    try:
        raw = "".join(chr((int(code) >> (8 * i)) & 0xFF) for i in range(4))
        return raw.strip().lower()
    except Exception:
        return "unknown"


def _probe_with_ffprobe(path: Path) -> dict | None:
    """Return exact codec/pix_fmt/resolution metadata via ffprobe when installed."""
    ffprobe_bin = shutil.which("ffprobe")
    if not ffprobe_bin:
        return None
    try:
        cmd = [
            ffprobe_bin, "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=codec_name,pix_fmt,profile,width,height,r_frame_rate,duration",
            "-of", "json", str(path),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
        if res.returncode != 0 or not res.stdout.strip():
            return None
        payload = json.loads(res.stdout)
        streams = payload.get("streams") or []
        if not streams:
            return None
        st = streams[0]
        return {
            "codec": str(st.get("codec_name") or "unknown").lower(),
            "pix_fmt": str(st.get("pix_fmt") or "unknown").lower(),
            "profile": st.get("profile"),
            "width": int(st.get("width") or 0),
            "height": int(st.get("height") or 0),
            "duration_s": round(float(st.get("duration") or 0.0), 2),
        }
    except Exception:
        return None


def _ensure_poster_and_proxy(path: Path, session_id: str, camera_id: str, codec: str, pix_fmt: str | None = None) -> dict:
    """Save first-frame JPEG poster and build a verified H.264/yuv420p/faststart preview proxy when needed."""
    up_dir = _va5_upload_dir(session_id)
    poster_path = up_dir / f"{camera_id}_poster.jpg"
    proxy_path = up_dir / f"{camera_id}_preview.mp4"
    tmp_proxy_path = up_dir / f"{camera_id}_preview.tmp.mp4"

    ffprobe_meta = _probe_with_ffprobe(path)
    if ffprobe_meta:
        codec = ffprobe_meta.get("codec") or codec
        pix_fmt = ffprobe_meta.get("pix_fmt") or pix_fmt

    poster_ok = False
    cap = cv2.VideoCapture(str(path))
    if cap.isOpened():
        try:
            ok, frame = cap.read()
            if ok and frame is not None and frame.size > 0:
                encoded_ok, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
                if encoded_ok:
                    poster_path.write_bytes(buf.tobytes())
                    poster_ok = True
        finally:
            cap.release()

    ext = path.suffix.lower()
    pix_ok = (pix_fmt is None) or (pix_fmt in {"yuv420p", "yuvj420p", "unknown"})
    browser_playable = (ext in {".mp4", ".mov"}) and (codec in _BROWSER_SAFE_CODECS) and pix_ok
    has_proxy = False
    proxy_error: str | None = None
    ffmpeg_bin = shutil.which("ffmpeg")
    ffprobe_available = shutil.which("ffprobe") is not None

    if not browser_playable:
        if not ffmpeg_bin:
            proxy_error = (
                f"FFmpeg is not installed on PATH; cannot transcode codec '{codec}' "
                f"(pix_fmt='{pix_fmt or 'unknown'}') into browser-playable H.264."
            )
            logger.warning("5-cam VA %s/%s: %s", session_id, camera_id, proxy_error)
        else:
            try:
                cmd = [
                    ffmpeg_bin, "-y", "-i", str(path),
                    "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "25",
                    "-pix_fmt", "yuv420p", "-profile:v", "main", "-level", "4.1",
                    "-movflags", "+faststart", "-an",
                    str(tmp_proxy_path),
                ]
                res = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
                if res.returncode != 0:
                    err_tail = (res.stderr or "").strip()[-400:]
                    proxy_error = f"FFmpeg transcode failed (exit {res.returncode}): {err_tail}"
                    logger.warning("5-cam VA %s/%s: %s", session_id, camera_id, proxy_error)
                    tmp_proxy_path.unlink(missing_ok=True)
                elif not tmp_proxy_path.is_file() or tmp_proxy_path.stat().st_size == 0:
                    proxy_error = "FFmpeg exited 0 but preview proxy file is empty."
                    tmp_proxy_path.unlink(missing_ok=True)
                else:
                    # Verify proxy decodes cleanly before promoting it
                    pcap = cv2.VideoCapture(str(tmp_proxy_path))
                    pok, pframe = (pcap.isOpened(), None)
                    if pok:
                        pok, pframe = pcap.read()
                    pcap.release()
                    if not pok or pframe is None or pframe.size == 0:
                        proxy_error = "Generated preview proxy failed first-frame decode verification."
                        tmp_proxy_path.unlink(missing_ok=True)
                    else:
                        tmp_proxy_path.replace(proxy_path)
                        has_proxy = True
                        browser_playable = True
                        p_probe = _probe_with_ffprobe(proxy_path)
                        if p_probe:
                            codec = f"{codec} -> {p_probe['codec']}"
                            pix_fmt = p_probe["pix_fmt"]
            except subprocess.TimeoutExpired:
                proxy_error = "FFmpeg preview transcoding timed out after 600 seconds."
                tmp_proxy_path.unlink(missing_ok=True)
                logger.warning("5-cam VA %s/%s: %s", session_id, camera_id, proxy_error)
            except Exception as exc:
                proxy_error = f"Preview proxy generation error: {exc}"
                tmp_proxy_path.unlink(missing_ok=True)
                logger.exception("5-cam VA %s/%s proxy failed", session_id, camera_id)
    elif proxy_path.is_file():
        proxy_path.unlink(missing_ok=True)

    return {
        "codec": codec or "unknown",
        "pix_fmt": pix_fmt or "unknown",
        "poster_ok": poster_ok,
        "has_preview_proxy": has_proxy,
        "browser_playable": browser_playable,
        "proxy_error": proxy_error,
        "ffmpeg_available": ffmpeg_bin is not None,
        "ffprobe_available": ffprobe_available,
    }


def _probe_video(path: Path) -> dict:
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise HTTPException(status_code=400, detail="Uploaded file could not be opened as a valid video.")
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        codec = _fourcc_str(cap.get(cv2.CAP_PROP_FOURCC))
        ok, first_frame = cap.read()
        if not ok or first_frame is None or first_frame.size == 0:
            raise HTTPException(status_code=400, detail="Uploaded video is corrupted or its first frame could not be decoded.")
        if width <= 0 or height <= 0:
            height, width = first_frame.shape[:2]
        duration_s = round(frames / fps, 2) if fps > 0 and frames > 0 else 0.0
        return {
            "fps": round(fps, 2),
            "total_frames": frames,
            "width": width,
            "height": height,
            "duration_s": duration_s,
            "codec": codec,
        }
    finally:
        cap.release()


def _serialize_upload(u: FiveCamVideoUpload, preview_meta: dict | None = None) -> dict:
    up_dir = _va5_upload_dir(u.session_id)
    poster_path = up_dir / f"{u.camera_id}_poster.jpg"
    proxy_path = up_dir / f"{u.camera_id}_preview.mp4"
    pm = preview_meta or {}
    has_proxy = proxy_path.is_file() and proxy_path.stat().st_size > 0
    proxy_ver = int(proxy_path.stat().st_mtime) if has_proxy else 0
    base_stream = f"/api/video-analysis-5cam/sessions/{u.session_id}/uploads/{u.camera_id}/stream"
    return {
        "id": u.id,
        "session_id": u.session_id,
        "camera_id": u.camera_id,
        "filename": u.filename,
        "size_bytes": u.size_bytes,
        "duration_s": u.duration_s,
        "width": u.width,
        "height": u.height,
        "fps": u.fps,
        "total_frames": u.total_frames,
        "start_offset_s": u.start_offset_s,
        "status": u.status,
        "frames_processed": u.frames_processed,
        "baskets_detected": u.baskets_detected,
        "loaded_count": u.loaded_count,
        "empty_count": u.empty_count,
        "error": u.error,
        "codec": pm.get("codec") or "unknown",
        "pix_fmt": pm.get("pix_fmt") or "unknown",
        "proxy_error": pm.get("proxy_error"),
        "ffmpeg_available": pm.get("ffmpeg_available"),
        "has_poster": poster_path.is_file(),
        "has_preview_proxy": has_proxy,
        "browser_playable": pm.get("browser_playable", True if has_proxy else (Path(u.filename or "").suffix.lower() in {".mp4", ".mov"})),
        "poster_url": f"/api/video-analysis-5cam/sessions/{u.session_id}/uploads/{u.camera_id}/poster",
        "stream_url": f"{base_stream}?v={proxy_ver}" if has_proxy else base_stream,
        "preview_url": f"{base_stream}?mode=preview&v={proxy_ver}" if has_proxy else base_stream,
        "uploaded_at": u.uploaded_at.isoformat() if u.uploaded_at else None,
    }


def _serialize_session(s: FiveCamVideoSession, uploads: list[FiveCamVideoUpload]) -> dict:
    summary = dict(s.summary or {})
    analysis_cfg = summary.get("analysis_config") or {}
    return {
        "id": s.id,
        "name": s.name,
        "status": s.status,
        "archived": bool(summary.get("archived", False)),
        "frame_stride": s.frame_stride,
        "conf_threshold": s.conf_threshold,
        "iou_threshold": s.iou_threshold,
        "start_time_s": float(analysis_cfg.get("start_time_s") or 0.0),
        "end_time_s": analysis_cfg.get("end_time_s"),
        "progress": round(float(s.progress or 0.0), 4),
        "error": s.error,
        "summary": summary,
        "created_by": s.created_by,
        "created_at": s.created_at.isoformat() if s.created_at else None,
        "started_at": s.started_at.isoformat() if s.started_at else None,
        "ended_at": s.ended_at.isoformat() if s.ended_at else None,
        "uploads": {
            u.camera_id: _serialize_upload(u, (summary.get("preview_meta") or {}).get(u.camera_id))
            for u in uploads
        },
    }


def _fmt_limit(limit_s: float | None) -> str:
    return "Not configured" if limit_s is None else f"{limit_s:g} s"


def _build_10col_rows(visits: list[FiveCamVideoVisit]) -> list[dict]:
    rows = []
    for v in visits:
        zname = ZONE_DEFINITIONS.get(v.zone_id, {}).get("name", v.zone_id)
        rows.append({
            "Batch ID": v.batch_id,
            "Basket ID": v.basket_id,
            "Camera": v.camera_id,
            "Current Zone": f"{v.zone_id} – {zname}",
            "Entry Time": v.entry_at.isoformat() if v.entry_at else None,
            "Exit Time": v.exit_at.isoformat() if v.exit_at else None,
            "Actual Time / Duration": v.duration_s,
            "Duration Limit": _fmt_limit(v.limit_s),
            "Process Status": v.process_status,
            "Tracking Status": v.tracking_status,
        })
    return rows


@router.get("/zones")
def all_five_camera_zones():
    """Read-only active zone polygons for CAM-01..05 (uses existing production config)."""
    out = {}
    for cid in FIVE_CAM_IDS:
        try:
            data = get_camera_with_zones(cid)
            out[cid] = [z for z in data.get("zones", []) if z.get("is_active") and len(z.get("points", [])) >= 3]
        except Exception:
            out[cid] = []
    return {"cameras": out}


@router.post("/sessions", dependencies=[Depends(require_roles("ADMIN", "SUPER_ADMIN"))])
def create_session(body: CreateSessionBody, user=Depends(get_current_user)):
    if body.end_time_s is not None and body.end_time_s <= body.start_time_s:
        raise HTTPException(status_code=400, detail="end_time_s must be greater than start_time_s")
    sid = f"VA5-{uuid.uuid4().hex[:10].upper()}"
    with session_scope() as db:
        sess = FiveCamVideoSession(
            id=sid,
            name=body.name.strip() or "5-Camera Video Analysis",
            status="DRAFT",
            frame_stride=body.frame_stride,
            conf_threshold=body.conf_threshold,
            iou_threshold=body.iou_threshold,
            summary={
                "archived": False,
                "analysis_config": {
                    "start_time_s": body.start_time_s,
                    "end_time_s": body.end_time_s,
                },
            },
            created_by=getattr(user, "username", None),
        )
        db.add(sess)
        db.flush()
        return _serialize_session(sess, [])


@router.get("/sessions")
def list_sessions(
    limit: int = Query(default=50, ge=1, le=200),
    q: str = Query(default="", max_length=120),
    status: str = Query(default="", max_length=32),
    include_archived: bool = Query(default=False),
    sort: str = Query(default="newest"),
):
    with session_scope() as db:
        order_col = FiveCamVideoSession.created_at.desc()
        if sort == "oldest":
            order_col = FiveCamVideoSession.created_at.asc()
        elif sort == "name":
            order_col = FiveCamVideoSession.name.asc()
        sessions = list(db.scalars(
            select(FiveCamVideoSession).order_by(order_col).limit(limit * 2)
        ))
        ql = q.strip().lower()
        st_filter = status.strip().upper()
        out = []
        for s in sessions:
            s_sum = s.summary or {}
            is_arch = bool(s_sum.get("archived", False))
            if not include_archived and is_arch:
                continue
            if st_filter and s.status.upper() != st_filter:
                continue
            if ql and ql not in s.id.lower() and ql not in (s.name or "").lower():
                continue
            ups = list(db.scalars(select(FiveCamVideoUpload).where(FiveCamVideoUpload.session_id == s.id)))
            out.append(_serialize_session(s, ups))
            if len(out) >= limit:
                break
        return {"items": out, "total": len(out)}


@router.put("/sessions/{session_id}", dependencies=[Depends(require_roles("ADMIN", "SUPER_ADMIN"))])
def update_session(session_id: str, body: UpdateSessionBody):
    with session_scope() as db:
        sess = db.get(FiveCamVideoSession, session_id)
        if sess is None:
            raise HTTPException(status_code=404, detail="Analysis session not found")
        if sess.status == "RUNNING":
            raise HTTPException(status_code=409, detail="Cannot edit session while analysis is running")
        if body.name is not None:
            sess.name = body.name.strip() or sess.name
        if body.frame_stride is not None:
            sess.frame_stride = body.frame_stride
        if body.conf_threshold is not None:
            sess.conf_threshold = body.conf_threshold
        if body.iou_threshold is not None:
            sess.iou_threshold = body.iou_threshold
        s_sum = dict(sess.summary or {})
        cfg = dict(s_sum.get("analysis_config") or {})
        if body.start_time_s is not None:
            cfg["start_time_s"] = body.start_time_s
        if body.end_time_s is not None:
            cfg["end_time_s"] = body.end_time_s
        if cfg.get("end_time_s") is not None and cfg["end_time_s"] <= float(cfg.get("start_time_s") or 0.0):
            raise HTTPException(status_code=400, detail="end_time_s must be greater than start_time_s")
        s_sum["analysis_config"] = cfg
        sess.summary = s_sum
        db.flush()
        ups = list(db.scalars(select(FiveCamVideoUpload).where(FiveCamVideoUpload.session_id == session_id)))
        return _serialize_session(sess, ups)


@router.post("/sessions/{session_id}/archive", dependencies=[Depends(require_roles("ADMIN", "SUPER_ADMIN"))])
def archive_session(session_id: str, body: ArchiveSessionBody):
    with session_scope() as db:
        sess = db.get(FiveCamVideoSession, session_id)
        if sess is None:
            raise HTTPException(status_code=404, detail="Analysis session not found")
        if sess.status == "RUNNING":
            raise HTTPException(status_code=409, detail="Cannot archive a running session")
        s_sum = dict(sess.summary or {})
        s_sum["archived"] = bool(body.archived)
        sess.summary = s_sum
        db.flush()
        ups = list(db.scalars(select(FiveCamVideoUpload).where(FiveCamVideoUpload.session_id == session_id)))
        return _serialize_session(sess, ups)


@router.post("/sessions/{session_id}/duplicate", dependencies=[Depends(require_roles("ADMIN", "SUPER_ADMIN"))])
def duplicate_session(session_id: str, user=Depends(get_current_user)):
    with session_scope() as db:
        src = db.get(FiveCamVideoSession, session_id)
        if src is None:
            raise HTTPException(status_code=404, detail="Analysis session not found")
        src_sum = dict(src.summary or {})
        new_id = f"VA5-{uuid.uuid4().hex[:10].upper()}"
        clone = FiveCamVideoSession(
            id=new_id,
            name=f"{src.name} (Copy)"[:120],
            status="DRAFT",
            frame_stride=src.frame_stride,
            conf_threshold=src.conf_threshold,
            iou_threshold=src.iou_threshold,
            summary={
                "archived": False,
                "analysis_config": dict(src_sum.get("analysis_config") or {}),
                "duplicated_from": src.id,
            },
            created_by=getattr(user, "username", None),
        )
        db.add(clone)
        db.flush()
        return _serialize_session(clone, [])


@router.get("/sessions/{session_id}")
def get_session(session_id: str):
    with session_scope() as db:
        sess = db.get(FiveCamVideoSession, session_id)
        if sess is None:
            raise HTTPException(status_code=404, detail="Analysis session not found")
        ups = list(db.scalars(select(FiveCamVideoUpload).where(FiveCamVideoUpload.session_id == session_id)))
        return _serialize_session(sess, ups)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


class CompleteChunkUploadBody(BaseModel):
    upload_id: str = Field(min_length=4, max_length=64)
    filename: str = Field(min_length=1, max_length=255)
    total_size: int = Field(gt=0)
    expected_sha256: str | None = None


@router.post("/sessions/{session_id}/uploads/{camera_id}/chunk", dependencies=[Depends(require_roles("ADMIN", "SUPER_ADMIN"))])
async def upload_chunk(
    session_id: str,
    camera_id: str,
    upload_id: str = Query(..., min_length=4, max_length=64),
    offset: int = Query(..., ge=0),
    total_size: int = Query(..., gt=0),
    file: UploadFile = File(...),
):
    cam = camera_id.upper()
    if cam not in FIVE_CAM_IDS:
        raise HTTPException(status_code=400, detail=f"camera_id must be one of {list(FIVE_CAM_IDS)}")
    if total_size > MAX_VIDEO_BYTES:
        raise HTTPException(status_code=413, detail="Video exceeds the maximum allowed size of 2 GB per camera.")
    if not all(ch.isalnum() or ch in ("-", "_") for ch in upload_id):
        raise HTTPException(status_code=400, detail="Invalid upload_id")

    with session_scope() as db:
        sess = db.get(FiveCamVideoSession, session_id)
        if sess is None:
            raise HTTPException(status_code=404, detail="Analysis session not found")
        if sess.status == "RUNNING":
            raise HTTPException(status_code=409, detail="Cannot upload while analysis is running")

    part_dir = _va5_upload_dir(session_id) / ".parts"
    part_dir.mkdir(parents=True, exist_ok=True)
    if offset == 0:
        _check_disk_space(part_dir, total_size)
    part_path = part_dir / f"{cam}_{upload_id}.part"
    current_size = part_path.stat().st_size if part_path.is_file() else 0
    if offset > current_size:
        raise HTTPException(status_code=409, detail=f"Chunk offset mismatch: expected {current_size}, got {offset}")

    mode = "r+b" if part_path.is_file() else "wb"
    written = 0
    with part_path.open(mode) as out:
        out.seek(offset)
        while chunk := await file.read(1024 * 1024):
            written += len(chunk)
            if offset + written > MAX_VIDEO_BYTES:
                raise HTTPException(status_code=413, detail="Video exceeds the maximum allowed size of 2 GB per camera.")
            out.write(chunk)
        out.flush()
        try:
            os.fsync(out.fileno())
        except OSError:
            pass
    new_size = max(current_size, offset + written)
    return {"upload_id": upload_id, "camera_id": cam, "received_bytes": new_size, "total_size": total_size}


@router.get("/sessions/{session_id}/uploads/{camera_id}/status")
def chunk_upload_status(
    session_id: str,
    camera_id: str,
    upload_id: str = Query(..., min_length=4, max_length=64),
):
    cam = camera_id.upper()
    if not all(ch.isalnum() or ch in ("-", "_") for ch in upload_id):
        raise HTTPException(status_code=400, detail="Invalid upload_id")
    part_path = _va5_upload_dir(session_id) / ".parts" / f"{cam}_{upload_id}.part"
    return {
        "upload_id": upload_id,
        "camera_id": cam,
        "received_bytes": part_path.stat().st_size if part_path.is_file() else 0,
    }


@router.delete("/sessions/{session_id}/uploads/{camera_id}/chunk", dependencies=[Depends(require_roles("ADMIN", "SUPER_ADMIN"))])
def cancel_chunk_upload(
    session_id: str,
    camera_id: str,
    upload_id: str = Query(..., min_length=4, max_length=64),
):
    cam = camera_id.upper()
    if not all(ch.isalnum() or ch in ("-", "_") for ch in upload_id):
        raise HTTPException(status_code=400, detail="Invalid upload_id")
    part_path = _va5_upload_dir(session_id) / ".parts" / f"{cam}_{upload_id}.part"
    removed = False
    if part_path.is_file():
        part_path.unlink(missing_ok=True)
        removed = True
    return {"cancelled": True, "removed_part": removed, "camera_id": cam, "upload_id": upload_id}


@router.get("/sessions/{session_id}/uploads/{camera_id}/validation")
def upload_validation_status(session_id: str, camera_id: str):
    cam = camera_id.upper()
    with session_scope() as db:
        sess = db.get(FiveCamVideoSession, session_id)
        if sess is None:
            raise HTTPException(status_code=404, detail="Analysis session not found")
        u = db.scalar(
            select(FiveCamVideoUpload).where(
                FiveCamVideoUpload.session_id == session_id,
                FiveCamVideoUpload.camera_id == cam,
            )
        )
        if u is None:
            return {"camera_id": cam, "uploaded": False, "valid": False, "issues": ["No video uploaded"]}
        issues = []
        if not Path(u.stored_path).is_file():
            issues.append("Stored video file is missing on disk")
        if u.size_bytes > MAX_VIDEO_BYTES:
            issues.append("File exceeds 2 GB limit")
        if u.duration_s <= 0 or u.width <= 0 or u.height <= 0:
            issues.append("Video metadata could not be verified")
        checksums = (sess.summary or {}).get("upload_checksums") or {}
        return {
            "camera_id": cam,
            "uploaded": True,
            "valid": len(issues) == 0,
            "issues": issues,
            "sha256": checksums.get(cam),
            "filename": u.filename,
            "size_bytes": u.size_bytes,
            "duration_s": u.duration_s,
            "width": u.width,
            "height": u.height,
            "fps": u.fps,
            "total_frames": u.total_frames,
        }


@router.post("/sessions/{session_id}/uploads/{camera_id}/complete", dependencies=[Depends(require_roles("ADMIN", "SUPER_ADMIN"))])
def complete_chunk_upload(session_id: str, camera_id: str, body: CompleteChunkUploadBody):
    cam = camera_id.upper()
    if cam not in FIVE_CAM_IDS:
        raise HTTPException(status_code=400, detail=f"camera_id must be one of {list(FIVE_CAM_IDS)}")
    if body.total_size > MAX_VIDEO_BYTES:
        raise HTTPException(status_code=413, detail="Video exceeds the maximum allowed size of 2 GB per camera.")
    ext = Path(body.filename).suffix.lower()
    if ext not in ALLOWED_EXTS:
        raise HTTPException(status_code=400, detail=f"Unsupported video format {ext!r}. Allowed: {sorted(ALLOWED_EXTS)}")
    if not all(ch.isalnum() or ch in ("-", "_") for ch in body.upload_id):
        raise HTTPException(status_code=400, detail="Invalid upload_id")

    part_path = _va5_upload_dir(session_id) / ".parts" / f"{cam}_{body.upload_id}.part"
    if not part_path.is_file():
        raise HTTPException(status_code=404, detail="Incomplete upload not found")
    size = part_path.stat().st_size
    if size != body.total_size:
        raise HTTPException(status_code=400, detail=f"Incomplete upload: received {size} of {body.total_size} bytes")

    sha256 = _sha256_file(part_path)
    if body.expected_sha256 and sha256.lower() != body.expected_sha256.lower():
        part_path.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="Uploaded video checksum mismatch")

    target_path = (_va5_upload_dir(session_id) / f"{cam}_{uuid.uuid4().hex[:8]}{ext}").resolve()
    part_path.replace(target_path)
    try:
        meta = _probe_video(target_path)
        preview_meta = _ensure_poster_and_proxy(target_path, session_id, cam, meta.get("codec", "unknown"))
    except Exception:
        target_path.unlink(missing_ok=True)
        raise

    if not target_path.is_file() or target_path.stat().st_size != body.total_size:
        raise HTTPException(
            status_code=500,
            detail="Permanent upload verification failed: final video file missing or size mismatch.",
        )

    with session_scope() as db:
        existing = db.scalar(
            select(FiveCamVideoUpload).where(
                FiveCamVideoUpload.session_id == session_id,
                FiveCamVideoUpload.camera_id == cam,
            )
        )
        old_path = existing.stored_path if existing else None
        if existing is None:
            existing = FiveCamVideoUpload(
                id=uuid.uuid4().hex[:12],
                session_id=session_id,
                camera_id=cam,
                filename=body.filename,
                stored_path=str(target_path),
            )
            db.add(existing)
        existing.filename = body.filename
        existing.stored_path = str(target_path)
        existing.size_bytes = size
        existing.duration_s = meta["duration_s"]
        existing.width = meta["width"]
        existing.height = meta["height"]
        existing.fps = meta["fps"]
        existing.total_frames = meta["total_frames"]
        existing.status = "READY"
        existing.frames_processed = 0
        existing.baskets_detected = 0
        existing.loaded_count = 0
        existing.empty_count = 0
        existing.error = None
        db.flush()
        sess = db.get(FiveCamVideoSession, session_id)
        duplicate_cameras: list[str] = []
        if sess is not None:
            s_sum = dict(sess.summary or {})
            checksums = dict(s_sum.get("upload_checksums") or {})
            duplicate_cameras = [c for c, h in checksums.items() if c != cam and h == sha256]
            checksums[cam] = sha256
            s_sum["upload_checksums"] = checksums
            pm_all = dict(s_sum.get("preview_meta") or {})
            pm_all[cam] = preview_meta
            s_sum["preview_meta"] = pm_all
            sess.summary = s_sum
        payload = _serialize_upload(existing, preview_meta)
        payload["sha256"] = sha256
        if duplicate_cameras:
            payload["duplicate_warning"] = f"Identical video checksum already uploaded for {', '.join(sorted(duplicate_cameras))}"

    if old_path and old_path != str(target_path):
        try:
            Path(old_path).unlink(missing_ok=True)
        except OSError:
            pass
    return payload


@router.delete("/sessions/{session_id}", dependencies=[Depends(require_roles("ADMIN", "SUPER_ADMIN"))])
def delete_session(session_id: str, confirm: bool = Query(default=False)):
    if not confirm:
        raise HTTPException(status_code=400, detail="Explicit confirmation (?confirm=true) is required to delete a session.")
    with session_scope() as db:
        sess = db.get(FiveCamVideoSession, session_id)
        if sess is None:
            raise HTTPException(status_code=404, detail="Analysis session not found")
        if sess.status == "RUNNING":
            raise HTTPException(status_code=409, detail="Cancel the running session before deleting it.")
        for model in (FiveCamVideoDetection, FiveCamVideoEvent, FiveCamVideoVisit, FiveCamVideoBasket, FiveCamVideoUpload):
            from sqlalchemy import delete as _sa_delete
            db.execute(_sa_delete(model).where(model.session_id == session_id))
        db.delete(sess)

    sess_dir = Path(get_settings().data_dir).resolve() / "va5_uploads" / session_id
    if sess_dir.is_dir():
        shutil.rmtree(sess_dir, ignore_errors=True)
    ev_dir = Path(get_settings().data_dir).resolve() / "va5_evidence" / session_id
    if ev_dir.is_dir():
        shutil.rmtree(ev_dir, ignore_errors=True)
    return {"deleted": True, "session_id": session_id}


@router.post("/sessions/{session_id}/uploads/{camera_id}", dependencies=[Depends(require_roles("ADMIN", "SUPER_ADMIN"))])
async def upload_camera_video(
    session_id: str,
    camera_id: str,
    file: UploadFile = File(...),
):
    cam = camera_id.upper()
    if cam not in FIVE_CAM_IDS:
        raise HTTPException(status_code=400, detail=f"camera_id must be one of {list(FIVE_CAM_IDS)}")
    ext = Path(file.filename or "").suffix.lower()
    if ext not in ALLOWED_EXTS:
        raise HTTPException(status_code=400, detail=f"Unsupported video format {ext!r}. Allowed: {sorted(ALLOWED_EXTS)}")

    with session_scope() as db:
        sess = db.get(FiveCamVideoSession, session_id)
        if sess is None:
            raise HTTPException(status_code=404, detail="Analysis session not found")
        if sess.status == "RUNNING":
            raise HTTPException(status_code=409, detail="Cannot replace video while analysis is running")

    max_bytes = MAX_VIDEO_BYTES
    target_dir = _va5_upload_dir(session_id)
    target_path = (target_dir / f"{cam}_{uuid.uuid4().hex[:8]}{ext}").resolve()
    size = 0
    try:
        with target_path.open("wb") as out:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > max_bytes:
                    raise HTTPException(status_code=413, detail="Video exceeds maximum allowed upload size")
                out.write(chunk)
            out.flush()
            try:
                os.fsync(out.fileno())
            except OSError:
                pass
    except Exception:
        if target_path.exists():
            target_path.unlink(missing_ok=True)
        raise

    try:
        meta = _probe_video(target_path)
        preview_meta = _ensure_poster_and_proxy(target_path, session_id, cam, meta.get("codec", "unknown"))
    except Exception:
        target_path.unlink(missing_ok=True)
        raise

    if not target_path.is_file() or target_path.stat().st_size != size:
        raise HTTPException(
            status_code=500,
            detail="Permanent upload verification failed: final video file missing or size mismatch.",
        )

    with session_scope() as db:
        existing = db.scalar(
            select(FiveCamVideoUpload).where(
                FiveCamVideoUpload.session_id == session_id,
                FiveCamVideoUpload.camera_id == cam,
            )
        )
        old_path = existing.stored_path if existing else None
        if existing is None:
            existing = FiveCamVideoUpload(
                id=uuid.uuid4().hex[:12],
                session_id=session_id,
                camera_id=cam,
                filename=file.filename or f"{cam}{ext}",
                stored_path=str(target_path),
            )
            db.add(existing)
        existing.filename = file.filename or f"{cam}{ext}"
        existing.stored_path = str(target_path)
        existing.size_bytes = size
        existing.duration_s = meta["duration_s"]
        existing.width = meta["width"]
        existing.height = meta["height"]
        existing.fps = meta["fps"]
        existing.total_frames = meta["total_frames"]
        existing.status = "READY"
        existing.frames_processed = 0
        existing.baskets_detected = 0
        existing.loaded_count = 0
        existing.empty_count = 0
        existing.error = None
        db.flush()
        sess = db.get(FiveCamVideoSession, session_id)
        if sess is not None:
            s_sum = dict(sess.summary or {})
            pm_all = dict(s_sum.get("preview_meta") or {})
            pm_all[cam] = preview_meta
            s_sum["preview_meta"] = pm_all
            sess.summary = s_sum
        payload = _serialize_upload(existing, preview_meta)

    if old_path and old_path != str(target_path):
        try:
            Path(old_path).unlink(missing_ok=True)
        except OSError:
            pass
    return payload


@router.put("/sessions/{session_id}/uploads/{camera_id}/offset", dependencies=[Depends(require_roles("ADMIN", "SUPER_ADMIN"))])
def update_offset(session_id: str, camera_id: str, body: OffsetBody):
    cam = camera_id.upper()
    with session_scope() as db:
        u = db.scalar(
            select(FiveCamVideoUpload).where(
                FiveCamVideoUpload.session_id == session_id,
                FiveCamVideoUpload.camera_id == cam,
            )
        )
        if u is None:
            raise HTTPException(status_code=404, detail="Upload not found")
        u.start_offset_s = float(body.start_offset_s)
        db.flush()
        return _serialize_upload(u)


@router.delete("/sessions/{session_id}/uploads/{camera_id}", dependencies=[Depends(require_roles("ADMIN", "SUPER_ADMIN"))])
def delete_upload(session_id: str, camera_id: str):
    cam = camera_id.upper()
    with session_scope() as db:
        sess = db.get(FiveCamVideoSession, session_id)
        if sess and sess.status == "RUNNING":
            raise HTTPException(status_code=409, detail="Cannot remove video while analysis is running")
        u = db.scalar(
            select(FiveCamVideoUpload).where(
                FiveCamVideoUpload.session_id == session_id,
                FiveCamVideoUpload.camera_id == cam,
            )
        )
        if u is None:
            raise HTTPException(status_code=404, detail="Upload not found")
        old_path = u.stored_path
        db.delete(u)
    if old_path:
        try:
            Path(old_path).unlink(missing_ok=True)
        except OSError:
            pass
    up_dir = _va5_upload_dir(session_id)
    for extra in (f"{cam}_poster.jpg", f"{cam}_preview.mp4"):
        try:
            (up_dir / extra).unlink(missing_ok=True)
        except OSError:
            pass
    return {"deleted": True, "camera_id": cam}


@router.get("/sessions/{session_id}/uploads/{camera_id}/poster")
def upload_poster(session_id: str, camera_id: str):
    cam = camera_id.upper()
    poster_path = _va5_upload_dir(session_id) / f"{cam}_poster.jpg"
    if not poster_path.is_file():
        with session_scope() as db:
            u = db.scalar(
                select(FiveCamVideoUpload).where(
                    FiveCamVideoUpload.session_id == session_id,
                    FiveCamVideoUpload.camera_id == cam,
                )
            )
            if u is None or not Path(u.stored_path).is_file():
                raise HTTPException(status_code=404, detail="Uploaded video not found")
            cap = cv2.VideoCapture(u.stored_path)
            if cap.isOpened():
                try:
                    ok, frame = cap.read()
                    if ok and frame is not None and frame.size > 0:
                        enc_ok, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
                        if enc_ok:
                            poster_path.write_bytes(buf.tobytes())
                finally:
                    cap.release()
    if not poster_path.is_file():
        raise HTTPException(status_code=404, detail="Poster image unavailable")
    return FileResponse(str(poster_path), media_type="image/jpeg")


def _range_video_response(file_path: Path, media_type: str, filename: str, request: Request) -> Response:
    """Serve video with full HTTP 206 Partial Content / Byte-Range support for smooth seeking on large files."""
    file_size = file_path.stat().st_size
    range_header = request.headers.get("range")
    safe_name = filename.replace('"', "")
    if not range_header:
        return FileResponse(
            str(file_path),
            media_type=media_type,
            headers={
                "Accept-Ranges": "bytes",
                "Content-Length": str(file_size),
                "Content-Disposition": f'inline; filename="{safe_name}"',
            },
        )
    try:
        units, _, spec = range_header.partition("=")
        if units.strip().lower() != "bytes":
            raise ValueError("Only bytes range supported")
        start_s, _, end_s = spec.split(",")[0].strip().partition("-")
        start = int(start_s) if start_s else 0
        end = int(end_s) if end_s else file_size - 1
        end = min(end, file_size - 1)
        if start < 0 or start > end or start >= file_size:
            return Response(status_code=416, headers={"Content-Range": f"bytes */{file_size}"})
    except Exception:
        return Response(status_code=416, headers={"Content-Range": f"bytes */{file_size}"})

    chunk_total = end - start + 1

    def _iter_range():
        remaining = chunk_total
        with file_path.open("rb") as fh:
            fh.seek(start)
            while remaining > 0:
                data = fh.read(min(1024 * 1024, remaining))
                if not data:
                    break
                remaining -= len(data)
                yield data

    return StreamingResponse(
        _iter_range(),
        status_code=206,
        media_type=media_type,
        headers={
            "Content-Range": f"bytes {start}-{end}/{file_size}",
            "Accept-Ranges": "bytes",
            "Content-Length": str(chunk_total),
            "Content-Disposition": f'inline; filename="{safe_name}"',
        },
    )


@router.post("/sessions/{session_id}/uploads/{camera_id}/generate-preview", dependencies=[Depends(require_roles("ADMIN", "SUPER_ADMIN"))])
def generate_preview_proxy(session_id: str, camera_id: str):
    """Probe codec and generate a verified H.264/yuv420p browser preview proxy for an already-uploaded video."""
    cam = camera_id.upper()
    with session_scope() as db:
        sess = db.get(FiveCamVideoSession, session_id)
        if sess is None:
            raise HTTPException(status_code=404, detail="Analysis session not found")
        u = db.scalar(
            select(FiveCamVideoUpload).where(
                FiveCamVideoUpload.session_id == session_id,
                FiveCamVideoUpload.camera_id == cam,
            )
        )
        if u is None or not Path(u.stored_path).is_file():
            raise HTTPException(status_code=404, detail="Uploaded video file not found")
        orig_path = Path(u.stored_path)

    meta = _probe_video(orig_path)
    preview_meta = _ensure_poster_and_proxy(orig_path, session_id, cam, meta.get("codec", "unknown"))

    with session_scope() as db:
        sess = db.get(FiveCamVideoSession, session_id)
        u = db.scalar(
            select(FiveCamVideoUpload).where(
                FiveCamVideoUpload.session_id == session_id,
                FiveCamVideoUpload.camera_id == cam,
            )
        )
        if sess is not None:
            s_sum = dict(sess.summary or {})
            pm_all = dict(s_sum.get("preview_meta") or {})
            pm_all[cam] = preview_meta
            s_sum["preview_meta"] = pm_all
            sess.summary = s_sum
            flag_modified(sess, "summary")
        payload = _serialize_upload(u, preview_meta)
    return payload


def _find_video_file_on_disk(session_id: str, camera_id: str, stored_path: str | None, expected_size: int | None = None) -> Path | None:
    """Central read-only video storage resolver used by /frame, /mjpeg, /stream, and processing.

    Checks:
      1. Exact stored_path as recorded in DB.
      2. Relative path resolved against BACKEND_DIR.
      3. Canonical storage root: <data_dir>/va5_uploads/<session_id>/<basename>.
      4. Project backend data root: <BACKEND_DIR>/data/va5_uploads/<session_id>/<basename>.
      5. Exact camera prefix + non-zero size match inside <session_dir> (ignoring sidecars).
    Never deletes, moves, or creates placeholder files.
    """
    cam = camera_id.upper()
    raw = str(stored_path or "").strip()
    raw_name = Path(raw.replace("\\", "/")).name if raw else ""
    candidates: list[Path] = []
    if raw:
        p = Path(raw)
        candidates.append(p)
        if not p.is_absolute():
            candidates.append((BACKEND_DIR / p).resolve())
    data_dir = Path(get_settings().data_dir).resolve()
    canonical_dir = data_dir / "va5_uploads" / session_id
    fallback_dir = (BACKEND_DIR / "data" / "va5_uploads" / session_id).resolve()
    if raw_name:
        candidates.append(canonical_dir / raw_name)
        if fallback_dir != canonical_dir:
            candidates.append(fallback_dir / raw_name)

    for cand in candidates:
        try:
            if cand.is_file() and cand.stat().st_size > 0:
                return cand.resolve()
        except OSError:
            continue

    # Final safe scan: same session folder, matching CAM-XX_ prefix, allowed video extension, matching size (if known)
    for folder in (canonical_dir, fallback_dir):
        if not folder.is_dir():
            continue
        try:
            matches = [
                f for f in folder.iterdir()
                if f.is_file()
                and f.name.upper().startswith(f"{cam}_")
                and f.suffix.lower() in ALLOWED_EXTS
                and not f.stem.lower().endswith("_preview")
                and f.stat().st_size > 0
            ]
        except OSError:
            continue
        if expected_size and expected_size > 0:
            exact = [f for f in matches if f.stat().st_size == expected_size]
            if len(exact) == 1:
                return exact[0].resolve()
        if len(matches) == 1:
            return matches[0].resolve()
    return None


def _resolve_upload_record(session_id: str, camera_id: str) -> tuple[Path, str]:
    """Resolve (stored_path, filename) with distinct 404 details for session vs upload vs missing file."""
    cam = camera_id.upper()
    with session_scope() as db:
        sess = db.get(FiveCamVideoSession, session_id)
        if sess is None:
            raise HTTPException(
                status_code=404,
                detail=f"Analysis session '{session_id}' not found",
            )
        u = db.scalar(
            select(FiveCamVideoUpload).where(
                FiveCamVideoUpload.session_id == session_id,
                FiveCamVideoUpload.camera_id == cam,
            )
        )
        if u is None:
            raise HTTPException(
                status_code=404,
                detail=f"No upload record found for {cam} in session '{session_id}'",
            )
        raw_path = u.stored_path
        expected_size = u.size_bytes
        fname = u.filename

    resolved = _find_video_file_on_disk(session_id, cam, raw_path, expected_size)
    if resolved is None:
        logger.error(
            "5-cam VA %s/%s: stored file missing (db_path=%s, data_dir=%s)",
            session_id, cam, raw_path, get_settings().data_dir,
        )
        raise HTTPException(
            status_code=404,
            detail=f"Stored video file missing on disk for {cam} in session '{session_id}'",
        )
    if str(resolved) != str(raw_path):
        logger.warning(
            "5-cam VA %s/%s: resolved via fallback path (db=%s -> actual=%s)",
            session_id, cam, raw_path, resolved,
        )
    return resolved, fname


@router.get("/sessions/{session_id}/uploads/{camera_id}/frame")
def get_upload_frame(
    session_id: str,
    camera_id: str,
    t: float = Query(default=0.0, ge=0.0),
    max_width: int = Query(default=960, ge=320, le=1920),
):
    """Return a single verified in-memory JPEG frame at timestamp `t` (zero disk writes)."""
    cam = camera_id.upper()
    orig_path, _ = _resolve_upload_record(session_id, cam)

    try:
        jpg, headers = va5_playback_service.decode_single_frame_jpeg(
            str(orig_path), time_s=t, max_width=max_width
        )
    except PlaybackDecodeError as exc:
        logger.error("5-cam VA frame %s/%s (t=%.2f): %s", session_id, cam, t, exc)
        raise HTTPException(status_code=500, detail=str(exc))

    headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    return Response(content=jpg, media_type="image/jpeg", headers=headers)


@router.get("/sessions/{session_id}/uploads/{camera_id}/mjpeg")
def stream_upload_mjpeg(
    session_id: str,
    camera_id: str,
    start_s: float = Query(default=0.0, ge=0.0),
    speed: float = Query(default=1.0, ge=0.25, le=4.0),
    max_width: int = Query(default=960, ge=320, le=1920),
):
    """Zero-FFmpeg, in-memory OpenCV MJPEG playback fallback for videos whose codec browsers cannot decode.

    Reads the original uploaded video strictly in memory; never saves extracted frames or image files to disk.
    """
    cam = camera_id.upper()
    orig_path, _ = _resolve_upload_record(session_id, cam)

    try:
        gen_fn, headers = va5_playback_service.create_mjpeg_stream(
            str(orig_path),
            session_id=session_id,
            camera_id=cam,
            start_s=start_s,
            speed=speed,
            max_width=max_width,
        )
    except PlaybackDecodeError as exc:
        logger.error("5-cam VA MJPEG %s/%s: %s", session_id, cam, exc)
        raise HTTPException(status_code=500, detail=str(exc))

    return StreamingResponse(gen_fn(), media_type=MJPEG_MEDIA_TYPE, headers=headers)


@router.get("/sessions/{session_id}/uploads/{camera_id}/stream")
def stream_upload(session_id: str, camera_id: str, request: Request, mode: str = Query(default="preview")):
    cam = camera_id.upper()
    orig_path, fname = _resolve_upload_record(session_id, cam)
    proxy_path = _va5_upload_dir(session_id) / f"{cam}_preview.mp4"
    if mode != "original" and proxy_path.is_file() and proxy_path.stat().st_size > 0:
        return _range_video_response(proxy_path, "video/mp4", f"{Path(fname).stem}_preview.mp4", request)
    mime = VIDEO_MIME_TYPES.get(orig_path.suffix.lower(), "video/mp4")
    return _range_video_response(orig_path, mime, fname, request)


class SessionZonePolygon(BaseModel):
    zone_id: str
    name: str | None = None
    process: str | None = None
    seq: int | None = None
    color: str | None = None
    points: list[list[float]]  # pixel coordinates in frame_width x frame_height
    frame_width: int = Field(gt=0)
    frame_height: int = Field(gt=0)


class SaveSessionZonesBody(BaseModel):
    frame_width: int = Field(gt=0)
    frame_height: int = Field(gt=0)
    zones: list[SessionZonePolygon]


@router.get("/sessions/{session_id}/zones")
def get_session_zones(session_id: str):
    """Return session-specific saved zones (or default zone templates per camera)."""
    with session_scope() as db:
        sess = db.get(FiveCamVideoSession, session_id)
        if sess is None:
            raise HTTPException(status_code=404, detail="Analysis session not found")
        saved = (sess.summary or {}).get("session_zones") or {}
        return {
            "session_id": session_id,
            "templates": SESSION_CAMERA_ZONES,
            "cameras": saved,
        }


@router.put("/sessions/{session_id}/zones/{camera_id}", dependencies=[Depends(require_roles("ADMIN", "SUPER_ADMIN"))])
def save_session_camera_zones(session_id: str, camera_id: str, body: SaveSessionZonesBody):
    cam = camera_id.upper()
    if cam not in SESSION_CAMERA_ZONES:
        raise HTTPException(status_code=400, detail=f"camera_id must be one of {list(FIVE_CAM_IDS)}")
    allowed = {z["zone_id"]: z for z in SESSION_CAMERA_ZONES[cam]}
    cleaned = []
    for z in body.zones:
        zid = z.zone_id.upper()
        if zid not in allowed:
            raise HTTPException(status_code=400, detail=f"Zone {zid} is not assigned to {cam}. Allowed: {list(allowed)}")
        if len(z.points) < 3:
            raise HTTPException(status_code=400, detail=f"Zone {zid} requires at least 3 polygon points")
        fw = float(z.frame_width or body.frame_width)
        fh = float(z.frame_height or body.frame_height)
        norm_pts = [
            [round(max(0.0, min(1.0, float(p[0]) / fw)), 6), round(max(0.0, min(1.0, float(p[1]) / fh)), 6)]
            for p in z.points
        ]
        meta = allowed[zid]
        cleaned.append({
            "zone_id": zid,
            "name": z.name or meta["name"],
            "process": z.process or meta["process"],
            "seq": int(z.seq or meta["seq"]),
            "color": z.color or meta["color"],
            "points": [[round(float(p[0]), 2), round(float(p[1]), 2)] for p in z.points],
            "normalized_points": norm_pts,
            "frame_width": int(z.frame_width or body.frame_width),
            "frame_height": int(z.frame_height or body.frame_height),
        })

    with session_scope() as db:
        sess = db.get(FiveCamVideoSession, session_id)
        if sess is None:
            raise HTTPException(status_code=404, detail="Analysis session not found")
        if sess.status == "RUNNING":
            raise HTTPException(status_code=409, detail="Cannot edit zone polygons while analysis is running")
        s_sum = dict(sess.summary or {})
        sz = dict(s_sum.get("session_zones") or {})
        prev_ver = int((sz.get(cam) or {}).get("version") or 0)
        sz[cam] = {
            "version": prev_ver + 1,
            "frame_width": body.frame_width,
            "frame_height": body.frame_height,
            "updated_at": utc_now().isoformat(),
            "zones": cleaned,
        }
        s_sum["session_zones"] = sz
        sess.summary = s_sum
        flag_modified(sess, "summary")
        db.flush()
        return {"saved": True, "camera_id": cam, "config": sz[cam]}


@router.post("/sessions/{session_id}/start", dependencies=[Depends(require_roles("ADMIN", "SUPER_ADMIN"))])
def start_analysis(session_id: str):
    with session_scope() as db:
        sess = db.get(FiveCamVideoSession, session_id)
        if sess is None:
            raise HTTPException(status_code=404, detail="Analysis session not found")
        if sess.status == "RUNNING":
            raise HTTPException(status_code=409, detail="Analysis already running")
        ups = list(db.scalars(select(FiveCamVideoUpload).where(FiveCamVideoUpload.session_id == session_id)))
        if not ups:
            raise HTTPException(status_code=400, detail="Upload at least one camera video before starting analysis.")
    va5_registry.start(session_id)
    return {"session_id": session_id, "status": "RUNNING"}


@router.post("/sessions/{session_id}/pause", dependencies=[Depends(require_roles("ADMIN", "SUPER_ADMIN"))])
def pause_analysis(session_id: str):
    runner = va5_registry.get(session_id)
    if runner:
        runner.pause()
    return {"session_id": session_id, "status": "PAUSED"}


@router.post("/sessions/{session_id}/resume", dependencies=[Depends(require_roles("ADMIN", "SUPER_ADMIN"))])
def resume_analysis(session_id: str):
    runner = va5_registry.get(session_id)
    if runner:
        runner.resume()
    return {"session_id": session_id, "status": "RUNNING"}


@router.post("/sessions/{session_id}/cancel", dependencies=[Depends(require_roles("ADMIN", "SUPER_ADMIN"))])
def cancel_analysis(session_id: str):
    runner = va5_registry.get(session_id)
    if runner:
        runner.cancel()
    with session_scope() as db:
        sess = db.get(FiveCamVideoSession, session_id)
        if sess and sess.status in {"RUNNING", "PAUSED"}:
            sess.status = "CANCELLED"
    return {"session_id": session_id, "status": "CANCELLED"}


@router.get("/sessions/{session_id}/results")
def get_results(session_id: str, det_limit: int = Query(default=2000, ge=100, le=10000)):
    with session_scope() as db:
        sess = db.get(FiveCamVideoSession, session_id)
        if sess is None:
            raise HTTPException(status_code=404, detail="Analysis session not found")
        ups = list(db.scalars(select(FiveCamVideoUpload).where(FiveCamVideoUpload.session_id == session_id)))
        baskets = list(db.scalars(select(FiveCamVideoBasket).where(FiveCamVideoBasket.session_id == session_id)))
        visits = list(db.scalars(
            select(FiveCamVideoVisit)
            .where(FiveCamVideoVisit.session_id == session_id)
            .order_by(FiveCamVideoVisit.entry_at, FiveCamVideoVisit.visit_no)
        ))
        events = list(db.scalars(
            select(FiveCamVideoEvent)
            .where(FiveCamVideoEvent.session_id == session_id)
            .order_by(FiveCamVideoEvent.occurred_at)
        ))
        dets = list(db.scalars(
            select(FiveCamVideoDetection)
            .where(FiveCamVideoDetection.session_id == session_id)
            .order_by(FiveCamVideoDetection.camera_id, FiveCamVideoDetection.video_time_s)
            .limit(det_limit)
        ))

        return {
            "session": _serialize_session(sess, ups),
            "columns": REPORT_COLUMNS_10,
            "rows": _build_10col_rows(visits),
            "baskets": [{
                "basket_id": b.basket_id,
                "batch_id": b.batch_id,
                "slot": b.slot,
                "status": b.status,
                "tracking_status": b.tracking_status,
                "current_camera_id": b.current_camera_id,
                "current_zone": b.current_zone,
                "visited_zones": (b.process_state or {}).get("visited_zones", []),
                "first_seen_at": b.first_seen_at.isoformat() if b.first_seen_at else None,
                "completed_at": b.completed_at.isoformat() if b.completed_at else None,
            } for b in baskets],
            "events": [{
                "camera_id": e.camera_id,
                "zone_id": e.zone_id,
                "event_type": e.event_type,
                "basket_id": e.basket_id,
                "batch_id": e.batch_id,
                "occurred_at": e.occurred_at.isoformat() if e.occurred_at else None,
                "detail": e.detail or {},
            } for e in events],
            "detections": [{
                "camera_id": d.camera_id,
                "frame_idx": d.frame_idx,
                "video_time_s": d.video_time_s,
                "tracker_id": d.tracker_id,
                "basket_id": d.basket_id,
                "class_name": d.class_name,
                "confidence": d.confidence,
                "bbox": d.bbox,
                "zone_id": d.zone_id,
            } for d in dets],
        }


def _compute_analytics(data: dict) -> dict:
    uploads = (data.get("session") or {}).get("uploads") or {}
    baskets = data.get("baskets") or []
    rows = data.get("rows") or []
    events = data.get("events") or []
    dets = data.get("detections") or []

    camera_counts: dict[str, dict] = {}
    for cid in FIVE_CAM_IDS:
        u = uploads.get(cid)
        camera_counts[cid] = {
            "camera_id": cid,
            "uploaded": bool(u),
            "frames_processed": u["frames_processed"] if u else 0,
            "loaded": u["loaded_count"] if u else 0,
            "empty": u["empty_count"] if u else 0,
            "baskets_detected": u["baskets_detected"] if u else 0,
            "status": u["status"] if u else "EMPTY",
        }

    # Confidence histogram across sampled detections
    bins = {"0.0-0.35": 0, "0.35-0.55": 0, "0.55-0.75": 0, "0.75-0.90": 0, "0.90-1.00": 0}
    for d in dets:
        c = float(d.get("confidence") or 0.0)
        if c < 0.35:
            bins["0.0-0.35"] += 1
        elif c < 0.55:
            bins["0.35-0.55"] += 1
        elif c < 0.75:
            bins["0.55-0.75"] += 1
        elif c < 0.90:
            bins["0.75-0.90"] += 1
        else:
            bins["0.90-1.00"] += 1

    zone_visits: dict[str, int] = {}
    zone_avg_dur: dict[str, list[float]] = {}
    for r in rows:
        zlabel = str(r.get("Current Zone") or "")
        zid = zlabel.split(" ")[0].strip() if zlabel else "UNKNOWN"
        zone_visits[zid] = zone_visits.get(zid, 0) + 1
        dur = r.get("Actual Time / Duration")
        if dur is not None:
            zone_avg_dur.setdefault(zid, []).append(float(dur))

    zone_summary = [
        {
            "zone_id": zid,
            "visits": count,
            "avg_duration_s": round(sum(zone_avg_dur[zid]) / len(zone_avg_dur[zid]), 2) if zone_avg_dur.get(zid) else None,
        }
        for zid, count in sorted(zone_visits.items())
    ]

    batches: dict[str, list[dict]] = {}
    for b in baskets:
        batches.setdefault(b["batch_id"], []).append(b)

    violations = [e for e in events if e.get("event_type") in {"LIFO_VIOLATION", "IDENTITY_CONFLICT"}]
    loaded_total = sum(v["loaded"] for v in camera_counts.values())
    empty_total = sum(v["empty"] for v in camera_counts.values())
    linked_dets = sum(1 for d in dets if d.get("basket_id"))
    continuity_pct = round((linked_dets / len(dets)) * 100.0, 1) if dets else 0.0

    return {
        "session_id": (data.get("session") or {}).get("id"),
        "camera_counts": list(camera_counts.values()),
        "loaded_vs_empty": {"loaded": loaded_total, "empty": empty_total},
        "confidence_distribution": bins,
        "zone_summary": zone_summary,
        "batch_summary": [
            {
                "batch_id": bid,
                "basket_count": len(members),
                "basket_ids": [m["basket_id"] for m in members],
                "completed_count": sum(1 for m in members if m.get("status") == "COMPLETED"),
                "status": "COMPLETED" if len(members) == 2 and all(m.get("status") == "COMPLETED" for m in members) else (
                    "FORMING" if len(members) == 1 else "IN_PROGRESS"
                ),
            }
            for bid, members in sorted(batches.items())
        ],
        "tracking_continuity": {
            "sampled_detections": len(dets),
            "linked_detections": linked_dets,
            "continuity_pct": continuity_pct,
            "identity_conflicts": sum(1 for e in events if e.get("event_type") == "IDENTITY_CONFLICT"),
            "lifo_violations": sum(1 for e in events if e.get("event_type") == "LIFO_VIOLATION"),
        },
        "violations_count": len(violations),
    }


def _record_report_export(session_id: str, fmt: str, filename: str) -> None:
    try:
        with session_scope() as db:
            sess = db.get(FiveCamVideoSession, session_id)
            if sess is None:
                return
            s_sum = dict(sess.summary or {})
            hist = list(s_sum.get("report_history") or [])
            hist.append({
                "format": fmt.upper(),
                "filename": filename,
                "generated_at": utc_now().isoformat(),
            })
            s_sum["report_history"] = hist[-50:]
            sess.summary = s_sum
    except Exception:
        pass


@router.get("/sessions/{session_id}/analytics")
def get_analytics(session_id: str):
    data = get_results(session_id)
    return _compute_analytics(data)


@router.get("/sessions/{session_id}/reports")
def get_report_history(session_id: str):
    with session_scope() as db:
        sess = db.get(FiveCamVideoSession, session_id)
        if sess is None:
            raise HTTPException(status_code=404, detail="Analysis session not found")
        hist = list((sess.summary or {}).get("report_history") or [])
        return {"session_id": session_id, "items": list(reversed(hist))}


@router.get("/sessions/{session_id}/evidence")
def list_session_evidence(session_id: str):
    """Image evidence persistence is disabled for Recorded Video Analysis."""
    with session_scope() as db:
        sess = db.get(FiveCamVideoSession, session_id)
        if sess is None:
            raise HTTPException(status_code=404, detail="Analysis session not found")
    return {
        "session_id": session_id,
        "evidence_saving_disabled": True,
        "message": "Image evidence saving is disabled for Recorded Video Analysis. Events and identities are stored as database metadata only.",
        "items": [],
    }


@router.get("/sessions/{session_id}/evidence/{filename}")
def get_session_evidence_image(session_id: str, filename: str):
    raise HTTPException(
        status_code=410,
        detail="Image evidence saving is disabled for Recorded Video Analysis.",
    )


@router.get("/sessions/{session_id}/export.csv")
def export_csv(session_id: str):
    data = get_results(session_id)
    fname = f"rcpl_va5_{session_id}.csv"
    _record_report_export(session_id, "CSV", fname)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([f"RCPL 5-Camera Video Analysis Report - Session {session_id}"])
    w.writerow(REPORT_COLUMNS_10)
    for r in data["rows"]:
        w.writerow([r.get(c, "") for c in REPORT_COLUMNS_10])
    return Response(
        buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.get("/sessions/{session_id}/export.xlsx")
def export_xlsx(session_id: str):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    data = get_results(session_id)
    analytics = _compute_analytics(data)
    fname = f"rcpl_va5_{session_id}.xlsx"
    _record_report_export(session_id, "XLSX", fname)

    header_fill = PatternFill("solid", fgColor="171717")
    header_font = Font(bold=True, color="FFFFFF")

    def _style_header(ws, row_idx: int, col_count: int) -> None:
        for idx in range(1, col_count + 1):
            c = ws.cell(row=row_idx, column=idx)
            c.font = header_font
            c.fill = header_fill

    wb = Workbook()

    # 1. Session Summary
    ws_sum = wb.active
    ws_sum.title = "Session Summary"
    s = data["session"]
    sm = s.get("summary") or {}
    ws_sum.append(["Field", "Value"])
    _style_header(ws_sum, 1, 2)
    for k, v in [
        ("Session ID", s["id"]),
        ("Session Name", s["name"]),
        ("Status", s["status"]),
        ("Frame Stride", s["frame_stride"]),
        ("Confidence Threshold", s["conf_threshold"]),
        ("IoU Threshold", s["iou_threshold"]),
        ("Start Time Range (s)", s.get("start_time_s", 0)),
        ("End Time Range (s)", s.get("end_time_s", "Full")),
        ("Cameras Processed", sm.get("cameras_processed", 0)),
        ("Total Batches", sm.get("total_batches", 0)),
        ("Global Baskets", sm.get("total_baskets", 0)),
        ("Loaded Detections", sm.get("loaded_detections", 0)),
        ("Empty Detections", sm.get("empty_detections", 0)),
        ("Identity Conflicts", sm.get("identity_conflicts", 0)),
        ("Process Violations", sm.get("process_violations", 0)),
        ("Tracking Continuity (%)", analytics["tracking_continuity"]["continuity_pct"]),
        ("Created At", s.get("created_at")),
        ("Ended At", s.get("ended_at")),
    ]:
        ws_sum.append([k, v])

    # 2. Camera Summary
    ws_cam = wb.create_sheet("Camera Summary")
    cam_cols = ["Camera", "Uploaded", "Status", "Frames Processed", "Baskets Detected", "Loaded Dets", "Empty Dets"]
    ws_cam.append(cam_cols)
    _style_header(ws_cam, 1, len(cam_cols))
    for c in analytics["camera_counts"]:
        ws_cam.append([c["camera_id"], c["uploaded"], c["status"], c["frames_processed"], c["baskets_detected"], c["loaded"], c["empty"]])

    # 3. Batch Summary
    ws_batch = wb.create_sheet("Batch Summary")
    b_cols = ["Batch ID", "Basket Count", "Baskets", "Completed", "Status"]
    ws_batch.append(b_cols)
    _style_header(ws_batch, 1, len(b_cols))
    for b in analytics["batch_summary"]:
        ws_batch.append([b["batch_id"], b["basket_count"], ", ".join(b["basket_ids"]), b["completed_count"], b["status"]])

    # 4. Basket Details
    ws_bask = wb.create_sheet("Basket Details")
    bk_cols = ["Basket ID", "Batch ID", "Slot", "Status", "Tracking Status", "Current Camera", "Current Zone", "Visited Zones", "First Seen", "Completed At"]
    ws_bask.append(bk_cols)
    _style_header(ws_bask, 1, len(bk_cols))
    for b in data["baskets"]:
        ws_bask.append([
            b["basket_id"], b["batch_id"], b["slot"], b["status"], b["tracking_status"],
            b["current_camera_id"], b["current_zone"], ", ".join(b["visited_zones"]),
            b["first_seen_at"], b["completed_at"],
        ])

    # 5. Zone Events
    ws_ev = wb.create_sheet("Zone Events")
    ev_cols = ["Time", "Camera", "Zone", "Event", "Batch ID", "Basket ID", "Detail"]
    ws_ev.append(ev_cols)
    _style_header(ws_ev, 1, len(ev_cols))
    for e in data["events"]:
        ws_ev.append([e["occurred_at"], e["camera_id"], e["zone_id"], e["event_type"], e["batch_id"], e["basket_id"], str(e["detail"])])

    # 6. Process Duration (10-column contract)
    ws_dur = wb.create_sheet("Process Duration")
    ws_dur.append([f"RCPL 5-Camera Video Analysis Report - Session {session_id}"])
    ws_dur.append(REPORT_COLUMNS_10)
    _style_header(ws_dur, 2, len(REPORT_COLUMNS_10))
    for r in data["rows"]:
        ws_dur.append([r.get(col) for col in REPORT_COLUMNS_10])

    # 7. Violations
    ws_vio = wb.create_sheet("Violations")
    vio_cols = ["Time", "Camera", "Zone", "Type", "Batch ID", "Basket ID", "Detail"]
    ws_vio.append(vio_cols)
    _style_header(ws_vio, 1, len(vio_cols))
    for e in data["events"]:
        if e["event_type"] in {"LIFO_VIOLATION", "IDENTITY_CONFLICT"}:
            ws_vio.append([e["occurred_at"], e["camera_id"], e["zone_id"], e["event_type"], e["batch_id"], e["basket_id"], str(e["detail"])])

    buf = io.BytesIO()
    wb.save(buf)
    return Response(
        buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.get("/sessions/{session_id}/export.pdf")
def export_pdf(session_id: str):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    data = get_results(session_id)
    analytics = _compute_analytics(data)
    fname = f"rcpl_va5_{session_id}.pdf"
    _record_report_export(session_id, "PDF", fname)

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=20, rightMargin=20, topMargin=20, bottomMargin=20)
    st = getSampleStyleSheet()
    sm = data["session"].get("summary") or {}
    story = [
        Paragraph(f"RCPL 5-Camera Video Analysis Report — {data['session']['name']}", st["Title"]),
        Paragraph(f"Session ID: {session_id} | Status: {data['session']['status']} | Created: {data['session'].get('created_at')}", st["Normal"]),
        Spacer(1, 8),
        Paragraph("Executive Summary", st["Heading2"]),
    ]

    exec_rows = [
        ["Batches", "Baskets", "Loaded Dets", "Empty Dets", "Continuity %", "Conflicts", "Violations"],
        [
            str(sm.get("total_batches", 0)),
            str(sm.get("total_baskets", 0)),
            str(sm.get("loaded_detections", 0)),
            str(sm.get("empty_detections", 0)),
            str(analytics["tracking_continuity"]["continuity_pct"]),
            str(sm.get("identity_conflicts", 0)),
            str(sm.get("process_violations", 0)),
        ],
    ]
    exec_tbl = Table(exec_rows)
    exec_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#FC5C02")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
    ]))
    story.extend([exec_tbl, Spacer(1, 10), Paragraph("Consolidated 10-Column Process Table", st["Heading2"])])

    rows = [REPORT_COLUMNS_10] + [
        [str(r.get(c) if r.get(c) is not None else "—") for c in REPORT_COLUMNS_10]
        for r in data["rows"]
    ]
    if len(rows) == 1:
        rows.append(["—"] * len(REPORT_COLUMNS_10))
    tbl = Table(rows, repeatRows=1)
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#171717")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTSIZE", (0, 0), (-1, -1), 7),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
    ]))
    story.append(tbl)

    violations = [e for e in data["events"] if e["event_type"] in {"LIFO_VIOLATION", "IDENTITY_CONFLICT"}]
    if violations:
        story.extend([Spacer(1, 10), Paragraph("Violations & Identity Conflicts", st["Heading2"])])
        v_rows = [["Time", "Camera", "Zone", "Type", "Batch ID", "Basket ID"]] + [
            [str(e["occurred_at"]), str(e["camera_id"]), str(e["zone_id"] or "—"), e["event_type"], str(e["batch_id"] or "—"), str(e["basket_id"] or "—")]
            for e in violations[:50]
        ]
        vtbl = Table(v_rows, repeatRows=1)
        vtbl.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#991B1B")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTSIZE", (0, 0), (-1, -1), 7),
            ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
        ]))
        story.append(vtbl)

    doc.build(story)
    return Response(
        buf.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )
