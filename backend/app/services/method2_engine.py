"""Method 2 – Pre-Assigned Batch Queue + Zone Waiting State Engine.

Single cohesive service responsible for:
1. Z1 two-basket confirmation (first basket waits in WAITING_FOR_SECOND_BASKET with NO permanent ID).
2. Atomic batch & two permanent basket ID confirmation preserving BOTH original Z1 timestamps.
3. Data-driven Expected Route generation (configurable per basket).
4. Independent zone waiting queues (Z2, Z3, Z4, Z5, Z6, Z7).
5. Expected-vs-actual identity & route validation (wrong/unknown basket -> HOLD/EXCEPTION).
6. Single-capacity sequential slot locking for Z2..Z7 (confirmed exit required before next activates).
7. Multi-batch isolation, idempotency, timeout detection, and batch completion validation.
"""
from __future__ import annotations

from datetime import datetime, timedelta
import threading

from sqlalchemy import func, select

from ..core.time_utils import utc_now
from ..database.global_live_models import (
    GlobalBasket,
    GlobalLiveBatch,
    GlobalLiveBatchMembership,
)
from ..database.method2_models import (
    Method2ExceptionEvent,
    Method2ExpectedRoute,
    Method2Z1PendingBasket,
    Method2ZoneQueueItem,
)
from .process_rules import PAIRED_COLD_FOR_HOT, WATER_STAGES
from ..zones.store import CAMERA_ZONE_MAP, ZONE_DEFINITIONS

# In-process thread lock protecting capacity checks & Z1 pair confirmation across 5 camera threads
_engine_lock = threading.RLock()

# Authoritative camera lookup derived directly from existing CAMERA_ZONE_MAP
ZONE_TO_CAMERA: dict[str, str] = {
    zone: cam for cam, zones in CAMERA_ZONE_MAP.items() for zone in zones
}

# Authoritative physical LIFO drain rule verified against global_live_runtime.py & global_live_coordinator.py:
#   Slot 1 (first in Z1, bottom of stack) -> exits SECOND -> Z3 (Drain Tank 2)
#   Slot 2 (second in Z1, top of stack)   -> exits FIRST  -> Z2 (Drain Tank 1)
DEFAULT_BASKET_1_ROUTE = ["Z1", "Z3", "Z4", "Z5"]
DEFAULT_BASKET_2_ROUTE = ["Z1", "Z2", "Z4", "Z5"]
OPTIONAL_TAIL_ZONES = list(WATER_STAGES["COLD_WATER"][1:] + WATER_STAGES["HOT_WATER"][1:])  # ["Z6", "Z7"]
PAIRED_WASH_MAP = dict(PAIRED_COLD_FOR_HOT)

DEFAULT_Z1_SECOND_BASKET_TIMEOUT_S = 1800  # 30 minutes


def _zone_capacity(zone_id: str) -> int:
    return int(ZONE_DEFINITIONS.get(zone_id, {}).get("capacity", 1))


def _record_exception(
    db,
    exception_type: str,
    reason: str,
    *,
    zone_id: str | None = None,
    camera_id: str | None = None,
    batch_id: str | None = None,
    basket_id: str | None = None,
    temp_track_id: str | None = None,
    detail: dict | None = None,
    at: datetime | None = None,
) -> Method2ExceptionEvent:
    exc = Method2ExceptionEvent(
        exception_type=exception_type,
        zone_id=zone_id,
        camera_id=camera_id,
        batch_id=batch_id,
        basket_id=basket_id,
        temp_track_id=temp_track_id,
        reason=reason,
        status="OPEN",
        occurred_at=at or utc_now(),
        detail=detail or {},
    )
    db.add(exc)
    db.flush()
    return exc


def register_z1_first_basket(
    db,
    camera_id: str,
    temp_track_id: str,
    entry_at: datetime | None = None,
    confidence: float | None = None,
    metadata: dict | None = None,
) -> Method2Z1PendingBasket:
    """Register the first confirmed basket in Z1 WITHOUT creating a permanent Batch or Basket ID."""
    existing = db.scalar(
        select(Method2Z1PendingBasket).where(Method2Z1PendingBasket.temp_track_id == temp_track_id)
    )
    if existing is not None:
        existing.last_seen_at = entry_at or utc_now()
        if confidence is not None:
            existing.confidence = float(confidence)
        return existing

    at = entry_at or utc_now()
    pending = Method2Z1PendingBasket(
        camera_id=camera_id,
        temp_track_id=temp_track_id,
        original_entry_at=at,
        last_seen_at=at,
        confidence=float(confidence) if confidence is not None else None,
        status="WAITING_FOR_SECOND_BASKET",
        metadata_json=metadata or {},
    )
    db.add(pending)
    db.flush()
    return pending


