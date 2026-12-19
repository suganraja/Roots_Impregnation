"""Zone persistence. Zones are restored from the DB on every start; nothing is hardcoded."""
from __future__ import annotations
from ..database.models import Camera, ZoneConfig
from ..database.session import session_scope
from .geometry import Zone, ZoneSet

# Factory zone definitions (name/process/colour/capacity). Polygons are always user drawn.
# Zone set per RCPL Global LIVE camera-zone mapping:
#   CAM-01: Z1, Z2   |   CAM-02: Z3   |   CAM-03: Z4   |   CAM-04: Z5   |   CAM-05: Z6, Z7
ZONE_TEMPLATES = [
    dict(zone_id="Z1", name="VIP Tank", process="VIP Process", seq=1, color="#EF4444", capacity=2),
    dict(zone_id="Z2", name="Drain Tank 1", process="Draining", seq=2, color="#F97316", capacity=1),
    dict(zone_id="Z3", name="Drain Tank 2", process="Draining", seq=3, color="#EAB308", capacity=1),
    dict(zone_id="Z4", name="Cold Water 1", process="Cold Water Washing", seq=4, color="#22C55E", capacity=1),
    dict(zone_id="Z5", name="Hot Water 1", process="Hot Water Washing", seq=5, color="#3B82F6", capacity=1),
    dict(zone_id="Z6", name="Cold Water 2", process="Cold Water Washing (standby)", seq=6, color="#A855F7", capacity=1),
    dict(zone_id="Z7", name="Hot Water 2", process="Hot Water Washing (standby)", seq=7, color="#EC4899", capacity=1),
]

ZONE_DEFINITIONS = {t["zone_id"]: t for t in ZONE_TEMPLATES}

# Persistent camera-zone ownership (mirrored in the global_live_camera_zone_assignments table).
# Each camera displays and configures ONLY its assigned zones.
CAMERA_ZONE_MAP: dict[str, list[str]] = {
    "CAM-01": ["Z1", "Z2"],
    "CAM-02": ["Z3"],
    "CAM-03": ["Z4"],
    "CAM-04": ["Z5"],
    "CAM-05": ["Z6", "Z7"],
}


def zones_for_camera(camera_id: str) -> list[str]:
    return list(CAMERA_ZONE_MAP.get(camera_id, []))


def zone_definition(zone_id: str) -> dict | None:
    return ZONE_DEFINITIONS.get(zone_id)


def ensure_camera(camera_id: str, name: str | None = None):
    with session_scope() as s:
        if not s.get(Camera, camera_id):
            s.add(Camera(id=camera_id, name=name or camera_id))


def load_zone_set(camera_id: str) -> ZoneSet:
    with session_scope() as s:
        rows = s.query(ZoneConfig).filter_by(camera_id=camera_id).all()
        return ZoneSet([Zone(r.zone_id, r.name, r.process, r.seq, r.color, r.points,
                             r.frame_width, r.frame_height) for r in rows])


def list_zone_rows(camera_id: str) -> list[dict]:
    """All configured zones plus templates for zones not drawn yet."""
    with session_scope() as s:
        rows = {r.zone_id: r for r in s.query(ZoneConfig).filter_by(camera_id=camera_id).all()}
    out = []
    for t in ZONE_TEMPLATES:
        r = rows.pop(t["zone_id"], None)
        if r:
            out.append(dict(zone_id=r.zone_id, name=r.name, process=r.process, seq=r.seq, color=r.color,
                            points=r.points, frame_width=r.frame_width, frame_height=r.frame_height))
        else:
            out.append(dict(
                zone_id=t["zone_id"],
                name=t["name"],
                process=t["process"],
                seq=t["seq"],
                color=t["color"],
                points=[],
                frame_width=0,
                frame_height=0,
            ))
    for r in rows.values():   # future zones beyond Z4
        out.append(dict(zone_id=r.zone_id, name=r.name, process=r.process, seq=r.seq, color=r.color,
                        points=r.points, frame_width=r.frame_width, frame_height=r.frame_height))
    return sorted(out, key=lambda z: z["seq"])


def save_zones(camera_id: str, zones: list[dict], frame_width: int, frame_height: int):
    ensure_camera(camera_id)
    with session_scope() as s:
        existing = {r.zone_id: r for r in s.query(ZoneConfig).filter_by(camera_id=camera_id).all()}
        seen = set()
        for z in zones:
            pts = [[float(p[0]), float(p[1])] for p in z.get("points", [])]
            if len(pts) < 3:
                continue
            seen.add(z["zone_id"])
            row = existing.get(z["zone_id"])
            if row is None:
                row = ZoneConfig(camera_id=camera_id, zone_id=z["zone_id"])
                s.add(row)
            row.name = z["name"]
            row.process = z.get("process", "")
            row.seq = int(z["seq"])
            row.color = z.get("color", "#22c55e")
            row.points = pts
            row.frame_width = int(frame_width)
            row.frame_height = int(frame_height)
        for zid, row in existing.items():   # zone cleared in the editor => delete
            if zid not in seen and any(zz["zone_id"] == zid for zz in zones):
                s.delete(row)
