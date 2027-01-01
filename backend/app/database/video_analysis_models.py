"""Isolated additive SQLAlchemy models for 5-Camera Recorded Video Analysis.

Uses separate `va5_*` tables so Video Analysis results NEVER mix with live production
`global_baskets`, `global_live_batches`, or `batches` records.
"""
from __future__ import annotations

from datetime import datetime
from sqlalchemy import DateTime, Float, ForeignKey, Index, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from ..core.time_utils import utc_now
from .models import Base


class FiveCamVideoSession(Base):
    __tablename__ = "va5_sessions"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(120), default="5-Camera Video Analysis")
    status: Mapped[str] = mapped_column(String(24), default="DRAFT", index=True)
    # DRAFT | RUNNING | PAUSED | COMPLETED | CANCELLED | FAILED
    frame_stride: Mapped[int] = mapped_column(Integer, default=3)
    conf_threshold: Mapped[float] = mapped_column(Float, default=0.35)
    iou_threshold: Mapped[float] = mapped_column(Float, default=0.50)
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary: Mapped[dict] = mapped_column(JSON, default=dict)
    created_by: Mapped[str | None] = mapped_column(String(80), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, index=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class FiveCamVideoUpload(Base):
    __tablename__ = "va5_uploads"
    __table_args__ = (Index("ix_va5_uploads_session_cam", "session_id", "camera_id", unique=True),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("va5_sessions.id"), index=True)
    camera_id: Mapped[str] = mapped_column(String(20), index=True)
    filename: Mapped[str] = mapped_column(String(255))
    stored_path: Mapped[str] = mapped_column(Text)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    duration_s: Mapped[float] = mapped_column(Float, default=0.0)
    width: Mapped[int] = mapped_column(Integer, default=0)
    height: Mapped[int] = mapped_column(Integer, default=0)
    fps: Mapped[float] = mapped_column(Float, default=0.0)
    total_frames: Mapped[int] = mapped_column(Integer, default=0)
    start_offset_s: Mapped[float] = mapped_column(Float, default=0.0)
    status: Mapped[str] = mapped_column(String(24), default="READY")
    # READY | PROCESSING | COMPLETED | CANCELLED | FAILED
    frames_processed: Mapped[int] = mapped_column(Integer, default=0)
    baskets_detected: Mapped[int] = mapped_column(Integer, default=0)
    loaded_count: Mapped[int] = mapped_column(Integer, default=0)
    empty_count: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


class FiveCamVideoBasket(Base):
    __tablename__ = "va5_baskets"
    __table_args__ = (Index("ix_va5_baskets_session_bid", "session_id", "basket_id", unique=True),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("va5_sessions.id"), index=True)
    basket_id: Mapped[str] = mapped_column(String(48), index=True)
    batch_id: Mapped[str] = mapped_column(String(48), index=True)
    slot: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(24), default="ACTIVE")
    tracking_status: Mapped[str] = mapped_column(String(24), default="TRACKING")
    current_camera_id: Mapped[str | None] = mapped_column(String(20), nullable=True)
    current_zone: Mapped[str | None] = mapped_column(String(20), nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    process_state: Mapped[dict] = mapped_column(JSON, default=dict)


class FiveCamVideoVisit(Base):
    __tablename__ = "va5_visits"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("va5_sessions.id"), index=True)
    basket_id: Mapped[str] = mapped_column(String(48), index=True)
    batch_id: Mapped[str] = mapped_column(String(48), index=True)
    camera_id: Mapped[str] = mapped_column(String(20))
    zone_id: Mapped[str] = mapped_column(String(20))
    visit_no: Mapped[int] = mapped_column(Integer, default=1)
    entry_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    exit_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    duration_s: Mapped[float | None] = mapped_column(Float, nullable=True)
    limit_s: Mapped[float | None] = mapped_column(Float, nullable=True)
    process_status: Mapped[str] = mapped_column(String(24), default="IN_PROGRESS")
    tracking_status: Mapped[str] = mapped_column(String(24), default="TRACKING")
    entry_conf: Mapped[float] = mapped_column(Float, default=0.0)


class FiveCamVideoEvent(Base):
    __tablename__ = "va5_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("va5_sessions.id"), index=True)
    camera_id: Mapped[str] = mapped_column(String(20), index=True)
    zone_id: Mapped[str | None] = mapped_column(String(20), nullable=True)
    event_type: Mapped[str] = mapped_column(String(40), index=True)
    basket_id: Mapped[str | None] = mapped_column(String(48), nullable=True)
    batch_id: Mapped[str | None] = mapped_column(String(48), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    detail: Mapped[dict] = mapped_column(JSON, default=dict)


class FiveCamVideoDetection(Base):
    __tablename__ = "va5_detections"
    __table_args__ = (Index("ix_va5_dets_session_cam_time", "session_id", "camera_id", "video_time_s"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("va5_sessions.id"), index=True)
    camera_id: Mapped[str] = mapped_column(String(20))
    frame_idx: Mapped[int] = mapped_column(Integer)
    video_time_s: Mapped[float] = mapped_column(Float)
    tracker_id: Mapped[int] = mapped_column(Integer)
    basket_id: Mapped[str | None] = mapped_column(String(48), nullable=True)
    class_name: Mapped[str] = mapped_column(String(32))
    confidence: Mapped[float] = mapped_column(Float)
    bbox: Mapped[list] = mapped_column(JSON)
    zone_id: Mapped[str | None] = mapped_column(String(20), nullable=True)