def generate_expected_route(
    db,
    batch_id: str,
    basket1_id: str,
    basket2_id: str,
    *,
    route_1: list[str] | None = None,
    route_2: list[str] | None = None,
    optional_zones: list[str] | None = None,
    at: datetime | None = None,
) -> list[Method2ExpectedRoute]:
    """Idempotently generate expected route steps & zone waiting queues for a confirmed 2-basket batch."""
    ts = at or utc_now()
    r1 = list(route_1 or DEFAULT_BASKET_1_ROUTE)
    r2 = list(route_2 or DEFAULT_BASKET_2_ROUTE)
    opts = list(optional_zones if optional_zones is not None else [])
    created: list[Method2ExpectedRoute] = []

    for basket_id, route_zones in ((basket1_id, r1), (basket2_id, r2)):
        prev_zone: str | None = None
        for seq_no, zone_id in enumerate(route_zones, start=1):
            exists = db.scalar(
                select(Method2ExpectedRoute).where(
                    Method2ExpectedRoute.batch_id == batch_id,
                    Method2ExpectedRoute.basket_id == basket_id,
                    Method2ExpectedRoute.zone_id == zone_id,
                    Method2ExpectedRoute.sequence_no == seq_no,
                )
            )
            if exists is None:
                step = Method2ExpectedRoute(
                    batch_id=batch_id,
                    basket_id=basket_id,
                    zone_id=zone_id,
                    sequence_no=seq_no,
                    priority=1,
                    is_mandatory=True,
                    route_status="PROCESSING" if zone_id == "Z1" else "WAITING",
                    entered_at=ts if zone_id == "Z1" else None,
                )
                db.add(step)
                created.append(step)

            # Enqueue into zone waiting queue (skip Z1 since both are already confirmed there)
            if zone_id != "Z1":
                q_exists = db.scalar(
                    select(Method2ZoneQueueItem).where(
                        Method2ZoneQueueItem.zone_id == zone_id,
                        Method2ZoneQueueItem.batch_id == batch_id,
                        Method2ZoneQueueItem.basket_id == basket_id,
                    )
                )
                if q_exists is None:
                    max_pos = db.scalar(
                        select(func.max(Method2ZoneQueueItem.queue_position)).where(
                            Method2ZoneQueueItem.zone_id == zone_id
                        )
                    ) or 0
                    db.add(Method2ZoneQueueItem(
                        zone_id=zone_id,
                        camera_id=ZONE_TO_CAMERA.get(zone_id, ""),
                        batch_id=batch_id,
                        basket_id=basket_id,
                        queue_position=int(max_pos) + 1,
                        expected_from_zone=prev_zone,
                        queue_state="WAITING",
                    ))
            prev_zone = zone_id

        # Optional tail zones (e.g., Z6 / Z7 when explicitly configured)
        for opt_idx, opt_zone in enumerate(opts, start=len(route_zones) + 1):
            exists = db.scalar(
                select(Method2ExpectedRoute).where(
                    Method2ExpectedRoute.batch_id == batch_id,
                    Method2ExpectedRoute.basket_id == basket_id,
                    Method2ExpectedRoute.zone_id == opt_zone,
                    Method2ExpectedRoute.sequence_no == opt_idx,
                )
            )
            if exists is None:
                step = Method2ExpectedRoute(
                    batch_id=batch_id,
                    basket_id=basket_id,
                    zone_id=opt_zone,
                    sequence_no=opt_idx,
                    priority=2,
                    is_mandatory=False,
                    route_status="WAITING",
                )
                db.add(step)
                created.append(step)

    db.flush()
    return created


