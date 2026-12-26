"""Additive module tables (Shifts, Settings, Notifications, Support, Revoked sessions).
Existing production tables are NOT touched - these are created by Base.metadata.create_all only if missing."""
from __future__ import annotations
from datetime import date, datetime
from sqlalchemy import (Boolean, Date, DateTime, ForeignKey, Integer, JSON, String, Text, UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column
from ..core.time_utils import utc_now
from .models import Base


# ---------- SHIFTS ----------
class Shift(Base):
    """Configurable shift. Timings are entered by the plant - nothing is pre-seeded or invented."""
    __tablename__ = "shifts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(40), unique=True)
    start_time: Mapped[str] = mapped_column(String(5))          # "HH:MM" 24h
    end_time: Mapped[str] = mapped_column(String(5))            # may be < start_time => crosses midnight
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[str] = mapped_column(String(80), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now)


class ShiftHandover(Base):
    """Handover note written by the outgoing person for a shift on a date."""
    __tablename__ = "shift_handovers"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    shift_id: Mapped[int] = mapped_column(ForeignKey("shifts.id"), index=True)
    shift_name: Mapped[str] = mapped_column(String(40))
    handover_date: Mapped[date] = mapped_column(Date, index=True)
    author_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    author_username: Mapped[str] = mapped_column(String(80))
    notes: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, index=True)


# ---------- SETTINGS ----------
class SystemSetting(Base):
    __tablename__ = "system_settings"
    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON)                    # {"v": <value>}
    updated_by: Mapped[str] = mapped_column(String(80), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now)


# ---------- NOTIFICATIONS ----------
class Notification(Base):
    """Notification generated from REAL events (anomalies, review items, backups). audience = who may see it."""
    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    dedupe_key: Mapped[str | None] = mapped_column(String(120), unique=True, nullable=True)
    severity: Mapped[str] = mapped_column(String(10), default="INFO", index=True)      # INFO | WARNING | CRITICAL
    category: Mapped[str] = mapped_column(String(20), default="SYSTEM", index=True)    # ANOMALY | REVIEW | SYSTEM
    audience: Mapped[str] = mapped_column(String(12), default="ALL")                   # ALL | SUPER_ADMIN
    title: Mapped[str] = mapped_column(String(160))
    message: Mapped[str] = mapped_column(Text, default="")
    link: Mapped[str] = mapped_column(String(120), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, index=True)


class NotificationRead(Base):
    __tablename__ = "notification_reads"
    __table_args__ = (UniqueConstraint("notification_id", "user_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    notification_id: Mapped[int] = mapped_column(ForeignKey("notifications.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    read_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


class NotificationPreference(Base):
    __tablename__ = "notification_preferences"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    data: Mapped[dict] = mapped_column(JSON, default=dict)       # {"muted_categories": [...], "min_severity": "INFO"}


# ---------- SUPPORT ----------
class SupportTicket(Base):
    __tablename__ = "support_tickets"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    username: Mapped[str] = mapped_column(String(80))
    category: Mapped[str] = mapped_column(String(30), default="GENERAL")
    subject: Mapped[str] = mapped_column(String(160))
    message: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="OPEN", index=True)        # OPEN | IN_PROGRESS | RESOLVED | CLOSED
    response: Mapped[str] = mapped_column(Text, default="")
    responded_by: Mapped[str] = mapped_column(String(80), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now)


# ---------- SESSION REVOCATION ----------
class RevokedToken(Base):
    """Logged-out / replaced session tokens (jti). Server-side logout = real invalidation, not only cookie clearing."""
    __tablename__ = "revoked_tokens"
    jti: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    revoked_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


# ---------- CLEANING VERIFICATION ----------
class CleaningVerification(Base):
    """Tank cleaning verification workflow (Drain -> Wash -> Wash Evidence -> Rinse -> Refill -> Operator -> Supervisor)."""
    __tablename__ = "cleaning_verifications"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    zone_id: Mapped[str] = mapped_column(String(20), index=True)
    tank_name: Mapped[str] = mapped_column(String(80))
    cycle_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    drain_done: Mapped[bool] = mapped_column(Boolean, default=False)
    wash_done: Mapped[bool] = mapped_column(Boolean, default=False)
    wash_evidence_note: Mapped[str] = mapped_column(Text, default="")
    rinse_done: Mapped[bool] = mapped_column(Boolean, default=False)
    refill_done: Mapped[bool] = mapped_column(Boolean, default=False)
    operator_verified_by: Mapped[str] = mapped_column(String(80), default="")
    operator_verified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    supervisor_approved_by: Mapped[str] = mapped_column(String(80), default="")
    supervisor_approved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="PENDING", index=True)  # PENDING | IN_PROGRESS | AWAITING_APPROVAL | APPROVED
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now)


# ---------- ALERT LIFECYCLE ----------
class AlertLifecycle(Base):
    """Tracks acknowledge / resolve / assign / escalate lifecycle for operational alerts."""
    __tablename__ = "alert_lifecycles"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    alert_key: Mapped[str] = mapped_column(String(160), unique=True, index=True)
    alert_type: Mapped[str] = mapped_column(String(60), index=True)
    severity: Mapped[str] = mapped_column(String(20), default="warning")
    zone_id: Mapped[str | None] = mapped_column(String(20), nullable=True)
    basket_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    message: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(24), default="ACTIVE", index=True)  # ACTIVE | ACKNOWLEDGED | RESOLVED | ESCALATED
    assigned_owner: Mapped[str] = mapped_column(String(80), default="")
    acknowledged_by: Mapped[str] = mapped_column(String(80), default="")
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    resolved_by: Mapped[str] = mapped_column(String(80), default="")
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    escalated_by: Mapped[str] = mapped_column(String(80), default="")
    escalated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    escalation_reason: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now)


# ---------- PRODUCTION TARGETS ----------
class ProductionTarget(Base):
    """Configurable production and cycle-time targets per period."""
    __tablename__ = "production_targets"
    period_key: Mapped[str] = mapped_column(String(24), primary_key=True)  # today | 7d | month
    target_baskets: Mapped[int] = mapped_column(Integer, default=40)
    target_cycle_time_s: Mapped[float] = mapped_column(Integer, default=900)
    updated_by: Mapped[str] = mapped_column(String(80), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now)
