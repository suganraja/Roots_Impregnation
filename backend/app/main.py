"""RCPL Impregnation Monitor - FastAPI entry point.  Run:  uvicorn app.main:app --port 8000"""
from __future__ import annotations
import os
import threading
import jwt
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .api import (activity_tracking, admins, auth, batches, cameras, digital_log, evidence, global_live, global_live_runtime, logs,
                  memory_video, recovery, sessions, super_admins, uploads, users, machines, shifts, analytics, audit,
                  system_settings, backup, notifications, help_support, profile, connection, water_monitoring,
                  master_dashboard, video_analysis_5cam, method2)
from .core.config import BACKEND_DIR, get_settings
from .database.models import User
from .database.models_ext import RevokedToken
from .database.session import init_db, session_scope
from .detection.detector import get_model
from .services.camera_stream import camera_stream_manager
from .services.global_live_runtime import global_live_runtime as live_runtime
from .services.zone_config_service import ensure_camera_zone_assignments
from .websocket.hub import hub
from .zones.store import ensure_camera


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    os.makedirs(os.path.join(s.data_dir, "uploads"), exist_ok=True)
    os.makedirs(os.path.join(s.data_dir, "outputs"), exist_ok=True)
    init_db()
    ensure_camera(s.default_camera_id, "Impregnation Camera 1")
    for camera_no in range(1, 6):
        ensure_camera(f"CAM-{camera_no:02d}", f"Impregnation Camera {camera_no}")
    ensure_camera_zone_assignments()   # persistent camera-zone ownership (idempotent)
    app.state.model_error = None
    runtime_lifecycle_lock = threading.Lock()
    runtime_shutting_down = False

    def preconnect_cameras() -> None:
        # Start all 5 camera streams concurrently BEFORE waiting on PyTorch/YOLO model load.
        # Each camera owns its own independent thread and never blocks FastAPI lifespan yield.
        for camera_no in range(1, 6):
            with runtime_lifecycle_lock:
                if runtime_shutting_down:
                    return
            cam_id = f"CAM-{camera_no:02d}"
            try:
                camera_stream_manager.get_or_start(cam_id).acquire()
            except Exception:
                pass

    def start_detection_runtime() -> None:
        preconnect_cameras()
        try:
            get_model()                       # load best.pt once, verify class mapping
            with runtime_lifecycle_lock:
                if runtime_shutting_down:
                    return
                live_runtime.start()
        except Exception as exc:              # API stays responsive while model/camera startup recovers
            app.state.model_error = str(exc)

    runtime_thread = threading.Thread(
        target=start_detection_runtime,
        name="global-live-runtime-startup",
        daemon=True,
    )
    runtime_thread.start()

    # Single lightweight Method 2 Z1 timeout scheduler (never blocks camera threads).
    m2_stop = threading.Event()
    m2_interval = max(10, int(os.environ.get("METHOD2_TIMEOUT_CHECK_INTERVAL_S", "60") or 60))

    def _m2_timeout_loop() -> None:
        from .services.method2_engine import handle_z1_timeouts
        while not m2_stop.wait(m2_interval):
            try:
                with session_scope() as db:
                    handle_z1_timeouts(db)
            except Exception:
                import logging
                logging.getLogger(__name__).exception("Method 2 Z1 timeout check failed")

    m2_timeout_thread = threading.Thread(
        target=_m2_timeout_loop,
        name="method2-z1-timeout-scheduler",
        daemon=True,
    )
    m2_timeout_thread.start()
    try:
        yield
    finally:
        m2_stop.set()
        with runtime_lifecycle_lock:
            runtime_shutting_down = True
        try:
            camera_stream_manager.shutdown()
        finally:
            live_runtime.stop()


app = FastAPI(title="RCPL Impregnation Monitor", version="1.1.0", lifespan=lifespan)