def confirm_z1_pair_and_create_batch(
    db,
    *,
    first_temp_track_id: str,
    second_temp_track_id: str,
    batch_id: str,
    basket1_id: str,
    basket2_id: str,
    second_entry_at: datetime | None = None,
    route_1: list[str] | None = None,
    route_2: list[str] | None = None,
    optional_zones: list[str] | None = None,
) -> dict:
    """Confirm two distinct physical baskets in Z1, preserve BOTH original timestamps, and generate queues."""
    if first_temp_track_id == second_temp_track_id:
        _record_exception(
            db,
            "DUPLICATE_Z1_TRACK",
            "Second basket track ID matches the first waiting basket; duplicate batch prevented.",
            zone_id="Z1",
            camera_id="CAM-01",
            temp_track_id=second_temp_track_id,
        )
        raise ValueError("Second basket must be distinct from the first waiting basket.")

    first = db.scalar(
        select(Method2Z1PendingBasket).where(Method2Z1PendingBasket.temp_track_id == first_temp_track_id)
    )
    if first is None:
        raise ValueError(f"Waiting first basket '{first_temp_track_id}' not found.")
    if first.status == "CONFIRMED" and first.linked_batch_id:
        return {
            "batch_id": first.linked_batch_id,
            "basket1_id": first.linked_basket_id,
            "basket2_id": basket2_id,
            "already_confirmed": True,
            "first_entry_at": first.original_entry_at.isoformat(),
        }

    ts2 = second_entry_at or utc_now()
    first.status = "CONFIRMED"
    first.linked_batch_id = batch_id
    first.linked_basket_id = basket1_id
    first.last_seen_at = ts2

    existing_second = db.scalar(
        select(Method2Z1PendingBasket).where(Method2Z1PendingBasket.temp_track_id == second_temp_track_id)
    )
    second_key = second_temp_track_id
    second_meta: dict = {}
    if existing_second is not None:
        if existing_second.status != "CONFIRMED":
            raise ValueError(
                f"Second basket track ID '{second_temp_track_id}' is already active in Z1 pending state."
            )
        # Historical CONFIRMED row reused the same track ID — preserve both rows under the UNIQUE constraint.
        second_key = f"{second_temp_track_id}#{batch_id}:{basket2_id}"
        second_meta = {"original_temp_track_id": second_temp_track_id, "collision_disambiguated": True}

    second = Method2Z1PendingBasket(
        camera_id=first.camera_id,
        temp_track_id=second_key,
        original_entry_at=ts2,
        last_seen_at=ts2,
        status="CONFIRMED",
        linked_batch_id=batch_id,
        linked_basket_id=basket2_id,
        metadata_json=second_meta,
    )
    db.add(second)

    generate_expected_route(
        db, batch_id, basket1_id, basket2_id,
        route_1=route_1, route_2=route_2, optional_zones=optional_zones,
        at=first.original_entry_at,
    )
    db.flush()
    return {
        "batch_id": batch_id,
        "basket1_id": basket1_id,
        "basket2_id": basket2_id,
        "already_confirmed": False,
        "first_entry_at": first.original_entry_at.isoformat(),
        "second_entry_at": ts2.isoformat(),
    }


def sync_z1_pending_from_live(
    db,
    camera_id: str,
    temp_track_id: str,
    entry_at: datetime,
    confidence: float | None,
    batch_id: str,
    basket_id: str,
) -> Method2Z1PendingBasket:
    """Mirror live Z1 slot-1 basket into Method 2 waiting state so /api/method2/vip-tank reflects live state."""
    with _engine_lock:
        row = register_z1_first_basket(db, camera_id, temp_track_id, entry_at=entry_at, confidence=confidence)
        row.linked_batch_id = batch_id
        row.linked_basket_id = basket_id
        db.flush()
        return row


