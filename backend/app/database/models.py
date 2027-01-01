from __future__ import annotations
from datetime import date, datetime
from sqlalchemy import (Date, DateTime, Float, ForeignKey, Integer, String, Text,
                        UniqueConstraint, JSON, BigInteger, Boolean)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from ..core.time_utils import utc_now


class Base(DeclarativeBase):
    pass


class Camera(Base):
    __tablename__ = "cameras"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    rtsp_url: Mapped[str | None] = mapped_column(Text, nullable=True)  # legacy compatibility; never returned unmasked
    ip_address: Mapped[str | None] = mapped_column(String(255), nullable=True)
    username: Mapped[str | None] = mapped_column(String(120), nullable=True)
    password_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    onvif_port: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_tested_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_test_status: Mapped[str | None] = mapped_column(String(30), nullable=True)
    last_test_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


class ZoneConfig(Base):
    """One polygon per process zone per camera. Pixels of the stored resolution; the stored
    resolution lets the runtime rescale if a source has a different frame size."""
    __tablename__ = "zone_configs"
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
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now)


class Batch(Base):
    """One row = ONE BASKET. `batch_id` = BASKET id (RCPL-YYYYMMDD-NNNN, kept under its old column name so existing
    databases keep working); `group_id` = BATCH id (BATCH-YYYYMMDD-NNN) shared by the baskets processed together."""
    __tablename__ = "batches"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    group_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    basket_no: Mapped[int] = mapped_column(Integer, default=1)
    camera_id: Mapped[str] = mapped_column(String(40), default="CAM-01")
    source_kind: Mapped[str] = mapped_column(String(10), default="video")   # video | live
    source_ref: Mapped[str] = mapped_column(String(200), default="")
    session_id: Mapped[str | None] = mapped_column(ForeignKey("analysis_sessions.id"), nullable=True, index=True)
    video_job_id: Mapped[str | None] = mapped_column(ForeignKey("video_jobs.id"), nullable=True, index=True)
    first_detected_at: Mapped[datetime] = mapped_column(DateTime)
    process_start_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    process_end_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    total_duration_s: Mapped[float | None] = mapped_column(Float, nullable=True)
    current_zone: Mapped[str | None] = mapped_column(String(20), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="ACTIVE", index=True)
    review_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    tracking_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    visits: Mapped[list["ZoneVisit"]] = relationship(back_populates="batch", cascade="all, delete-orphan",
                                                     order_by="ZoneVisit.entry_at")
    events: Mapped[list["BatchEvent"]] = relationship(back_populates="batch", cascade="all, delete-orphan",
                                                      order_by="BatchEvent.id")


class ZoneVisit(Base):
    __tablename__ = "zone_visits"
    __table_args__ = (UniqueConstraint("batch_pk", "zone_id", "visit_no"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_pk: Mapped[int] = mapped_column(ForeignKey("batches.id"), index=True)
    zone_id: Mapped[str] = mapped_column(String(20))
    visit_no: Mapped[int] = mapped_column(Integer, default=1)
    entry_at: Mapped[datetime] = mapped_column(DateTime)
    exit_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    duration_s: Mapped[float | None] = mapped_column(Float, nullable=True)
    batch: Mapped[Batch] = relationship(back_populates="visits")


class BatchEvent(Base):
    __tablename__ = "batch_events"
    __table_args__ = (UniqueConstraint("batch_pk", "event_key"),)   # blocks duplicate events
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_pk: Mapped[int] = mapped_column(ForeignKey("batches.id"), index=True)
    event_key: Mapped[str] = mapped_column(String(80))
    event_type: Mapped[str] = mapped_column(String(40))
    zone_id: Mapped[str | None] = mapped_column(String(20), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime)
    detail: Mapped[str] = mapped_column(Text, default="")
    batch: Mapped[Batch] = relationship(back_populates="events")


class Anomaly(Base):
    """Observations deliberately NOT turned into a batch (e.g. a loaded basket first seen mid-process)."""
    __tablename__ = "anomalies"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime)
    camera_id: Mapped[str] = mapped_column(String(40), default="CAM-01")
    kind: Mapped[str] = mapped_column(String(40))
    detail: Mapped[str] = mapped_column(Text, default="")
    source_ref: Mapped[str] = mapped_column(String(200), default="")


class VideoJob(Base):
    __tablename__ = "video_jobs"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    filename: Mapped[str] = mapped_column(String(300))
    path: Mapped[str] = mapped_column(Text)
    size_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    received_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    status: Mapped[str] = mapped_column(String(20), default="UPLOADING")  # UPLOADING|READY|FAILED
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fps: Mapped[float | None] = mapped_column(Float, nullable=True)
    duration_s: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


class AnalysisSessionRecord(Base):
    """Persistent history and final summary for each analysis session."""
    __tablename__ = "analysis_sessions"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    kind: Mapped[str] = mapped_column(String(10), default="video")
    camera_id: Mapped[str] = mapped_column(String(40), default="CAM-01")
    upload_id: Mapped[str | None] = mapped_column(ForeignKey("video_jobs.id"), nullable=True, index=True)
    source_label: Mapped[str] = mapped_column(String(300), default="")
    status: Mapped[str] = mapped_column(String(30), default="CREATED", index=True)
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    frames_analysed: Mapped[int] = mapped_column(Integer, default=0)
    total_frames: Mapped[int] = mapped_column(Integer, default=0)
    video_pos_s: Mapped[float] = mapped_column(Float, default=0.0)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now)