# ---------- Security headers (clickjacking / MIME sniffing / referrer leak kuraikka) ----------
@app.middleware("http")
async def security_headers(request, call_next):
    resp = await call_next(request)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "same-origin")
    resp.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    if request.url.path.startswith("/api/"):
        resp.headers.setdefault("Cache-Control", "no-store")     # API data browser cache-la thangakoodadhu
    return resp

app.add_middleware(CORSMiddleware, allow_origins=get_settings().cors_origins.split(","), allow_methods=["*"],
                   allow_headers=["*"], expose_headers=["X-Frame-Width", "X-Frame-Height",
                                                        "X-Frame-Original-Width", "X-Frame-Original-Height"])
app.include_router(auth.router)
app.include_router(activity_tracking.router)
app.include_router(users.router)
app.include_router(admins.router)
app.include_router(super_admins.router)
app.include_router(logs.router)
app.include_router(recovery.router)
for r in (uploads.router, cameras.router, sessions.router, batches.router, digital_log.products_router, digital_log.router, machines.router,   # products_router registered strictly before digital_log.router
          shifts.router, analytics.router, audit.router, system_settings.router, backup.router,
          notifications.router, help_support.router, profile.router, connection.router, global_live.router,
          global_live_runtime.router, memory_video.router, evidence.router, water_monitoring.router,
          master_dashboard.router, video_analysis_5cam.router, method2.router):
    app.include_router(r)


@app.get("/api/health")
def health():
    from .detection import detector
    if detector._model is None:
        try:
            detector.get_model()
            app.state.model_error = None
        except Exception as exc:
            app.state.model_error = str(exc)
    return dict(status="ok", model_loaded=detector._model is not None, model_error=getattr(app.state, "model_error", None),
                classes=detector.EXPECTED_CLASSES)


def _websocket_user_role(user_id: int, token_id: str | None) -> str | None:
    with session_scope() as db:
        if token_id and db.get(RevokedToken, token_id):
            raise ValueError("Session was logged out")
        user = db.get(User, user_id)
        if (
            user is not None
            and user.is_active
            and user.role in {"USER", "ADMIN", "SUPER_ADMIN"}
        ):
            return user.role
    return None


@app.websocket("/ws")
async def ws(websocket: WebSocket):
    token = websocket.cookies.get(auth.COOKIE_NAME)

    if not token:
        await websocket.close(code=1008, reason="WebSocket authentication required")
        return

    try:
        payload = jwt.decode(
            token,
            get_settings().auth_secret_key,
            algorithms=["HS256"],
        )

        if payload.get("type") != "access":
            raise ValueError("Invalid session type")

        user_id = int(payload["sub"])

        user_role = await run_in_threadpool(
            _websocket_user_role, user_id, payload.get("jti")
        )

        if user_role is None:
            await websocket.close(code=1008, reason="User inactive or role not permitted")
            return

    except (jwt.InvalidTokenError, KeyError, TypeError, ValueError):
        await websocket.close(code=1008, reason="Invalid or expired session")
        return

    await hub.connect(websocket, user_role)

    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        hub.disconnect(websocket)
    except Exception:
        hub.disconnect(websocket)


# Serve the built React app (frontend/dist) when present -> single-port deployment
_dist = os.path.abspath(os.path.join(BACKEND_DIR, "..", "frontend", "dist"))
if os.path.isdir(_dist):
    app.mount("/assets", StaticFiles(directory=os.path.join(_dist, "assets")), name="assets")

    @app.get("/{path:path}")
    def spa(path: str):
        if path.startswith("api/") or path == "api" or path.startswith("ws"):      # unknown API path => real 404, not index.html
            raise HTTPException(status_code=404, detail="Not found")
        f = os.path.abspath(os.path.join(_dist, path))
        safe = f.startswith(_dist + os.sep) and os.path.isfile(f)       # ../ traversal block
        return FileResponse(f if path and safe else os.path.join(_dist, "index.html"))

