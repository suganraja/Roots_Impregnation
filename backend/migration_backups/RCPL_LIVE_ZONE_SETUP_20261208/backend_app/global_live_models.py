from __future__ import annotations

from datetime import datetime
from sqlalchemy import (
    DateTime, Float, ForeignKey, Integer, JSON, String, Text,
    UniqueConstraint, Index
)
from sqlalchemy.orm import Mapped, mapped_column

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
    first_seen_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    review_required: Mapped[bool] = mapped_column(default=False, index=True)
    review_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    process_state: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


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
    first_seen_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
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
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class GlobalLiveZoneConfig(Base):
    """Camera-wise Global LIVE zone polygons (CAM-01 Z1,Z2 / CAM-02 Z3 / CAM-03 Z4 / CAM-04 Z5 / CAM-05 Z6,Z7).
    Legacy zone_configs (Video Analysis) is NOT touched. Columns match the table already in the DB."""
    __tablename__ = "global_live_zone_configs"
    __table_args__ = (UniqueConstraint("camera_id", "zone_id"),)

    pk: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    camera_id: Mapped[str] = mapped_column(ForeignKey("cameras.id"))
    zone_id: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(80))
    process: Mapped[str] = mapped_column(String(80), default="")
    seq: Mapped[int] = mapped_column(Integer)
    color: Mapped[str] = mapped_column(String(9), default="#22c55e")
    points: Mapped[list] = mapped_column(JSON)
    frame_width: Mapped[int] = mapped_column(Integer)
    frame_height: Mapped[int] = mapped_column(Integer)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
