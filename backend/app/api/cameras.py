"""Camera configuration (encrypted credentials) and zone configuration."""
from __future__ import annotations

from datetime import datetime
from urllib.parse import urlsplit

import cv2
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from ..database.models import Camera
from ..database.session import session_scope
from ..services.camera_stream import (
    encrypt_camera_password,
    resolve_camera_stream,
    validate_camera_address,
    validate_onvif_port,
)
from ..zones.store import ensure_camera, list_zone_rows, save_zones
from .auth import require_roles

router = APIRouter(
    prefix="/api/cameras",
    tags=["cameras"],
    dependencies=[Depends(require_roles("ADMIN", "SUPER_ADMIN"))],
)


class CameraBody(BaseModel):
    name: str | None = None
    ip_address: str | None = None
    username: str | None = None
    password: str | None = None
    onvif_port: int | None = Field(default=None, ge=1, le=65535)
    clear_credentials: bool = False
    rtsp_url: str | None = None  # Legacy compatibility only.


class ZoneBody(BaseModel):
    zone_id: str
    name: str
    process: str = ""
    seq: int
    color: str = "#22c55e"
    points: list[list[float]] = Field(default_factory=list)


class ZonesPayload(BaseModel):
    frame_width: int
    frame_height: int
    zones: list[ZoneBody]


def _cam_dict(c: Camera):
    configured = bool(c.ip_address and c.username and c.password_encrypted) or bool(c.rtsp_url)

    # Legacy RTSP URLs may contain credentials. Expose only the hostname.
    safe_ip_address = c.ip_address
    if not safe_ip_address and c.rtsp_url:
        try:
            parsed = urlsplit(c.rtsp_url)
            if parsed.scheme.lower() == "rtsp":
                safe_ip_address = parsed.hostname
        except ValueError:
            safe_ip_address = None

    return dict(
        id=c.id,
        name=c.name,
        ip_address=safe_ip_address,
        username=None,
        onvif_port=c.onvif_port,
        connection_configured=configured,
        rtsp_configured=configured,  # Compatibility alias for existing frontend consumers.
        last_test_status=c.last_test_status,
        last_tested_at=c.last_tested_at.isoformat(timespec="seconds") if c.last_tested_at else None,
        last_test_error=c.last_test_error,
    )


@router.get("")
def list_cameras():
    for camera_no in range(1, 6):
        ensure_camera(f"CAM-{camera_no:02d}", f"Impregnation Camera {camera_no}")
    with session_scope() as s:
        return [_cam_dict(c) for c in s.query(Camera).order_by(Camera.id).all()]


@router.put("/{cid}")
def put_camera(cid: str, body: CameraBody):
    credential_update = (
        body.ip_address is not None
        or body.username is not None
        or (body.password is not None and bool(body.password))
        or body.onvif_port is not None
    )
    if body.clear_credentials and (credential_update or body.rtsp_url is not None):
        raise HTTPException(422, "Clear credentials cannot be combined with configuration changes")

    ensure_camera(cid, body.name)
    with session_scope() as s:
        c = s.get(Camera, cid)
        if c is None:
            raise HTTPException(404, "Camera not found")

        if body.name is not None and body.name.strip():
            c.name = body.name.strip()

        if body.clear_credentials:
            c.ip_address = None
            c.username = None
            c.password_encrypted = None
            c.onvif_port = None
            c.rtsp_url = None
            c.last_test_status = None
            c.last_tested_at = None
            c.last_test_error = None
        elif credential_update:
            address = body.ip_address if body.ip_address is not None else c.ip_address
            username = body.username if body.username is not None else c.username
            encrypted = c.password_encrypted

            if body.password:
                encrypted = encrypt_camera_password(body.password)

            if not address or not username or not encrypted:
                raise HTTPException(
                    422,
                    "IP address, username and password are required for initial camera configuration",
                )

            c.ip_address = validate_camera_address(address)
            c.username = username.strip()
            if not c.username:
                raise HTTPException(422, "Camera username cannot be empty")
            c.password_encrypted = encrypted
            c.onvif_port = validate_onvif_port(body.onvif_port or c.onvif_port or 80)
            c.rtsp_url = None
            c.last_test_status = None
            c.last_tested_at = None
            c.last_test_error = None
        elif body.rtsp_url is not None:
            c.rtsp_url = body.rtsp_url.strip() or None
            c.last_test_status = None
            c.last_tested_at = None
            c.last_test_error = None

        return _cam_dict(c)


def grab_live_frame(cid: str):
    with session_scope() as s:
        c = s.get(Camera, cid)
        if c is None:
            raise HTTPException(404, "Camera not found")
        source = resolve_camera_stream(c)

    cap = None
    try:
        cap = cv2.VideoCapture(source, cv2.CAP_FFMPEG)
        if not cap.isOpened():
            raise HTTPException(502, "Camera stream could not be opened")
        ok, frame = cap.read()
        if not ok or frame is None:
            raise HTTPException(502, "Camera stream opened but no frame was received")
        return frame
    finally:
        if cap is not None:
            cap.release()


def _record_test(cid: str, status: str, error: str | None = None):
    with session_scope() as s:
        c = s.get(Camera, cid)
        if c is not None:
            c.last_tested_at = datetime.utcnow()
            c.last_test_status = status
            c.last_test_error = error


@router.post("/{cid}/test")
def test_camera(cid: str):
    try:
        frame = grab_live_frame(cid)
    except HTTPException as exc:
        safe_error = str(exc.detail)
        _record_test(cid, "FAILED", safe_error)
        raise
    except Exception:
        _record_test(cid, "FAILED", "Camera connection test failed")
        raise HTTPException(502, "Camera connection test failed")

    _record_test(cid, "ONLINE", None)
    return dict(ok=True, width=frame.shape[1], height=frame.shape[0])


@router.get("/{cid}/snapshot")
def camera_snapshot(cid: str):
    frame = grab_live_frame(cid)
    ok, jpg = cv2.imencode(".jpg", frame)
    if not ok:
        raise HTTPException(500, "Could not encode camera snapshot")
    return Response(
        jpg.tobytes(),
        media_type="image/jpeg",
        headers={
            "X-Frame-Width": str(frame.shape[1]),
            "X-Frame-Height": str(frame.shape[0]),
            "Access-Control-Expose-Headers": "X-Frame-Width, X-Frame-Height",
        },
    )


@router.get("/{cid}/zones")
def get_zones(cid: str):
    ensure_camera(cid)
    return dict(camera_id=cid, zones=list_zone_rows(cid))


@router.put("/{cid}/zones")
def put_zones(cid: str, body: ZonesPayload):
    if body.frame_width <= 0 or body.frame_height <= 0:
        raise HTTPException(400, "Invalid frame size")
    for zone in body.zones:
        for x, y in zone.points:
            if not (-5 <= x <= body.frame_width + 5 and -5 <= y <= body.frame_height + 5):
                raise HTTPException(400, f"Zone {zone.zone_id} has a point outside the frame")
    save_zones(cid, [zone.model_dump() for zone in body.zones], body.frame_width, body.frame_height)
    return dict(camera_id=cid, zones=list_zone_rows(cid))