def sync_formed_batch_to_method2(db, batch_id: str) -> None:
    """Safe idempotent bridge called when existing GlobalLiveCoordinator forms a 2-basket batch.

    Reads each basket's configured `process_state['required_process_zones']` from GlobalBasket
    so explicit Z6 -> Z7 or Z4 -> Z5 routes are honoured without hardcoding Z6/Z7 as mandatory.
    """
    with _engine_lock:
        members = list(
            db.execute(
                select(
                    GlobalLiveBatchMembership.slot,
                    GlobalBasket.basket_id,
                    GlobalBasket.process_state,
                )
                .join(GlobalBasket, GlobalBasket.id == GlobalLiveBatchMembership.global_basket_id)
                .where(GlobalLiveBatchMembership.batch_id == batch_id)
                .order_by(GlobalLiveBatchMembership.slot.asc())
            ).all()
        )
        if len(members) != 2:
            return
        b1, state1 = members[0][1], (members[0][2] or {})
        b2, state2 = members[1][1], (members[1][2] or {})
        req1 = [z for z in (state1.get("required_process_zones") or []) if z in {"Z4", "Z5", "Z6", "Z7"}]
        req2 = [z for z in (state2.get("required_process_zones") or []) if z in {"Z4", "Z5", "Z6", "Z7"}]
        route_1 = ["Z1", "Z3"] + (req1 if req1 else ["Z4", "Z5"])  # Slot 1 -> Z3 (Drain Tank 2)
        route_2 = ["Z1", "Z2"] + (req2 if req2 else ["Z4", "Z5"])  # Slot 2 -> Z2 (Drain Tank 1)
        used = set(route_1) | set(route_2)
        optional = [z for z in OPTIONAL_TAIL_ZONES if z not in used]
        pending_rows = list(db.scalars(
            select(Method2Z1PendingBasket).where(
                Method2Z1PendingBasket.linked_batch_id == batch_id,
                Method2Z1PendingBasket.status == "WAITING_FOR_SECOND_BASKET",
            )
        ))
        for pr in pending_rows:
            pr.status = "CONFIRMED"
        generate_expected_route(
            db, batch_id, b1, b2,
            route_1=route_1, route_2=route_2, optional_zones=optional,
        )


def validate_and_activate_zone_entry(
    db,
    *,
    zone_id: str,
    camera_id: str,
    batch_id: str | None,
    basket_id: str | None,
    entry_at: datetime | None = None,
    temp_track_id: str | None = None,
    confidence: float | None = None,
) -> dict:
    """Atomically validate expected queue & single-capacity slot lock before accepting a zone entry."""
    with _engine_lock:
        return _validate_and_activate_zone_entry_locked(
            db,
            zone_id=zone_id,
            camera_id=camera_id,
            batch_id=batch_id,
            basket_id=basket_id,
            entry_at=entry_at,
            temp_track_id=temp_track_id,
            confidence=confidence,
        )


