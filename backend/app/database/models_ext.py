"""Additive module tables (Shifts, Settings, Notifications, Support, Revoked sessions).
Existing production tables are NOT touched - these are created by Base.metadata.create_all only if missing."""
from __future__ import annotations
from datetime import date, datetime
from sqlalchemy import (Boolean, Date, DateTime, ForeignKey, Integer, JSON, String, Text, UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column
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
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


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
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


# ---------- SETTINGS ----------
class SystemSetting(Base):
    __tablename__ = "system_settings"
    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON)                    # {"v": <value>}
    updated_by: Mapped[str] = mapped_column(String(80), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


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
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class NotificationRead(Base):
    __tablename__ = "notification_reads"
    __table_args__ = (UniqueConstraint("notification_id", "user_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    notification_id: Mapped[int] = mapped_column(ForeignKey("notifications.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    read_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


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
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


# ---------- SESSION REVOCATION ----------
class RevokedToken(Base):
    """Logged-out / replaced session tokens (jti). Server-side logout = real invalidation, not only cookie clearing."""
    __tablename__ = "revoked_tokens"
    jti: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    revoked_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
