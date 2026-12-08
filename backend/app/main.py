"""RCPL Impregnation Monitor - FastAPI entry point.  Run:  uvicorn app.main:app --port 8000"""
from __future__ import annotations
import os
import jwt
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .api import (admins, auth, batches, cameras, digital_log, global_live, global_live_runtime, logs, recovery, sessions, uploads, users,
                  machines, shifts, analytics, audit, system_settings, backup, notifications, help_support, profile,
                  connection)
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
    try:
        get_model()                       # load best.pt once, verify class mapping
        live_runtime.start()
    except Exception as e:                # API still starts so the UI can show the problem
        app.state.model_error = str(e)
    try:
        yield
    finally:
        live_runtime.stop()
        camera_stream_manager.shutdown()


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
app.include_router(users.router)
app.include_router(admins.router)
app.include_router(logs.router)
app.include_router(recovery.router)
for r in (uploads.router, cameras.router, sessions.router, batches.router, digital_log.router, machines.router,   # digital_log = Digital Log Sheet
          shifts.router, analytics.router, audit.router, system_settings.router, backup.router,
          notifications.router, help_support.router, profile.router, connection.router, global_live.router,
          global_live_runtime.router):
    app.include_router(r)


@app.get("/api/health")
def health():
    from .detection import detector
    return dict(status="ok", model_loaded=detector._model is not None, model_error=getattr(app.state, "model_error", None),
                classes=detector.EXPECTED_CLASSES)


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

        with session_scope() as db:
            if payload.get("jti") and db.get(RevokedToken, payload["jti"]):
                raise ValueError("Session was logged out")
            user = db.get(User, user_id)
            user_role = (
                user.role
                if user is not None
                and user.is_active
                and user.role in {"USER", "ADMIN", "SUPER_ADMIN"}
                else None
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