def _validate_and_activate_zone_entry_locked(
    db,
    *,
    zone_id: str,
    camera_id: str,
    batch_id: str | None,
    basket_id: str | None,
    entry_at: datetime | None = None,
    temp_track_id: str | None = None,
    confidence: float | None = None,
) -> dict:
    ts = entry_at or utc_now()
    if not batch_id or not basket_id:
        exc = _record_exception(
            db, "UNKNOWN_BASKET_IDENTITY",
            f"Unidentified basket detected in {zone_id}; permanent identity required before entry.",
            zone_id=zone_id, camera_id=camera_id, temp_track_id=temp_track_id, at=ts,
        )
        return {"accepted": False, "status": "HOLD", "exception_id": exc.id, "reason": exc.reason}

    q_item = db.scalar(
        select(Method2ZoneQueueItem).where(
            Method2ZoneQueueItem.zone_id == zone_id,
            Method2ZoneQueueItem.batch_id == batch_id,
            Method2ZoneQueueItem.basket_id == basket_id,
        )
    )
    if q_item is None:
        exc = _record_exception(
            db, "UNEXPECTED_BASKET_IN_ZONE",
            f"Basket {basket_id} ({batch_id}) is NOT in the expected queue for {zone_id}.",
            zone_id=zone_id, camera_id=camera_id, batch_id=batch_id,
            basket_id=basket_id, temp_track_id=temp_track_id, at=ts,
        )
        return {"accepted": False, "status": "EXCEPTION", "exception_id": exc.id, "reason": exc.reason}

    if q_item.queue_state in {"PROCESSING", "CONFIRMED"}:
        return {"accepted": True, "status": q_item.queue_state, "idempotent": True, "queue_item_id": q_item.id}

    if q_item.queue_state == "COMPLETED":
        exc = _record_exception(
            db, "DUPLICATE_COMPLETED_ENTRY",
            f"Basket {basket_id} ({batch_id}) already completed {zone_id}.",
            zone_id=zone_id, camera_id=camera_id, batch_id=batch_id,
            basket_id=basket_id, temp_track_id=temp_track_id, at=ts,
        )
        return {"accepted": False, "status": "HOLD", "exception_id": exc.id, "reason": exc.reason}

    # Check previous expected zone completion (route progression guard)
    if q_item.expected_from_zone and q_item.expected_from_zone != "Z1":
        prev_route = db.scalar(
            select(Method2ExpectedRoute).where(
                Method2ExpectedRoute.batch_id == batch_id,
                Method2ExpectedRoute.basket_id == basket_id,
                Method2ExpectedRoute.zone_id == q_item.expected_from_zone,
            )
        )
        if prev_route and prev_route.route_status != "COMPLETED":
            exc = _record_exception(
                db, "ROUTE_ORDER_VIOLATION",
                f"Basket {basket_id} attempted {zone_id} before completing {q_item.expected_from_zone}.",
                zone_id=zone_id, camera_id=camera_id, batch_id=batch_id,
                basket_id=basket_id, temp_track_id=temp_track_id, at=ts,
            )
            return {"accepted": False, "status": "HOLD", "exception_id": exc.id, "reason": exc.reason}

    # Enforce tank capacity (sequential single-active-basket lock for Z2..Z7)
    capacity = _zone_capacity(zone_id)
    active_count = db.scalar(
        select(func.count(Method2ZoneQueueItem.id)).where(
            Method2ZoneQueueItem.zone_id == zone_id,
            Method2ZoneQueueItem.queue_state.in_(["PROCESSING", "CONFIRMED", "EXIT_PENDING"]),
        )
    ) or 0
    if active_count >= capacity:
        exc = _record_exception(
            db, "ZONE_CAPACITY_OCCUPIED",
            f"Zone {zone_id} capacity ({capacity}) is occupied; {basket_id} must wait until confirmed exit.",
            zone_id=zone_id, camera_id=camera_id, batch_id=batch_id,
            basket_id=basket_id, temp_track_id=temp_track_id, at=ts,
        )
        return {"accepted": False, "status": "WAITING", "exception_id": exc.id, "reason": exc.reason}

    # Activate entry and commit while holding _engine_lock so concurrent SQLite
    # sessions immediately observe the committed PROCESSING occupancy.
    q_item.queue_state = "PROCESSING"
    q_item.entry_at = ts
    q_item.temp_track_id = temp_track_id
    q_item.confidence = float(confidence) if confidence is not None else None
    q_item.validation_note = "Validated against expected route and zone queue."

    route_step = db.scalar(
        select(Method2ExpectedRoute).where(
            Method2ExpectedRoute.batch_id == batch_id,
            Method2ExpectedRoute.basket_id == basket_id,
            Method2ExpectedRoute.zone_id == zone_id,
        )
    )
    if route_step is not None:
        route_step.route_status = "PROCESSING"
        route_step.entered_at = ts

    db.flush()
    db.commit()
    return {
        "accepted": True,
        "status": "PROCESSING",
        "idempotent": False,
        "queue_item_id": q_item.id,
        "entry_at": ts.isoformat(),
    }


def confirm_zone_exit(
    db,
    *,
    zone_id: str,
    batch_id: str,
    basket_id: str,
    exit_at: datetime | None = None,
) -> dict:
    """Atomically confirm physical exit, compute exact duration, advance route, and check batch completion."""
    with _engine_lock:
        return _confirm_zone_exit_locked(
            db,
            zone_id=zone_id,
            batch_id=batch_id,
            basket_id=basket_id,
            exit_at=exit_at,
        )


