"""Chunked / streamed video upload (up to 2 GB). Chunks are streamed straight to disk, so server memory
stays flat regardless of file size. Uploads are resumable: the client can ask how many bytes arrived."""
from __future__ import annotations
import asyncio
from contextlib import asynccontextmanager
import os
import threading
import uuid
import cv2
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import BaseModel

from ..core.config import get_settings
from ..database.models import VideoJob
from ..database.session import session_scope

from .auth import get_current_user, require_roles

router = APIRouter(
    prefix="/api/uploads",
    tags=["uploads"],
    dependencies=[Depends(require_roles("ADMIN", "SUPER_ADMIN"))],
)
_upload_locks: dict[str, tuple[asyncio.Lock, int]] = {}
_upload_locks_guard = threading.Lock()


@asynccontextmanager
async def _serialize_upload(uid: str):
    with _upload_locks_guard:
        entry = _upload_locks.get(uid)
        lock, users = entry if entry is not None else (asyncio.Lock(), 0)
        _upload_locks[uid] = (lock, users + 1)
    try:
        async with lock:
            yield
    finally:
        with _upload_locks_guard:
            lock, users = _upload_locks[uid]
            if users == 1:
                del _upload_locks[uid]
            else:
                _upload_locks[uid] = (lock, users - 1)


# ---------- REQUEST BODY ----------
# Upload start panra podhu frontend anuppura data (file name + size)
class InitBody(BaseModel):
    filename: str
    size: int


# ---------- UPLOAD FOLDER ----------
# Video files save aagura folder-oda path-ah kudukkum (folder illana create pannum)
def _upload_dir():
    d = os.path.join(get_settings().data_dir, "uploads")
    os.makedirs(d, exist_ok=True)
    return d


# ---------- PATH RESOLVER (NEW) ----------
# DB-la store aana path vera PC-oda irukkalaam, so current PC-oda upload folder-la
# "<id>.mp4" nu thedi sariyaana path-ah kudukkum. Kedaikkala na None return pannum.
def resolve_path(j: VideoJob) -> str | None:
    if j.path and os.path.isfile(j.path):                      # DB path sari na athaye use pannu
        return j.path
    ext = os.path.splitext(j.filename)[1].lower() or ".mp4"
    alt = os.path.join(_upload_dir(), f"{j.id}{ext}")          # current PC-oda uploads folder
    return alt if os.path.isfile(alt) else None


# ---------- JOB -> DICT ----------
# DB row-ah JSON-ku maathura helper
def _job_dict(j: VideoJob) -> dict:
    return dict(id=j.id, filename=j.filename, size_bytes=j.size_bytes, received_bytes=j.received_bytes, status=j.status,
                width=j.width, height=j.height, fps=j.fps, duration_s=j.duration_s, created_at=j.created_at.isoformat())


def _chunk_upload_details(uid: str) -> tuple[str, int, int]:
    with session_scope() as db:
        job = db.get(VideoJob, uid)
        if not job or job.status != "UPLOADING":
            raise HTTPException(404, "Unknown or finished upload")
        return job.path, job.size_bytes, job.received_bytes


def _save_received_bytes(uid: str, received_bytes: int) -> None:
    with session_scope() as db:
        db.get(VideoJob, uid).received_bytes = received_bytes


def _truncate_upload(path: str, offset: int) -> None:
    with open(path, "r+b") as output:
        output.truncate(offset)


# ---------- LIMITS ----------
@router.get("/limits")
def limits():
    s = get_settings()
    return dict(max_bytes=s.max_upload_bytes, chunk_size=s.chunk_size, extensions=s.allowed_extensions.split(","))


# ---------- STEP 1: INIT UPLOAD ----------
# Validate panni, empty file create panni, DB-la record add pannum
@router.post("/init", dependencies=[Depends(require_roles("ADMIN", "SUPER_ADMIN"))])
def init(body: InitBody):
    s = get_settings()
    ext = os.path.splitext(body.filename)[1].lower()
    if ext not in s.allowed_extensions.split(","):
        raise HTTPException(415, f"Only {s.allowed_extensions} files are accepted")
    if body.size <= 0:
        raise HTTPException(400, "Empty file")
    if body.size > s.max_upload_bytes:
        raise HTTPException(413, f"File too large: limit is {s.max_upload_bytes // 1024 ** 2} MB")
    uid = uuid.uuid4().hex[:12]
    path = os.path.join(_upload_dir(), f"{uid}{ext}")
    open(path, "wb").close()
    with session_scope() as db:
        db.add(VideoJob(id=uid, filename=os.path.basename(body.filename)[:300], path=path, size_bytes=body.size))
    return dict(upload_id=uid, chunk_size=s.chunk_size)


# ---------- UPLOAD STATUS ----------
# Resume panrathukku: ethana bytes vandhuchu nu kaattum
@router.get("/{uid}/status")
def status(uid: str):
    with session_scope() as db:
        j = db.get(VideoJob, uid)
        if not j:
            raise HTTPException(404, "Unknown upload")
        return _job_dict(j)


