"""Live Connection: REAL service health. Nothing is faked - what cannot be measured is reported as
NOT_CONFIGURED / UNKNOWN. Camera reachability is only reported from an explicit test (Camera Management);
this endpoint never opens RTSP streams, and never returns URLs or credentials."""
from __future__ import annotations
import shutil
import time
from datetime import datetime

from fastapi import APIRouter, Depends, Request
from sqlalchemy import text

from .auth import require_roles
from .machines import machine_dict
from .sessions import registry
from ..core.config import get_settings
from ..core.runtime_settings import get_setting
from ..database.models import Camera, Machine, ZoneConfig
from ..database.session import get_engine, session_scope
from ..websocket.hub import hub

router = APIRouter(prefix="/api/connection", tags=["connection"], dependencies=[Depends(require_roles("ADMIN", "SUPER_ADMIN"))])
STARTED = time.time()


@router.get("")
def connection_status(request: Request):
    s = get_settings()
    # ---- database ----
    t0 = time.perf_counter()
    try:
        with get_engine().connect() as c:
            c.execute(text("SELECT 1"))
        db = dict(status="ONLINE", latency_ms=round((time.perf_counter() - t0) * 1000, 1), engine=get_engine().url.get_backend_name())
    except Exception as e:
        db = dict(status="OFFLINE", error=str(e)[:200], engine=get_engine().url.get_backend_name())

    # ---- cameras (configuration + running sessions only) ----
    cams = []
    with session_scope() as d:
        zone_counts = {}
        for z in d.query(ZoneConfig).all():
            zone_counts[z.camera_id] = zone_counts.get(z.camera_id, 0) + 1
        for c in d.query(Camera).order_by(Camera.id).all():
            live = registry.active_live(c.id)
            configured = bool(c.ip_address and c.username and c.password_encrypted) or bool(c.rtsp_url)
            status = ("STREAMING" if live and live.state == "RUNNING" else
                      "DISCONNECTED" if live and live.state == "DISCONNECTED" else
                      c.last_test_status if c.last_test_status in ("ONLINE", "FAILED") else
                      "CONFIGURED" if configured else "NOT_CONFIGURED")
            cams.append(dict(id=c.id, name=c.name, rtsp_configured=configured, ip_configured=bool(c.ip_address and c.username and c.password_encrypted), last_test_status=c.last_test_status, last_tested_at=c.last_tested_at.isoformat(timespec="seconds") if c.last_tested_at else None, zones_configured=zone_counts.get(c.id, 0), live_session_state=live.state if live else None, status=status))
        machines = [machine_dict(m) for m in d.query(Machine).order_by(Machine.id).all()]
    stale = int(get_setting("connectivity.stale_after_s"))
    now = datetime.utcnow()
    for m in machines:
        last = m["last_communication_at"]
        m["stale"] = bool(last and (now - last).total_seconds() > stale)
        m["last_communication_at"] = last.isoformat(timespec="seconds") if last else None

    try:
        free = shutil.disk_usage(s.data_dir).free
    except OSError:
        free = None
    from ..detection import detector
    model = dict(loaded=detector._model is not None, error=getattr(request.app.state, "model_error", None))
    active = [x for x in registry.sessions.values() if x.state in registry.ACTIVE_STATES]
    parts = [db["status"] == "ONLINE", model["loaded"]]
    return dict(
        checked_at=now.isoformat(timespec="seconds"),
        overall="HEALTHY" if all(parts) else "DEGRADED",
        backend=dict(status="ONLINE", uptime_s=int(time.time() - STARTED), version=request.app.version),
        database=db,
        websocket=dict(status="ONLINE", connected_clients=len(hub.clients)),
        detection_model=model,
        analysis=dict(active_sessions=len(active), sessions=[dict(id=x.id, kind=x.kind, camera_id=x.camera_id, state=x.state) for x in active]),
        cameras=cams, machines=machines,
        storage=dict(data_dir_free_gb=round(free / 1024 ** 3, 1) if free is not None else None),
        note="Camera CONFIGURED means IP/ONVIF credentials are saved. ONLINE or FAILED reflects the last explicit connection test; this endpoint does not open camera streams.",
    )
