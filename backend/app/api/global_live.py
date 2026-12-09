"""Global LIVE zone setup API.

Secure, camera-isolated zone configuration for the five Global LIVE cameras:

  CAM-01: Z1 VIP Tank, Z2 Drain Tank 1      CAM-02: Z3 Drain Tank 2
  CAM-03: Z4 Cold Water 1                   CAM-04: Z5 Hot Water 1
  CAM-05: Z6 Cold Water 2, Z7 Hot Water 2

Security rules:
  * Camera credentials (RTSP/ONVIF passwords, encryption keys) never leave the backend. Live frames
    and streams are served through the existing camera stream service (authenticated sessions only).
  * Reading cameras/zones/overlays/status is allowed for any authenticated user.
  * Saving, updating or clearing zone configurations requires ADMIN or SUPER_ADMIN (RBAC).
  * Camera-zone ownership is enforced: a zone can only be configured on its assigned camera.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import StreamingResponse

from ..core.config import get_settings
from ..services.camera_stream import camera_stream_manager
from ..services.zone_config_service import (
    ensure_camera_zone_assignments,
    get_assignments,
    get_camera_with_zones,
    get_zone_config,
    save_zone_config,
    clear_zone_config,
    list_zone_config_history,
    get_active_overlays,
    validate_polygon_points,
    MIN_POLYGON_POINTS,
)
from .auth import get_current_user, require_roles

router = APIRouter(
    prefix="/api/global-live",
    tags=["global-live"],
    dependencies=[Depends(get_current_user)],
)


# ---------- cameras & zones ----------

@router.get("/cameras")
def global_live_cameras(user=Depends(get_current_user)):
    """All five Global LIVE cameras with their assigned zones and saved-configuration state."""
    ensure_camera_zone_assignments()
    seen = set()
    camera_ids = []
    for a in get_assignments():
        if a["camera_id"] not in seen:
            seen.add(a["camera_id"])
            camera_ids.append(a["camera_id"])
    camera_ids.sort()
    out = []
    for camera_id in camera_ids:
        camera_data = get_camera_with_zones(camera_id)
        camera_data["id"] = camera_id
        out.append(camera_data)
    return out


@router.get("/cameras/{camera_id}/zones")
def global_live_camera_zones(camera_id: str, user=Depends(get_current_user)):
    """Zones assigned to one camera, with saved polygon state."""
    return get_camera_with_zones(camera_id)


@router.get("/cameras/{camera_id}/status")
def global_live_camera_status(camera_id: str, user=Depends(get_current_user)):
    """Camera connection status (independent per camera - one camera never resets the others)."""
    return camera_stream_manager.status(camera_id)


@router.get("/cameras/{camera_id}/frame")
def global_live_camera_frame(camera_id: str, user=Depends(get_current_user)):
    """Secure live frame (JPEG) from the backend camera configuration. Credentials never leave the backend."""
    settings = get_settings()
    timeout = (3 * settings.camera_open_timeout_ms + settings.camera_read_timeout_ms) / 1000 + 2
    jpeg, width, height, original_width, original_height = (
        camera_stream_manager.get_or_start(camera_id).snapshot(timeout)
    )
    return Response(
        jpeg,
        media_type="image/jpeg",
        headers={
            "Cache-Control": "no-store",
            "X-Frame-Width": str(width),
            "X-Frame-Height": str(height),
            "X-Frame-Original-Width": str(original_width),
            "X-Frame-Original-Height": str(original_height),
            "Access-Control-Expose-Headers": (
                "X-Frame-Width, X-Frame-Height, "
                "X-Frame-Original-Width, X-Frame-Original-Height"
            ),
        },
    )


@router.get("/cameras/{camera_id}/stream")
def global_live_camera_stream(camera_id: str, user=Depends(get_current_user)):
    """Secure MJPEG live stream for one camera (independent connection per camera)."""
    stream = camera_stream_manager.get_or_start(camera_id)
    return StreamingResponse(
        stream.mjpeg(),
        media_type="multipart/x-mixed-replace; boundary=frame",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


# ---------- zone configuration (versioned) ----------

@router.get("/zones/config")
def global_live_zone_config(camera_id: str, zone_id: str, user=Depends(get_current_user)):
    """Saved (active) polygon configuration for a camera-zone pair."""
    return dict(camera_id=camera_id, zone_id=zone_id, config=get_zone_config(camera_id, zone_id))


@router.put("/zones/config")
def global_live_save_zone_config(
    payload: dict,
    user=Depends(require_roles("ADMIN", "SUPER_ADMIN")),
):
    """Save a zone polygon configuration as a new configuration version (RBAC: ADMIN/SUPER_ADMIN)."""
    camera_id = payload.get("camera_id")
    zone_id = payload.get("zone_id")
    if not camera_id or not zone_id:
        raise HTTPException(status_code=400, detail="camera_id and zone_id are required")
    config = save_zone_config(camera_id, zone_id, payload, user)
    return dict(camera_id=camera_id, zone_id=zone_id, config=config, saved=True)


@router.post("/zones/{camera_id}/{zone_id}/clear")
def global_live_clear_zone_config(
    camera_id: str,
    zone_id: str,
    user=Depends(require_roles("ADMIN", "SUPER_ADMIN")),
):
    """Clear/deactivate a saved zone configuration (archived to history first)."""
    result = clear_zone_config(camera_id, zone_id, user)
    return dict(camera_id=camera_id, zone_id=zone_id, cleared=result["cleared"])


@router.get("/zones/{camera_id}/{zone_id}/history")
def global_live_zone_config_history(camera_id: str, zone_id: str, user=Depends(get_current_user)):
    """Configuration version history for a camera-zone pair (newest first)."""
    return dict(camera_id=camera_id, zone_id=zone_id, versions=list_zone_config_history(camera_id, zone_id))


# ---------- monitoring overlays ----------

@router.get("/overlays")
def global_live_overlays(user=Depends(get_current_user)):
    """Active monitoring overlays for all cameras: latest polygon per camera-zone pair."""
    return dict(overlays=get_active_overlays())