def _confirm_zone_exit_locked(
    db,
    *,
    zone_id: str,
    batch_id: str,
    basket_id: str,
    exit_at: datetime | None = None,
) -> dict:
    ts = exit_at or utc_now()
    q_item = db.scalar(
        select(Method2ZoneQueueItem).where(
            Method2ZoneQueueItem.zone_id == zone_id,
            Method2ZoneQueueItem.batch_id == batch_id,
            Method2ZoneQueueItem.basket_id == basket_id,
        )
    )
    if q_item is None:
        raise ValueError(f"Queue item not found for {basket_id} in {zone_id}.")
    if q_item.queue_state == "COMPLETED":
        return {"completed": True, "idempotent": True, "duration_s": q_item.duration_s, "batch_completed": False}
    if q_item.entry_at is None:
        raise ValueError(f"Cannot exit {zone_id}: no confirmed entry timestamp for {basket_id}.")

    duration_s = max(0.0, (ts - q_item.entry_at).total_seconds())
    q_item.exit_at = ts
    q_item.duration_s = duration_s
    q_item.queue_state = "COMPLETED"

    route_step = db.scalar(
        select(Method2ExpectedRoute).where(
            Method2ExpectedRoute.batch_id == batch_id,
            Method2ExpectedRoute.basket_id == basket_id,
            Method2ExpectedRoute.zone_id == zone_id,
        )
    )
    if route_step is not None:
        route_step.route_status = "COMPLETED"
        route_step.exited_at = ts
        route_step.duration_s = duration_s

    # Mark Z1 step completed when leaving Z1 or completing first downstream step
    z1_step = db.scalar(
        select(Method2ExpectedRoute).where(
            Method2ExpectedRoute.batch_id == batch_id,
            Method2ExpectedRoute.basket_id == basket_id,
            Method2ExpectedRoute.zone_id == "Z1",
            Method2ExpectedRoute.route_status != "COMPLETED",
        )
    )
    if z1_step is not None:
        z1_step.route_status = "COMPLETED"
        z1_step.exited_at = ts

    # Check if ALL mandatory route steps for ALL baskets in this batch are completed
    remaining = db.scalar(
        select(func.count(Method2ExpectedRoute.id)).where(
            Method2ExpectedRoute.batch_id == batch_id,
            Method2ExpectedRoute.is_mandatory.is_(True),
            Method2ExpectedRoute.route_status != "COMPLETED",
        )
    ) or 0
    batch_completed = remaining == 0
    if batch_completed:
        batch_row = db.get(GlobalLiveBatch, batch_id)
        if batch_row is not None and batch_row.status != "COMPLETED":
            batch_row.status = "COMPLETED"
            batch_row.completed_at = ts

    db.flush()
    db.commit()
    return {
        "completed": True,
        "idempotent": False,
        "duration_s": duration_s,
        "batch_completed": batch_completed,
        "remaining_mandatory_steps": remaining,
    }


def handle_z1_timeouts(db, timeout_seconds: int = DEFAULT_Z1_SECOND_BASKET_TIMEOUT_S, now: datetime | None = None) -> list[int]:
    """Flag stalled WAITING_FOR_SECOND_BASKET rows as TIMEOUT_EXCEPTION without deleting or duplicating."""
    with _engine_lock:
        ref = now or utc_now()
        cutoff = ref - timedelta(seconds=timeout_seconds)
        rows = list(db.scalars(
            select(Method2Z1PendingBasket).where(
                Method2Z1PendingBasket.status == "WAITING_FOR_SECOND_BASKET",
                Method2Z1PendingBasket.original_entry_at < cutoff,
            )
        ))
        flagged: list[int] = []
        for row in rows:
            row.status = "TIMEOUT_EXCEPTION"
            exists = db.scalar(
                select(Method2ExceptionEvent.id).where(
                    Method2ExceptionEvent.exception_type == "Z1_SECOND_BASKET_TIMEOUT",
                    Method2ExceptionEvent.temp_track_id == row.temp_track_id,
                    Method2ExceptionEvent.status == "OPEN",
                )
            )
            if exists is None:
                _record_exception(
                    db, "Z1_SECOND_BASKET_TIMEOUT",
                    f"First basket {row.temp_track_id} waited over {timeout_seconds}s without a second basket.",
                    zone_id="Z1", camera_id=row.camera_id, temp_track_id=row.temp_track_id, at=ref,
                )
            flagged.append(row.id)
        db.flush()
        return flagged


