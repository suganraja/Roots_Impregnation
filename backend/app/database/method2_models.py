"""Additive Method 2 (Pre-Assigned Batch Queue + Zone Waiting State) database models.

All tables are strictly additive and created via Base.metadata.create_all() only if missing.
Existing production tables (global_baskets, global_live_batches, global_zone_visits, etc.)
and existing records are NEVER dropped, reset, or overwritten.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean, CheckConstraint, DateTime, Float, ForeignKey, Index,
    Integer, JSON, String, Text, UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from ..core.time_utils import utc_now
from .models import Base


class Method2Z1PendingBasket(Base):
    """Temporary Z1 first-basket holding record before second distinct basket confirms batch creation.

    No permanent Batch ID or Basket ID is created while status == 'WAITING_FOR_SECOND_BASKET'.
    """
    __tablename__ = "method2_z1_pending_baskets"
    __table_args__ = (
        CheckConstraint("status IN ('WAITING_FOR_SECOND_BASKET', 'CONFIRMED', 'TIMEOUT_EXCEPTION', 'RECOVERED')"),
        Index("ix_m2_z1_pending_status_entry", "status", "original_entry_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    camera_id: Mapped[str] = mapped_column(String(40), default="CAM-01", index=True)
    temp_track_id: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    original_entry_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, index=True)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="WAITING_FOR_SECOND_BASKET", index=True)
    linked_batch_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    linked_basket_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now)


class Method2ExpectedRoute(Base):
    """Data-driven pre-assigned expected route steps per confirmed (batch_id, basket_id)."""
    __tablename__ = "method2_expected_routes"
    __table_args__ = (
        UniqueConstraint("batch_id", "basket_id", "zone_id", "sequence_no"),
        Index("ix_m2_route_batch_basket", "batch_id", "basket_id", "sequence_no"),
        Index("ix_m2_route_zone_status", "zone_id", "route_status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[str] = mapped_column(String(40), index=True)
    basket_id: Mapped[str] = mapped_column(String(40), index=True)
    zone_id: Mapped[str] = mapped_column(String(20), index=True)
    sequence_no: Mapped[int] = mapped_column(Integer)
    priority: Mapped[int] = mapped_column(Integer, default=1)
    is_mandatory: Mapped[bool] = mapped_column(Boolean, default=True)
    route_status: Mapped[str] = mapped_column(String(24), default="WAITING", index=True)
    entered_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    exited_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    duration_s: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now)


class Method2ZoneQueueItem(Base):
    """Independent persistent waiting queue and occupancy record per zone (Z1..Z7)."""
    __tablename__ = "method2_zone_queue_items"
    __table_args__ = (
        UniqueConstraint("zone_id", "batch_id", "basket_id"),
        Index("ix_m2_queue_zone_state_pos", "zone_id", "queue_state", "queue_position"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    zone_id: Mapped[str] = mapped_column(String(20), index=True)
    camera_id: Mapped[str] = mapped_column(String(40), index=True)
    batch_id: Mapped[str] = mapped_column(String(40), index=True)
    basket_id: Mapped[str] = mapped_column(String(40), index=True)
    queue_position: Mapped[int] = mapped_column(Integer, default=1)
    expected_from_zone: Mapped[str | None] = mapped_column(String(20), nullable=True)
    queue_state: Mapped[str] = mapped_column(String(28), default="WAITING", index=True)
    temp_track_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    entry_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    exit_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    duration_s: Mapped[float | None] = mapped_column(Float, nullable=True)
    validation_note: Mapped[str] = mapped_column(Text, default="")
    evidence: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now)


class Method2ExceptionEvent(Base):
    """Auditable record of unexpected baskets, Z1 timeouts, slot conflicts, and identity holds."""
    __tablename__ = "method2_exception_events"
    __table_args__ = (
        Index("ix_m2_exc_status_time", "status", "occurred_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    exception_type: Mapped[str] = mapped_column(String(48), index=True)
    zone_id: Mapped[str | None] = mapped_column(String(20), nullable=True, index=True)
    camera_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    batch_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    basket_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    temp_track_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    reason: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="OPEN", index=True)  # OPEN | ACKNOWLEDGED | RESOLVED
    resolution_note: Mapped[str] = mapped_column(Text, default="")
    resolved_by: Mapped[str] = mapped_column(String(80), default="")
    occurred_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, index=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
