"""ONE report format used everywhere (live table, Batches page, Dashboard, Excel, /api/report):

    Batch ID | Basket ID | Zone name | Entry time | Exit time | Actual time | Total Duration | Tracking | Status

* Batch ID  : BATCH-YYYYMMDD-NNN  - the baskets that go through VIP, Drain 1, Drain 2, Cold water ... together.
* Basket ID : RCPL-YYYYMMDD-NNNN  - ONE physical basket; the same ID in every tank.
* One row per basket per tank visit. Actual time = time spent in THAT tank, Total Duration = whole process of the basket.

Pure functions on plain dicts (no DB / no FastAPI) so the live session and the stored records share one code path.
"""
from __future__ import annotations

COLUMNS = [("batch_id", "Batch ID"), ("basket_id", "Basket ID"),
           ("zone_name", "Zone name"), ("last_processed_tank", "Last Processed Tank"),
           ("reached_final_tank", "Entered configured process zone"), ("entry_at", "Entry time"),
           ("exit_at", "Exit time"), ("actual_s", "Actual time"), ("total_s", "Total Duration"),
           ("tracking", "Tracking"), ("status", "Status")]

PROCESS_ZONE_IDS = {"Z4", "Z5", "Z6", "Z7"}
TRACK_HIDDEN = "hidden / occluded (kept alive)"
TRACK_DONE = "completed"


def hms(sec) -> str:
    if sec is None:
        return ""
    sec = int(round(max(0.0, sec)))
    return f"{sec // 3600:02d}:{sec % 3600 // 60:02d}:{sec % 60:02d}"


def tracking_text(track_id, hidden: bool, finished: bool) -> str:
    if finished:
        return TRACK_DONE
    if hidden or track_id is None:
        return TRACK_HIDDEN
    return f"track #{track_id}"


def journey_fields(visits: list[dict]) -> dict:
    """Derive the last tank and whether a configured Z4-Z7 process zone was entered."""
    visits = visits or []
    last = max(visits, key=lambda v: (v.get("entry_at") or "", v.get("visit_no") or 0), default=None)
    return {
        "last_processed_zone": last.get("zone_id") if last else None,
        "last_processed_tank": last.get("zone_name") if last else None,
        "reached_final_tank": any(v.get("zone_id") in PROCESS_ZONE_IDS for v in visits),
    }


def from_snapshot(s: dict) -> dict:
    """Engine live snapshot -> the common basket-record shape."""
    visits = s["visits"]
    return dict(basket_id=s["basket_id"], batch_id=s["batch_id"], basket_no=s["basket_no"], status=s["status"],
                total_s=s["total_elapsed_s"], finished=s["finished"],
                tracking=tracking_text(s["track_id"], s["hidden"], s["finished"]),
                visits=visits, **journey_fields(visits))


def apply_live(d: dict, live: dict) -> dict:
    """Overlay the running analysis (timers that are still ticking, tracking state) on a stored basket record."""
    l = live.get(d["basket_id"])
    d["live"] = None
    if l and not d["finished"]:
        d["live"] = dict(zone=l["zone"], zone_elapsed_s=l["zone_elapsed_s"], total_elapsed_s=l["total_elapsed_s"],
                         hidden=l["hidden"])
        d["total_duration_s"] = d["total_s"] = l["total_elapsed_s"]
        d["visits"] = l["visits"]
        d.update(journey_fields(d["visits"]))
        d["tracking"] = tracking_text(l["track_id"], l["hidden"], False)
    elif d.get("visits") is not None:
        d.update(journey_fields(d["visits"]))
    return d


def flatten(baskets: list[dict]) -> list[dict]:
    """Basket records -> report rows (one per basket per tank visit; a basket with no visit yet still gets one row)."""
    rows = []
    for b in sorted(baskets, key=lambda x: (x.get("batch_id") or "~", x.get("basket_no") or 0, x.get("basket_id") or "")):
        journey = journey_fields(b.get("visits") or [])
        base = dict(batch_id=b.get("batch_id") or "—", basket_id=b["basket_id"], total_s=b.get("total_s"),
                    last_processed_tank=journey["last_processed_tank"] or "—",
                    reached_final_tank="Yes" if journey["reached_final_tank"] else "No",
                    tracking=b.get("tracking") or "", status=b.get("status") or "")
        vs = b.get("visits") or []
        if not vs:
            rows.append(dict(base, zone_id=None, zone_name="—", visit_no=None, entry_at=None, exit_at=None,
                             actual_s=None, running=False))
        for v in vs:
            rows.append(dict(base, zone_id=v["zone_id"], zone_name=v["zone_name"], visit_no=v.get("visit_no"),
                             entry_at=v["entry_at"], exit_at=v["exit_at"], actual_s=v["actual_s"],
                             running=bool(v.get("running"))))
    return rows


def group_status(statuses: list[str], finished: list[bool]) -> str:
    if not all(finished):
        return "ACTIVE"
    if "INCOMPLETE" in statuses:
        return "INCOMPLETE"
    return "COMPLETED"


def batch_summary(baskets: list[dict]) -> list[dict]:
    """One line per Batch ID: its baskets, start, end and total time. A batch is finished only when ALL its baskets
    have left the last tank."""
    groups: dict = {}
    for b in baskets:
        groups.setdefault(b.get("batch_id") or "—", []).append(b)
    out = []
    for gid, bs in groups.items():
        starts = [b["start_at"] for b in bs if b.get("start_at")]
        ends = [b["end_at"] for b in bs if b.get("end_at")]
        done = all(b.get("finished") for b in bs)
        start = min(starts) if starts else None
        end = max(ends) if (ends and done) else None
        total = None
        if start and end:
            from datetime import datetime
            total = (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds()
        journey = [journey_fields(b.get("visits") or []) for b in bs]
        reached_count = sum(1 for item in journey if item["reached_final_tank"])
        last_tanks = sorted({item["last_processed_tank"] for item in journey if item["last_processed_tank"]})
        out.append(dict(batch_id=gid, baskets=", ".join(b["basket_id"] for b in sorted(bs, key=lambda x: x.get("basket_no") or 0)),
                        basket_count=len(bs), start_at=start, end_at=end, total_s=total,
                        status=group_status([b["status"] for b in bs], [bool(b.get("finished")) for b in bs]),
                        reached_final_tank_count=reached_count, last_processed_tanks=", ".join(last_tanks)))
    return sorted(out, key=lambda g: g["batch_id"])
