"""Zone persistence. Zones are restored from the DB on every start; nothing is hardcoded."""
from __future__ import annotations
from ..database.models import Camera, ZoneConfig
from ..database.session import session_scope
from .geometry import Zone, ZoneSet

# Default zone *definitions* (name/process/colour). Polygons are always user drawn.
ZONE_TEMPLATES = [
    dict(zone_id="Z1", name="VIP Tank", process="VIP Process", seq=1, color="#3b82f6"),
    dict(zone_id="Z2", name="Drain Tank 1", process="Draining", seq=2, color="#f59e0b"),
    dict(zone_id="Z3", name="Drain Tank 2", process="Draining", seq=3, color="#a855f7"),
    dict(zone_id="Z4", name="Cold Water Tank", process="Cold Water Washing", seq=4, color="#06b6d4"),
]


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
            out.append({**t, "points": [], "frame_width": 0, "frame_height": 0})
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
