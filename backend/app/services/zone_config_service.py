"""Global LIVE zone configuration service.

Owns the versioned zone polygon workflow for the five Global LIVE cameras:

  CAM-01: Z1 VIP Tank, Z2 Drain Tank 1
  CAM-02: Z3 Drain Tank 2
  CAM-03: Z4 Cold Water 1
  CAM-04: Z5 Hot Water 1
  CAM-05: Z6 Cold Water 2, Z7 Hot Water 2

Design rules:
  * One ACTIVE row per (camera_id, zone_id) in global_live_zone_configs - duplicate active
    configurations for the same pair are impossible by construction (UniqueConstraint).
  * Every save archives the previous row into global_live_zone_config_history and stores the
    new version - historical versions are never modified.
  * Camera-zone ownership is enforced by the persistent assignment table plus runtime checks.
  * Polygon points are stored in ORIGINAL frame pixel coordinates; every point is validated
    to lie inside the stored frame boundaries.
  * Camera credentials (RTSP/ONVIF passwords) never leave the backend - this service never
    touches them.
  * The legacy Video Analysis zone_configs table is NOT touched.
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from fastapi import HTTPException
from sqlalchemy import inspect, text

from ..core.time_utils import utc_now
from ..database.models import Camera, User
from ..database.global_live_models import (
    GlobalLiveZoneConfig,
    GlobalLiveZoneConfigHistory,
    GlobalLiveCameraZoneAssignment,
)
from ..database.session import session_scope
from ..zones.store import CAMERA_ZONE_MAP, ZONE_DEFINITIONS, zones_for_camera

MIN_POLYGON_POINTS = 3
LEGACY_HISTORY_COLUMNS = {
    "config_version",
    "previous_points",
    "current_points",
    "action",
    "change_reason",
    "frame_source",
    "frame_reference",
    "frame_metadata",
    "changed_by_user_id",
    "changed_by_username",
    "changed_at",
}


def _uses_legacy_history_schema(session) -> bool:
    columns = {column["name"] for column in inspect(session.get_bind()).get_columns(
        "global_live_zone_config_history"
    )}
    return LEGACY_HISTORY_COLUMNS.issubset(columns)


def _insert_legacy_history(
    session,
    *,
    camera_id: str,
    zone_id: str,
    version: int,
    previous_points: list[list[float]] | None,
    current_points: list[list[float]] | None,
    frame_width: int,
    frame_height: int,
    action: str,
    reason: str,
    current_user: User | None,
) -> None:
    session.execute(
        text(
            """
            INSERT INTO global_live_zone_config_history (
                camera_id, zone_id, config_version, previous_points, current_points,
                frame_width, frame_height, action, change_reason, frame_source,
                frame_reference, frame_metadata, changed_by_user_id,
                changed_by_username, changed_at
            ) VALUES (
                :camera_id, :zone_id, :version, :previous_points, :current_points,
                :frame_width, :frame_height, :action, :reason, '', '', '{}',
                :user_id, :username, :changed_at
            )
            """
        ),
        {
            "camera_id": camera_id,
            "zone_id": zone_id,
            "version": version,
            "previous_points": json.dumps(previous_points) if previous_points is not None else None,
            "current_points": json.dumps(current_points) if current_points is not None else None,
            "frame_width": frame_width,
            "frame_height": frame_height,
            "action": action,
            "reason": reason,
            "user_id": current_user.id if current_user else None,
            "username": (current_user.username or "") if current_user else "",
            "changed_at": utc_now(),
        },
    )


def _json_points(value) -> list[list[float]]:
    if isinstance(value, str):
        value = json.loads(value)
    return [[float(point[0]), float(point[1])] for point in (value or [])]


def _legacy_history_row_dict(row) -> dict:
    definition = ZONE_DEFINITIONS.get(row["zone_id"], {})
    current_points = _json_points(row["current_points"])
    previous_points = _json_points(row["previous_points"])
    changed_at = row["changed_at"]
    if isinstance(changed_at, datetime):
        changed_at = changed_at.isoformat(timespec="seconds")
    return dict(
        camera_id=row["camera_id"],
        zone_id=row["zone_id"],
        version=int(row["config_version"]),
        name=definition.get("name", row["zone_id"]),
        process=definition.get("process", ""),
        seq=int(definition.get("seq", 0)),
        color=definition.get("color", "#64748b"),
        points=current_points or previous_points,
        frame_width=int(row["frame_width"]),
        frame_height=int(row["frame_height"]),
        created_at=changed_at,
        archived_at=None,
        archived_by_user_id=row["changed_by_user_id"],
        archived_by_username=row["changed_by_username"],
        reason=row["change_reason"] or row["action"],
    )


def _zone_row_dict(row: GlobalLiveZoneConfig) -> dict:
    return dict(
        camera_id=row.camera_id,
        zone_id=row.zone_id,
        name=row.name,
        process=row.process,
        seq=row.seq,
        color=row.color,
        points=[[float(p[0]), float(p[1])] for p in (row.points or [])],
        frame_width=int(row.frame_width),
        frame_height=int(row.frame_height),
        version=int(row.version),
        is_active=bool(row.is_active),
        created_at=row.created_at.isoformat(timespec="seconds") if row.created_at else None,
        updated_at=row.updated_at.isoformat(timespec="seconds") if row.updated_at else None,
    )


def _history_row_dict(row: GlobalLiveZoneConfigHistory) -> dict:
    return dict(
        camera_id=row.camera_id,
        zone_id=row.zone_id,
        version=int(row.version),
        name=row.name,
        process=row.process,
        seq=row.seq,
        color=row.color,
        points=[[float(p[0]), float(p[1])] for p in (row.points or [])],
        frame_width=int(row.frame_width),
        frame_height=int(row.frame_height),
        created_at=row.created_at.isoformat(timespec="seconds") if row.created_at else None,
        archived_at=row.archived_at.isoformat(timespec="seconds") if row.archived_at else None,
        archived_by_user_id=row.archived_by_user_id,
        archived_by_username=row.archived_by_username,
        reason=row.reason,
    )


def ensure_camera_zone_assignments() -> None:
    """Seed the persistent camera-zone ownership table (idempotent). Called at startup."""
    assignments = [(cam, zid) for cam, zids in CAMERA_ZONE_MAP.items() for zid in zids]
    with session_scope() as s:
        existing = {
            (r.camera_id, r.zone_id)
            for r in s.query(GlobalLiveCameraZoneAssignment).all()
        }
        for camera_id, zone_id in assignments:
            if (camera_id, zone_id) not in existing:
                s.add(
                    GlobalLiveCameraZoneAssignment(
                        camera_id=camera_id,
                        zone_id=zone_id,
                        is_active=True,
                        assigned_by_username="system",
                    )
                )
        # Zone definitions may have changed on older deployments: keep names/process/seq/color
        # in sync for zones that already have a saved configuration.
        for row in s.query(GlobalLiveZoneConfig).all():
            definition = ZONE_DEFINITIONS.get(row.zone_id)
            if definition and (
                row.name != definition["name"]
                or row.process != definition["process"]
                or row.seq != definition["seq"]
                or row.color != definition["color"]
            ):
                row.name = definition["name"]
                row.process = definition["process"]
                row.seq = int(definition["seq"])
                row.color = definition["color"]


def get_assignments() -> list[dict]:
    """Camera -> assigned zones (ownership map), for the Zone Setup camera cards."""
    with session_scope() as s:
        rows = (
            s.query(GlobalLiveCameraZoneAssignment)
            .order_by(GlobalLiveCameraZoneAssignment.camera_id, GlobalLiveCameraZoneAssignment.zone_id)
            .all()
        )
    if not rows:
        # Fallback before first startup seed: return the hard-coded map so the UI is never empty.
        return [
            dict(camera_id=cid, zone_id=zid, is_active=True)
            for cid, zids in CAMERA_ZONE_MAP.items()
            for zid in zids
        ]
    return [dict(camera_id=r.camera_id, zone_id=r.zone_id, is_active=bool(r.is_active)) for r in rows]


def get_cameras_with_zones() -> list[dict]:
    """Return all assigned cameras and zone configuration with one scoped DB session."""
    with session_scope() as s:
        assignment_rows = (
            s.query(GlobalLiveCameraZoneAssignment)
            .order_by(GlobalLiveCameraZoneAssignment.camera_id, GlobalLiveCameraZoneAssignment.zone_id)
            .all()
        )
        if assignment_rows:
            camera_ids = sorted({row.camera_id for row in assignment_rows})
            assignments_by_camera: dict[str, dict[str, bool]] = {}
            for row in assignment_rows:
                assignments_by_camera.setdefault(row.camera_id, {})[row.zone_id] = bool(row.is_active)
        else:
            camera_ids = sorted(CAMERA_ZONE_MAP)
            assignments_by_camera = {
                camera_id: {zone_id: True for zone_id in zone_ids}
                for camera_id, zone_ids in CAMERA_ZONE_MAP.items()
            }

        cameras = {
            row.id: row
            for row in s.query(Camera).filter(Camera.id.in_(camera_ids)).all()
        } if camera_ids else {}
        missing_camera = next((camera_id for camera_id in camera_ids if camera_id not in cameras), None)
        if missing_camera is not None:
            raise HTTPException(status_code=404, detail="Camera not found")

        saved_by_camera: dict[str, dict[str, GlobalLiveZoneConfig]] = {}
        if camera_ids:
            for row in s.query(GlobalLiveZoneConfig).filter(
                GlobalLiveZoneConfig.camera_id.in_(camera_ids)
            ).all():
                saved_by_camera.setdefault(row.camera_id, {})[row.zone_id] = row

        result = []
        for camera_id in camera_ids:
            camera = cameras[camera_id]
            configured = bool(
                camera.ip_address and camera.username and camera.password_encrypted
            ) or bool(camera.rtsp_url)
            saved_rows = saved_by_camera.get(camera_id, {})
            assignments = assignments_by_camera.get(camera_id, {})
            zones = []
            for zone_id in zones_for_camera(camera_id):
                definition = _zone_def_map(camera_id).get(zone_id, {})
                row = saved_rows.get(zone_id)
                zones.append({
                    "zone_id": zone_id,
                    "name": definition.get("name", zone_id),
                    "process": definition.get("process", ""),
                    "seq": int(definition.get("seq", 0)),
                    "color": definition.get("color", "#64748b"),
                    "assigned": bool(assignments.get(zone_id, True)),
                    "saved": bool(row is not None and len(row.points or []) >= MIN_POLYGON_POINTS),
                    "points": [[float(point[0]), float(point[1])] for point in row.points] if row else [],
                    "frame_width": int(row.frame_width) if row else 0,
                    "frame_height": int(row.frame_height) if row else 0,
                    "version": int(row.version) if row else 0,
                    "is_active": bool(row.is_active) if row else False,
                })
            zones.sort(key=lambda zone: zone["seq"])
            result.append({
                "camera_id": camera_id,
                "name": camera.name,
                "connection_configured": configured,
                "zones": zones,
            })
        return result


def _zone_def_map(camera_id: str) -> dict[str, dict]:
    """Zone definitions for the zones assigned to a camera, ordered by seq."""
    out: dict[str, dict] = {}
    for zone_id in zones_for_camera(camera_id):
        definition = ZONE_DEFINITIONS.get(zone_id)
        if definition:
            out[zone_id] = dict(definition)
    return out


def get_camera_with_zones(camera_id: str) -> dict:
    """Return a camera with its assigned zones, including saved configuration state."""
    with session_scope() as s:
        camera = s.get(Camera, camera_id)
        if camera is None:
            raise HTTPException(status_code=404, detail="Camera not found")

        configured = bool(camera.ip_address and camera.username and camera.password_encrypted) or bool(
            camera.rtsp_url
        )

        saved_rows = {
            r.zone_id: r
            for r in s.query(GlobalLiveZoneConfig).filter_by(camera_id=camera_id).all()
        }
        assignments = {
            r.zone_id: r.is_active
            for r in s.query(GlobalLiveCameraZoneAssignment).filter_by(camera_id=camera_id).all()
        }

    zones = []
    for zone_id in zones_for_camera(camera_id):
        definition = _zone_def_map(camera_id).get(zone_id, {})
        row = saved_rows.get(zone_id)
        zones.append(
            dict(
                zone_id=zone_id,
                name=definition.get("name", zone_id),
                process=definition.get("process", ""),
                seq=int(definition.get("seq", 0)),
                color=definition.get("color", "#64748b"),
                assigned=bool(assignments.get(zone_id, True)),
                saved=bool(row is not None and len(row.points or []) >= MIN_POLYGON_POINTS),
                points=([ [float(p[0]), float(p[1])] for p in row.points ] if row else []),
                frame_width=int(row.frame_width) if row else 0,
                frame_height=int(row.frame_height) if row else 0,
                version=int(row.version) if row else 0,
                is_active=bool(row.is_active) if row else False,
            )
        )
    zones.sort(key=lambda z: z["seq"])

    return dict(
        camera_id=camera_id,
        name=camera.name,
        connection_configured=configured,
        zones=zones,
    )


def validate_polygon_points(points: list[Any], frame_width: int, frame_height: int) -> list[list[float]]:
    """Validate and normalize polygon points. Points must lie inside the original frame."""
    if frame_width <= 0 or frame_height <= 0:
        raise HTTPException(status_code=400, detail="Invalid frame dimensions")
    if not isinstance(points, list) or len(points) < MIN_POLYGON_POINTS:
        raise HTTPException(
            status_code=400,
            detail=f"A polygon needs at least {MIN_POLYGON_POINTS} points ({len(points) if isinstance(points, list) else 0} given)",
        )
    cleaned: list[list[float]] = []
    seen: set[tuple[float, float]] = set()
    for index, pt in enumerate(points):
        if not isinstance(pt, (list, tuple)) or len(pt) != 2:
            raise HTTPException(status_code=400, detail=f"Point {index} is not an [x, y] coordinate")
        x, y = float(pt[0]), float(pt[1])
        if not (0.0 <= x <= frame_width and 0.0 <= y <= frame_height):
            raise HTTPException(
                status_code=400,
                detail=f"Point {index} ({x}, {y}) is outside the frame {frame_width}x{frame_height}",
            )
        key = (round(x, 4), round(y, 4))
        if key in seen:
            raise HTTPException(status_code=400, detail=f"Duplicate polygon coordinate at point {index}")
        seen.add(key)
        cleaned.append([round(x, 4), round(y, 4)])
    if len(cleaned) >= 3:
        twice_area = 0.0
        for index, (x1, y1) in enumerate(cleaned):
            x2, y2 = cleaned[(index + 1) % len(cleaned)]
            twice_area += x1 * y2 - x2 * y1
        if abs(twice_area) < 0.0001:
            raise HTTPException(status_code=400, detail="The polygon has zero area")
    return cleaned


def get_zone_config(camera_id: str, zone_id: str) -> dict | None:
    """Active (latest) zone configuration for a camera-zone pair, or None."""
    with session_scope() as s:
        row = (
            s.query(GlobalLiveZoneConfig)
            .filter_by(camera_id=camera_id, zone_id=zone_id, is_active=True)
            .one_or_none()
        )
    return _zone_row_dict(row) if row else None


def save_zone_config(
    camera_id: str,
    zone_id: str,
    payload: dict,
    current_user: User | None,
) -> dict:
    """Save (versioned) a zone polygon configuration.

    Ownership: the zone must be assigned to this camera. Validation: at least 3 points, every
    point inside the original frame. Creates a new configuration version; the previous active
    row is archived to history and replaced - never overwritten in place.
    """
    if zone_id not in zones_for_camera(camera_id):
        raise HTTPException(
            status_code=400, detail=f"Zone {zone_id} is not assigned to camera {camera_id}"
        )

    points = validate_polygon_points(
        payload.get("points", []), int(payload["frame_width"]), int(payload["frame_height"])
    )

    definition = ZONE_DEFINITIONS.get(zone_id, {})
    actor_id = current_user.id if current_user else None
    actor_name = (current_user.username or "") if current_user else ""

    with session_scope() as s:
        legacy_history = _uses_legacy_history_schema(s)
        camera = s.get(Camera, camera_id)
        if camera is None:
            raise HTTPException(status_code=404, detail="Camera not found")

        assignment = (
            s.query(GlobalLiveCameraZoneAssignment)
            .filter_by(camera_id=camera_id, zone_id=zone_id, is_active=True)
            .one_or_none()
        )
        if assignment is None:
            raise HTTPException(
                status_code=403,
                detail=f"Zone {zone_id} is not assigned to camera {camera_id}",
            )

        existing = (
            s.query(GlobalLiveZoneConfig)
            .filter_by(camera_id=camera_id, zone_id=zone_id, is_active=True)
            .one_or_none()
        )
        previous_points = None

        if existing is not None:
            previous_points = _json_points(existing.points)
            # Archive the historical version before it is replaced (never modified in place),
            # then remove the old active row so the new version can be inserted without
            # violating the (camera_id, zone_id) uniqueness constraint.
            if not legacy_history:
                s.add(
                    GlobalLiveZoneConfigHistory(
                        camera_id=existing.camera_id,
                        zone_id=existing.zone_id,
                        version=int(existing.version),
                        name=existing.name,
                        process=existing.process,
                        seq=existing.seq,
                        color=existing.color,
                        points=existing.points,
                        frame_width=existing.frame_width,
                        frame_height=existing.frame_height,
                        created_at=existing.created_at,
                        archived_at=utc_now(),
                        archived_by_user_id=actor_id,
                        archived_by_username=actor_name,
                        reason="replaced",
                    )
                )
            s.delete(existing)
            s.flush()
            new_version = int(existing.version) + 1
        else:
            new_version = 1

        row = GlobalLiveZoneConfig(
            camera_id=camera_id,
            zone_id=zone_id,
            name=payload.get("name") or definition.get("name", zone_id),
            process=payload.get("process") or definition.get("process", ""),
            seq=int(payload.get("seq") or definition.get("seq", 0)),
            color=payload.get("color") or definition.get("color", "#22c55e"),
            points=points,
            frame_width=int(payload["frame_width"]),
            frame_height=int(payload["frame_height"]),
            version=new_version,
            is_active=True,
        )
        s.add(row)
        s.flush()
        s.refresh(row)

        if legacy_history:
            config_columns = {
                column["name"]
                for column in inspect(s.get_bind()).get_columns("global_live_zone_configs")
            }
            legacy_updates = {}
            if "config_version" in config_columns:
                legacy_updates["config_version"] = int(row.version)
            if "active" in config_columns:
                legacy_updates["active"] = True
            if legacy_updates:
                assignments = ", ".join(f"{column} = :{column}" for column in legacy_updates)
                s.execute(
                    text(f"UPDATE global_live_zone_configs SET {assignments} WHERE pk = :pk"),
                    {**legacy_updates, "pk": row.pk},
                )
            _insert_legacy_history(
                s,
                camera_id=row.camera_id,
                zone_id=row.zone_id,
                version=int(row.version),
                previous_points=previous_points,
                current_points=_json_points(row.points),
                frame_width=int(row.frame_width),
                frame_height=int(row.frame_height),
                action="SAVE" if previous_points is None else "UPDATE",
                reason="saved",
                current_user=current_user,
            )
        else:
            # Every saved version is also recorded in the append-only history.
            s.add(
                GlobalLiveZoneConfigHistory(
                    camera_id=row.camera_id,
                    zone_id=row.zone_id,
                    version=int(row.version),
                    name=row.name,
                    process=row.process,
                    seq=row.seq,
                    color=row.color,
                    points=row.points,
                    frame_width=row.frame_width,
                    frame_height=row.frame_height,
                    created_at=row.created_at,
                    archived_at=None,
                    archived_by_user_id=actor_id,
                    archived_by_username=actor_name,
                    reason="saved",
                )
            )

    try:
        from ..websocket.hub import hub

        hub.publish(
            {
                "type": "zone_config",
                "camera_id": camera_id,
                "zone_id": zone_id,
                "version": new_version,
            }
        )
    except Exception:
        pass  # WebSocket is best-effort; the polling path keeps every client in sync

    return get_zone_config(camera_id, zone_id)


def clear_zone_config(camera_id: str, zone_id: str, current_user: User | None) -> dict:
    """Deactivate/clear a saved zone configuration (archived to history first)."""
    if zone_id not in zones_for_camera(camera_id):
        raise HTTPException(
            status_code=400, detail=f"Zone {zone_id} is not assigned to camera {camera_id}"
        )

    actor_id = current_user.id if current_user else None
    actor_name = (current_user.username or "") if current_user else ""

    with session_scope() as s:
        row = (
            s.query(GlobalLiveZoneConfig)
            .filter_by(camera_id=camera_id, zone_id=zone_id, is_active=True)
            .one_or_none()
        )
        if row is None:
            return dict(camera_id=camera_id, zone_id=zone_id, cleared=True, version=0)
        if _uses_legacy_history_schema(s):
            _insert_legacy_history(
                s,
                camera_id=row.camera_id,
                zone_id=row.zone_id,
                version=int(row.version),
                previous_points=_json_points(row.points),
                current_points=None,
                frame_width=int(row.frame_width),
                frame_height=int(row.frame_height),
                action="CLEAR",
                reason="cleared",
                current_user=current_user,
            )
        else:
            s.add(
                GlobalLiveZoneConfigHistory(
                    camera_id=row.camera_id,
                    zone_id=row.zone_id,
                    version=int(row.version),
                    name=row.name,
                    process=row.process,
                    seq=row.seq,
                    color=row.color,
                    points=row.points,
                    frame_width=row.frame_width,
                    frame_height=row.frame_height,
                    created_at=row.created_at,
                    archived_at=utc_now(),
                    archived_by_user_id=actor_id,
                    archived_by_username=actor_name,
                    reason="cleared",
                )
            )
        s.delete(row)
    return dict(camera_id=camera_id, zone_id=zone_id, cleared=True)


def list_zone_config_history(camera_id: str, zone_id: str) -> list[dict]:
    """All saved versions of a camera-zone configuration, newest first."""
    if zone_id not in zones_for_camera(camera_id):
        raise HTTPException(
            status_code=400, detail=f"Zone {zone_id} is not assigned to camera {camera_id}"
        )
    with session_scope() as s:
        if _uses_legacy_history_schema(s):
            rows = s.execute(
                text(
                    """
                    SELECT camera_id, zone_id, config_version, previous_points, current_points,
                           frame_width, frame_height, action, change_reason,
                           changed_by_user_id, changed_by_username, changed_at
                    FROM global_live_zone_config_history
                    WHERE camera_id = :camera_id AND zone_id = :zone_id
                    ORDER BY config_version DESC, changed_at DESC
                    """
                ),
                {"camera_id": camera_id, "zone_id": zone_id},
            ).mappings().all()
            return [_legacy_history_row_dict(row) for row in rows]
        rows = (
            s.query(GlobalLiveZoneConfigHistory)
            .filter_by(camera_id=camera_id, zone_id=zone_id)
            .order_by(GlobalLiveZoneConfigHistory.version.desc())
            .all()
        )
    return [_history_row_dict(r) for r in rows]


def get_active_overlays() -> list[dict]:
    """All active zone configurations, for the Global LIVE monitoring overlays."""
    with session_scope() as s:
        rows = (
            s.query(GlobalLiveZoneConfig)
            .filter_by(is_active=True)
            .order_by(GlobalLiveZoneConfig.camera_id, GlobalLiveZoneConfig.seq)
            .all()
        )
    return [_zone_row_dict(r) for r in rows]