# ---------- STEP 2: RECEIVE CHUNK ----------
# Oru chunk-ah directly disk-ku stream pannum (memory-la full file hold pannathu)
@router.put("/{uid}/chunk", dependencies=[Depends(require_roles("ADMIN", "SUPER_ADMIN"))])
async def chunk(uid: str, request: Request, offset: int):
    async with _serialize_upload(uid):
        path, size, received = await run_in_threadpool(_chunk_upload_details, uid)
        if offset != received:
            raise HTTPException(409, detail=dict(message="Offset mismatch", received=received))
        written = 0
        try:
            output = await run_in_threadpool(open, path, "ab")
            try:
                async for part in request.stream():          # streamed: never buffers the whole chunk/file
                    if received + written + len(part) > size:
                        raise HTTPException(413, "Upload exceeds declared size")
                    await run_in_threadpool(output.write, part)
                    written += len(part)
            finally:
                await run_in_threadpool(output.close)
        except HTTPException:
            await run_in_threadpool(_truncate_upload, path, received)
            raise
        except Exception as e:                                # client dropped mid-chunk: roll back this chunk
            await run_in_threadpool(_truncate_upload, path, received)
            raise HTTPException(400, f"Chunk failed: {e}")
        try:
            await run_in_threadpool(_save_received_bytes, uid, received + written)
        except Exception:
            await run_in_threadpool(_truncate_upload, path, received)
            raise
        return dict(received=received + written)


# ---------- STEP 3: COMPLETE UPLOAD ----------
# Full file vandhucha nu check panni, valid MP4-ah nu OpenCV-la open panni paakkum
@router.post("/{uid}/complete", dependencies=[Depends(require_roles("ADMIN", "SUPER_ADMIN"))])
def complete(uid: str):
    with session_scope() as db:
        j = db.get(VideoJob, uid)
        if not j:
            raise HTTPException(404, "Unknown upload")
        if j.received_bytes != j.size_bytes:
            raise HTTPException(409, detail=dict(message="Incomplete upload", received=j.received_bytes, size=j.size_bytes))
        with open(j.path, "rb") as f:
            head = f.read(12)
        cap = cv2.VideoCapture(j.path)
        ok = head[4:8] == b"ftyp" and cap.isOpened() and cap.get(cv2.CAP_PROP_FRAME_COUNT) > 0
        if not ok:
            cap.release()
            j.status = "FAILED"
            try:
                os.remove(j.path)
            except OSError:
                pass
            raise HTTPException(422, "File is not a readable MP4 video")
        fps = cap.get(cv2.CAP_PROP_FPS) or None
        frames = cap.get(cv2.CAP_PROP_FRAME_COUNT)
        j.width, j.height = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        j.fps = fps
        j.duration_s = frames / fps if fps else None
        cap.release()
        j.status = "READY"
        return _job_dict(j)


# ---------- LIST UPLOADS (UPDATED) ----------
# File unmaiyaave irukkura videos mattum dropdown-la kaattum (missing file-s hide aagum)
@router.get("")
def list_uploads():
    with session_scope() as db:
        rows = db.query(VideoJob).filter(VideoJob.status == "READY").order_by(VideoJob.created_at.desc()).all()
        return [_job_dict(j) for j in rows if resolve_path(j)]


# ---------- READY CHECK (UPDATED) ----------
# Video READY-ah + file disk-la irukkanu check pannum; path-ah current PC-ku sari panni return pannum
def _ready(uid: str) -> VideoJob:
    with session_scope() as db:
        j = db.get(VideoJob, uid)
        if not j or j.status != "READY":
            raise HTTPException(404, "Video not available")
        p = resolve_path(j)
        if not p:
            raise HTTPException(404, "Video file missing on this PC. Please upload it again.")
        db.expunge(j)
        j.path = p            # expunge pannitom, so DB-la save aagathu, memory-la mattum maarum
        return j


# ---------- VIDEO PLAYBACK ----------
@router.get("/{uid}/video")
def video(uid: str):
    j = _ready(uid)
    return FileResponse(j.path, media_type="video/mp4", filename=j.filename)


# ---------- SNAPSHOT (Zone Setup-ku frame) ----------
@router.get("/{uid}/snapshot")
def snapshot(uid: str, t: float = 0.0):
    j = _ready(uid)
    cap = cv2.VideoCapture(j.path)
    cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, t) * 1000)
    ok, frame = cap.read()
    cap.release()
    if not ok:
        raise HTTPException(422, "Cannot read frame")
    ok, jpg = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 90])
    return Response(jpg.tobytes(), media_type="image/jpeg", headers={"X-Frame-Width": str(frame.shape[1]),
                                                                     "X-Frame-Height": str(frame.shape[0]),
                                                                     "Access-Control-Expose-Headers": "X-Frame-Width, X-Frame-Height"})


# ---------- DELETE VIDEO ----------
@router.delete("/{uid}", dependencies=[Depends(require_roles("ADMIN", "SUPER_ADMIN"))])
def delete(uid: str):
    with session_scope() as db:
        j = db.get(VideoJob, uid)
        if not j:
            raise HTTPException(404)
        try:
            os.remove(j.path)
        except OSError:
            pass
        db.delete(j)
    return dict(deleted=uid)