def get_zone_queue_snapshot(db, zone_id: str) -> dict:
    items = list(db.scalars(
        select(Method2ZoneQueueItem)
        .where(Method2ZoneQueueItem.zone_id == zone_id)
        .order_by(Method2ZoneQueueItem.queue_position.asc(), Method2ZoneQueueItem.id.asc())
    ))
    active = [i for i in items if i.queue_state in {"PROCESSING", "CONFIRMED", "EXIT_PENDING"}]
    waiting = [i for i in items if i.queue_state == "WAITING"]
    completed = [i for i in items if i.queue_state == "COMPLETED"]
    exceptions = list(db.scalars(
        select(Method2ExceptionEvent)
        .where(Method2ExceptionEvent.zone_id == zone_id, Method2ExceptionEvent.status == "OPEN")
        .order_by(Method2ExceptionEvent.occurred_at.desc())
        .limit(20)
    ))
    def _ser(it: Method2ZoneQueueItem) -> dict:
        return {
            "id": it.id,
            "zone_id": it.zone_id,
            "camera_id": it.camera_id,
            "batch_id": it.batch_id,
            "basket_id": it.basket_id,
            "queue_position": it.queue_position,
            "expected_from_zone": it.expected_from_zone,
            "queue_state": it.queue_state,
            "entry_at": it.entry_at.isoformat() if it.entry_at else None,
            "exit_at": it.exit_at.isoformat() if it.exit_at else None,
            "duration_s": it.duration_s,
            "validation_note": it.validation_note,
        }
    return {
        "zone_id": zone_id,
        "camera_id": ZONE_TO_CAMERA.get(zone_id, ""),
        "name": ZONE_DEFINITIONS.get(zone_id, {}).get("name", zone_id),
        "capacity": _zone_capacity(zone_id),
        "active": [_ser(a) for a in active],
        "waiting": [_ser(w) for w in waiting],
        "completed_count": len(completed),
        "open_exceptions": [
            {"id": e.id, "exception_type": e.exception_type, "reason": e.reason, "batch_id": e.batch_id, "basket_id": e.basket_id, "occurred_at": e.occurred_at.isoformat() if e.occurred_at else None}
            for e in exceptions
        ],
    }


def get_method2_dashboard_snapshot(db) -> dict:
    pending_z1 = list(db.scalars(
        select(Method2Z1PendingBasket)
        .where(Method2Z1PendingBasket.status.in_(["WAITING_FOR_SECOND_BASKET", "TIMEOUT_EXCEPTION"]))
        .order_by(Method2Z1PendingBasket.original_entry_at.asc())
    ))
    zones = [get_zone_queue_snapshot(db, z) for z in ("Z1", "Z2", "Z3", "Z4", "Z5", "Z6", "Z7")]
    open_exceptions = list(db.scalars(
        select(Method2ExceptionEvent)
        .where(Method2ExceptionEvent.status == "OPEN")
        .order_by(Method2ExceptionEvent.occurred_at.desc())
        .limit(50)
    ))
    routes_batch_ids = sorted({r[0] for r in db.execute(select(Method2ExpectedRoute.batch_id)).all()}, reverse=True)[:30]
    batches = []
    for bid in routes_batch_ids:
        steps = list(db.scalars(
            select(Method2ExpectedRoute)
            .where(Method2ExpectedRoute.batch_id == bid)
            .order_by(Method2ExpectedRoute.basket_id.asc(), Method2ExpectedRoute.sequence_no.asc())
        ))
        done_count = sum(1 for s in steps if s.route_status == "COMPLETED")
        total_mandatory = sum(1 for s in steps if s.is_mandatory)
        done_mandatory = sum(1 for s in steps if s.is_mandatory and s.route_status == "COMPLETED")
        batches.append({
            "batch_id": bid,
            "baskets": sorted({s.basket_id for s in steps}),
            "status": "COMPLETED" if total_mandatory > 0 and done_mandatory >= total_mandatory else "ACTIVE",
            "completed_steps": done_count,
            "total_steps": len(steps),
            "routes": [
                {"basket_id": s.basket_id, "zone_id": s.zone_id, "sequence_no": s.sequence_no, "is_mandatory": s.is_mandatory, "route_status": s.route_status, "duration_s": s.duration_s}
                for s in steps
            ],
        })
    return {
        "vip_tank": {
            "zone_id": "Z1",
            "capacity": _zone_capacity("Z1"),
            "waiting_baskets": [
                {"id": p.id, "temp_track_id": p.temp_track_id, "camera_id": p.camera_id, "original_entry_at": p.original_entry_at.isoformat(), "status": p.status}
                for p in pending_z1
            ],
        },
        "zones": zones,
        "batches": batches,
        "open_exceptions": [
            {"id": e.id, "exception_type": e.exception_type, "zone_id": e.zone_id, "batch_id": e.batch_id, "basket_id": e.basket_id, "reason": e.reason, "status": e.status, "occurred_at": e.occurred_at.isoformat() if e.occurred_at else None}
            for e in open_exceptions
        ],
    }