class DigitalLog(Base):
    """Digital Dashboard: oru Impregnation Process Log Sheet (date + shift-ku oru sheet).
    Table rows, footer, signatures ellam `data` JSON-la save aagum, so paper sheet-la field add panna migration venam."""
    __tablename__ = "digital_logs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    log_date: Mapped[date] = mapped_column(Date, index=True)
    shift: Mapped[str] = mapped_column(String(10), default="I")
    operator_name: Mapped[str] = mapped_column(String(120), default="")
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now)

class User(Base):
    """Authenticated application users and their assigned roles."""
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(120))
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(20), index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    # Additive enterprise administration metadata (all nullable/defaulted for full backward compatibility)
    email: Mapped[str | None] = mapped_column(String(160), nullable=True)
    employee_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    department: Mapped[str | None] = mapped_column(String(120), nullable=True)
    designation: Mapped[str | None] = mapped_column(String(120), nullable=True)
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False)
    is_locked: Mapped[bool] = mapped_column(Boolean, default=False)
    failed_login_attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_activity_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_password_reset_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    account_expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    activate_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class ReviewHistory(Base):
    """Append-only record of explicit basket review decisions."""
    __tablename__ = "review_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    basket_id: Mapped[str] = mapped_column(String(80), index=True)
    reviewer_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    reviewer_username: Mapped[str] = mapped_column(String(80))
    decision: Mapped[str] = mapped_column(String(20))
    previous_status: Mapped[str] = mapped_column(String(30), default="NEEDS_REVIEW")
    reason: Mapped[str] = mapped_column(Text, default="")
    decided_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, index=True)


class AuditLog(Base):
    """Application activity history with an optional authenticated actor."""
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    actor_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    actor_username: Mapped[str] = mapped_column(String(80), default="")
    action: Mapped[str] = mapped_column(String(80), index=True)
    resource_type: Mapped[str] = mapped_column(String(80), default="")
    resource_id: Mapped[str] = mapped_column(String(120), default="")
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, index=True)

class PasswordRecoveryRequest(Base):
    """Tracks internal password recovery requests for administrator review."""
    __tablename__ = "password_recovery_requests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    username: Mapped[str] = mapped_column(String(80), index=True)
    status: Mapped[str] = mapped_column(String(20), default="PENDING", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, index=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    reviewer_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    reviewer_username: Mapped[str] = mapped_column(String(80), default="")
    resolution_note: Mapped[str] = mapped_column(String(500), default="")



# ===== MACHINE CONNECTION MODELS =====
class Machine(Base):
    """Vendor-independent factory machine connection profile."""
    __tablename__ = "machines"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    location: Mapped[str] = mapped_column(String(160), default="")
    controller_make: Mapped[str] = mapped_column(String(120), default="")
    controller_model: Mapped[str] = mapped_column(String(120), default="")
    protocol: Mapped[str] = mapped_column(String(30), default="NOT_CONFIGURED")
    endpoint: Mapped[str | None] = mapped_column(Text, nullable=True)
    config: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="NOT_CONFIGURED", index=True)
    last_communication_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_error: Mapped[str] = mapped_column(Text, default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now)


class MachineTelemetry(Base):
    __tablename__ = "machine_telemetry"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    machine_id: Mapped[str] = mapped_column(ForeignKey("machines.id"), index=True)
    parameter: Mapped[str] = mapped_column(String(100), index=True)
    value: Mapped[float] = mapped_column(Float)
    unit: Mapped[str] = mapped_column(String(30), default="")
    quality: Mapped[str] = mapped_column(String(20), default="GOOD")
    source_timestamp: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    received_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, index=True)


class MachineConnectionLog(Base):
    __tablename__ = "machine_connection_logs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    machine_id: Mapped[str] = mapped_column(ForeignKey("machines.id"), index=True)
    level: Mapped[str] = mapped_column(String(20), default="INFO")
    event: Mapped[str] = mapped_column(String(80))
    message: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, index=True)
