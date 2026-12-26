from __future__ import annotations

from datetime import date, datetime
from sqlalchemy import (
    CheckConstraint, Date, DateTime, Float, ForeignKey, Integer, JSON, String, Text, Boolean,
    UniqueConstraint, Index
)
from sqlalchemy.orm import Mapped, mapped_column
from ..core.time_utils import utc_now

from .models import Base


class GlobalBasket(Base):
    __tablename__ = "global_baskets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    basket_id: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    batch_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    current_zone: Mapped[str | None] = mapped_column(String(20), nullable=True, index=True)
    current_camera_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="ACTIVE", index=True)
    tracking_status: Mapped[str] = mapped_column(String(24), default="TRACKING")
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, index=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    review_required: Mapped[bool] = mapped_column(default=False, index=True)
    review_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    process_state: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now)


class GlobalLiveBatch(Base):
    __tablename__ = "global_live_batches"
    __table_args__ = (
        UniqueConstraint("batch_date", "daily_sequence"),
        CheckConstraint("daily_sequence > 0"),
        CheckConstraint("status IN ('FORMING', 'FORMED', 'COMPLETED')"),
    )

    batch_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    batch_date: Mapped[date] = mapped_column(Date, index=True)
    daily_sequence: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(24), default="FORMING", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class GlobalLiveBatchMembership(Base):
    __tablename__ = "global_live_batch_memberships"
    __table_args__ = (
        UniqueConstraint("batch_id", "slot"),
        UniqueConstraint("global_basket_id"),
        CheckConstraint("slot IN (1, 2)"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[str] = mapped_column(
        ForeignKey("global_live_batches.batch_id"), index=True
    )
    global_basket_id: Mapped[int] = mapped_column(
        ForeignKey("global_baskets.id"), index=True
    )
    slot: Mapped[int] = mapped_column(Integer)
    joined_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


class GlobalZoneVisit(Base):
    __tablename__ = "global_zone_visits"
    __table_args__ = (
        UniqueConstraint("global_basket_id", "zone_id", "visit_no"),
        Index("ix_global_zone_camera_time", "camera_id", "entry_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    global_basket_id: Mapped[int] = mapped_column(ForeignKey("global_baskets.id"), index=True)
    camera_id: Mapped[str] = mapped_column(String(40), index=True)
    zone_id: Mapped[str] = mapped_column(String(20), index=True)
    process_key: Mapped[str] = mapped_column(String(40), default="")
    visit_no: Mapped[int] = mapped_column(Integer, default=1)
    entry_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    exit_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    duration_s: Mapped[float | None] = mapped_column(Float, nullable=True)
    evidence: Mapped[dict] = mapped_column(JSON, default=dict)


class GlobalBasketLink(Base):
    __tablename__ = "global_basket_links"
    __table_args__ = (
        UniqueConstraint("camera_id", "local_track_id", "link_generation"),
        Index("ix_global_link_basket", "global_basket_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    global_basket_id: Mapped[int] = mapped_column(ForeignKey("global_baskets.id"), index=True)
    camera_id: Mapped[str] = mapped_column(String(40), index=True)
    local_track_id: Mapped[str] = mapped_column(String(80))
    link_generation: Mapped[int] = mapped_column(Integer, default=1)
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    link_status: Mapped[str] = mapped_column(String(24), default="PROPOSED", index=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    evidence: Mapped[dict] = mapped_column(JSON, default=dict)


class GlobalBasketEvent(Base):
    __tablename__ = "global_basket_events"
    __table_args__ = (UniqueConstraint("event_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    global_basket_id: Mapped[int] = mapped_column(ForeignKey("global_baskets.id"), index=True)
    event_key: Mapped[str] = mapped_column(String(120))
    event_type: Mapped[str] = mapped_column(String(40), index=True)
    camera_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    zone_id: Mapped[str | None] = mapped_column(String(20), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    detail: Mapped[dict] = mapped_column(JSON, default=dict)


class GlobalIdentityReview(Base):
    __tablename__ = "global_identity_reviews"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    review_key: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    review_type: Mapped[str] = mapped_column(String(40), index=True)
    status: Mapped[str] = mapped_column(String(20), default="PENDING", index=True)
    candidate_basket_ids: Mapped[list] = mapped_column(JSON, default=list)
    evidence: Mapped[dict] = mapped_column(JSON, default=dict)
    reason: Mapped[str] = mapped_column(Text, default="")
    resolution: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, index=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class GlobalLiveZoneConfig(Base):
    """Camera-wise Global LIVE zone polygons (CAM-01 Z1,Z2 / CAM-02 Z3 / CAM-03 Z4 / CAM-04 Z5 / CAM-05 Z6,Z7).

    Holds the ACTIVE configuration per (camera_id, zone_id) pair only - one row per pair, so there can never be
    duplicate active configurations. Every save writes a new configuration version (version += 1) and archives the
    previous row into global_live_zone_config_history before it is replaced. Historical versions are never modified.
    Legacy zone_configs (Video Analysis) is NOT touched.
    """
    __tablename__ = "global_live_zone_configs"
    __table_args__ = (UniqueConstraint("camera_id", "zone_id"),)

    pk: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    camera_id: Mapped[str] = mapped_column(ForeignKey("cameras.id"), index=True)
    zone_id: Mapped[str] = mapped_column(String(20), index=True)
    name: Mapped[str] = mapped_column(String(80))
    process: Mapped[str] = mapped_column(String(80), default="")
    seq: Mapped[int] = mapped_column(Integer)
    color: Mapped[str] = mapped_column(String(9), default="#22c55e")
    points: Mapped[list] = mapped_column(JSON)          # [[x, y], ...] in ORIGINAL frame pixels
    frame_width: Mapped[int] = mapped_column(Integer)   # original frame width in pixels
    frame_height: Mapped[int] = mapped_column(Integer)  # original frame height in pixels
    version: Mapped[int] = mapped_column(Integer, default=1)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now)


class GlobalLiveZoneConfigHistory(Base):
    """Append-only audit history of every saved Global LIVE zone configuration version.
    Never modified or deleted after creation - historical visits retain their original configuration version."""
    __tablename__ = "global_live_zone_config_history"

    pk: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    camera_id: Mapped[str] = mapped_column(ForeignKey("cameras.id"), index=True)
    zone_id: Mapped[str] = mapped_column(String(20), index=True)
    version: Mapped[int] = mapped_column(Integer, index=True)
    name: Mapped[str] = mapped_column(String(80))
    process: Mapped[str] = mapped_column(String(80), default="")
    seq: Mapped[int] = mapped_column(Integer)
    color: Mapped[str] = mapped_column(String(9), default="#22c55e")
    points: Mapped[list] = mapped_column(JSON)
    frame_width: Mapped[int] = mapped_column(Integer)
    frame_height: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)   # when this version was saved
    archived_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)   # when it was superseded/cleared
    archived_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    archived_by_username: Mapped[str] = mapped_column(String(80), default="")
    reason: Mapped[str] = mapped_column(String(20), default="saved")   # saved | replaced | cleared
    # Append-only audit: no uniqueness on (camera_id, zone_id, version) because one version can be
    # archived more than once across its save/replace/clear lifecycle.


class GlobalLiveCameraZoneAssignment(Base):
    """Persistent camera-zone ownership. Enforces which zones belong to which camera:
    CAM-01: Z1, Z2 | CAM-02: Z3 | CAM-03: Z4 | CAM-04: Z5 | CAM-05: Z6, Z7.
    A zone may be assigned to exactly one camera (UniqueConstraint on zone_id), so zone
    configurations can never leak between cameras."""
    __tablename__ = "global_live_camera_zone_assignments"

    pk: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    camera_id: Mapped[str] = mapped_column(ForeignKey("cameras.id"), index=True)
    zone_id: Mapped[str] = mapped_column(String(20), index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    assigned_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    assigned_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    assigned_by_username: Mapped[str] = mapped_column(String(80), default="")
    __table_args__ = (
        UniqueConstraint("camera_id", "zone_id"),
        UniqueConstraint("zone_id"),
    )


class GlobalLiveZoneAvailability(Base):
    __tablename__ = "global_live_zone_availability"

    zone_id: Mapped[str] = mapped_column(String(20), primary_key=True)
    status: Mapped[str] = mapped_column(String(20))
    reason: Mapped[str] = mapped_column(Text, default="")
    updated_by: Mapped[str] = mapped_column(String(80), default="system")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


class GlobalLiveZoneAvailabilityHistory(Base):
    __tablename__ = "global_live_zone_availability_history"
    __table_args__ = (Index("ix_global_live_availability_zone_time", "zone_id", "updated_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    zone_id: Mapped[str] = mapped_column(String(20), index=True)
    status: Mapped[str] = mapped_column(String(20))
    reason: Mapped[str] = mapped_column(Text, default="")
    updated_by: Mapped[str] = mapped_column(String(80), default="system")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


class GlobalZoneCapacity(Base):
    """Legacy records retained for compatibility; factory capacities live in zone definitions."""

    __tablename__ = "global_zone_capacity"

    zone_id: Mapped[str] = mapped_column(String(20), primary_key=True)
    capacity: Mapped[int] = mapped_column(Integer)
    occupied: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


# ---- Tank-wise duration limit (NULL = not configured) ----
class GlobalZoneDurationLimit(Base):
    __tablename__ = "global_zone_duration_limits"

    zone_id: Mapped[str] = mapped_column(String(20), primary_key=True)
    limit_s: Mapped[float | None] = mapped_column(Float, nullable=True)
    updated_by: Mapped[str | None] = mapped_column(String(100), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


class BasketImageEvidence(Base):
    """One representative JPEG image per confirmed ZONE_ENTER or ZONE_EXIT event."""

    __tablename__ = "basket_image_evidence"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    global_basket_id: Mapped[int | None] = mapped_column(ForeignKey("global_baskets.id"), nullable=True, index=True)
    batch_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    basket_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    camera_id: Mapped[str] = mapped_column(String(40), index=True)
    zone_id: Mapped[str] = mapped_column(String(20), index=True)
    visit_no: Mapped[int] = mapped_column(Integer, default=1)
    event_type: Mapped[str] = mapped_column(String(32), index=True)   # ZONE_ENTER | ZONE_EXIT
    event_key: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    captured_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, index=True)
    file_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    capture_status: Mapped[str] = mapped_column(String(32), default="SAVED")  # SAVED|MISSING_FRAME|UNRESOLVED|STORAGE_ERROR
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)


class TankWaterConfig(Base):
    """Independent admin-configurable water replacement duration per tank."""

    __tablename__ = "tank_water_configs"

    zone_id: Mapped[str] = mapped_column(String(20), primary_key=True)
    replacement_duration_s: Mapped[float | None] = mapped_column(Float, nullable=True)
    warning_lead_s: Mapped[float] = mapped_column(Float, default=1800.0)
    updated_by: Mapped[str | None] = mapped_column(String(100), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


class TankWaterCycle(Base):
    """Water replacement lifecycle cycle per tank."""

    __tablename__ = "tank_water_cycles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    zone_id: Mapped[str] = mapped_column(String(20), index=True)
    camera_id: Mapped[str] = mapped_column(String(40), index=True)
    state: Mapped[str] = mapped_column(String(32), default="WATER_FILLED", index=True)
    cycle_started_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    due_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    draining_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    empty_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    cleaning_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    refill_started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    refill_completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    verification_required: Mapped[bool] = mapped_column(Boolean, default=False)
    camera_offline: Mapped[bool] = mapped_column(Boolean, default=False)
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


class TankWaterEvent(Base):
    """Immutable tank water lifecycle audit events."""

    __tablename__ = "tank_water_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    cycle_id: Mapped[int] = mapped_column(ForeignKey("tank_water_cycles.id"), index=True)
    zone_id: Mapped[str] = mapped_column(String(20), index=True)
    camera_id: Mapped[str] = mapped_column(String(40))
    event_type: Mapped[str] = mapped_column(String(40), index=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, index=True)
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
