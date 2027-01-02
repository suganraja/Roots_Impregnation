import logging
from contextlib import contextmanager
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool
from ..core.config import get_settings
from .models import Base
from . import models_ext  # noqa: F401  (registers the additive module tables on Base)
from . import global_live_models  # noqa: F401 (registers Global LIVE tables on Base)
from . import video_analysis_models  # noqa: F401 (registers isolated 5-cam Video Analysis tables on Base)
from . import method2_models  # noqa: F401 (registers additive Method 2 queue/route tables on Base)

_log = logging.getLogger("roots_impregnation.db")
_engine = None
_Session = None


def init_db(url: str | None = None):
    """(Re)initialise the engine. Tests pass their own URL."""
    global _engine, _Session
    explicit = url is not None            # tests / scripts own URL kudutha adhu create pannalaam
    settings = get_settings()
    url = url or settings.database_url
    if url.startswith("sqlite"):
        from sqlalchemy.engine import make_url
        db_file = make_url(url).database
        if db_file and db_file != ":memory:":
            import os
            abs_db = os.path.abspath(db_file)
            if not os.path.exists(abs_db):
                # Hidden empty-DB fallback block: configured DB illana clear error, auto-create illa.
                if not (explicit or settings.allow_create_db):
                    raise RuntimeError(
                        f"Configured SQLite database not found: {abs_db}. "
                        "Startup stopped so an empty database is not created silently. "
                        "Fix DATABASE_URL in backend/.env, or set ALLOW_CREATE_DB=true for a fresh install.")
                os.makedirs(os.path.dirname(abs_db), exist_ok=True)
            _log.info("Using SQLite database: %s", abs_db)   # path mattum, credentials illa
    kw = {"connect_args": {"check_same_thread": False}} if url.startswith("sqlite") else {}
    if url.startswith("sqlite"):
        from sqlalchemy.engine import make_url
        if make_url(url).database not in (None, ":memory:"):
            kw["poolclass"] = NullPool
    _engine = create_engine(url, future=True, **kw)
    if url.startswith("sqlite"):
        @event.listens_for(_engine, "connect")
        def _pragma(conn, _):
            cur = conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.execute("PRAGMA busy_timeout=5000")
            cur.execute("PRAGMA journal_mode=WAL")
            cur.close()
    Base.metadata.create_all(_engine)
    _migrate(_engine)
    _protect_audit(_engine)
    _Session = sessionmaker(_engine, expire_on_commit=False, future=True)
    return _engine


def _migrate(engine):
    """Tiny forward-only migration: add the Batch-ID columns to a database created by an older version."""
    insp = inspect(engine)
    tables = set(insp.get_table_names())

    # Camera connection fields are additive; legacy RTSP data and camera IDs remain untouched.
    if "cameras" in tables:
        camera_cols = {c["name"] for c in insp.get_columns("cameras")}
        camera_additions = {
            "ip_address": "VARCHAR(255)",
            "username": "VARCHAR(120)",
            "password_encrypted": "TEXT",
            "onvif_port": "INTEGER",
            "last_tested_at": "DATETIME",
            "last_test_status": "VARCHAR(30)",
            "last_test_error": "TEXT",
        }
        with engine.begin() as c:
            for column, sql_type in camera_additions.items():
                if column not in camera_cols:
                    c.execute(text(f"ALTER TABLE cameras ADD COLUMN {column} {sql_type}"))

    # Global LIVE zone configs: additive version/activation columns (existing rows keep version 1, active).
    if "global_live_zone_configs" in tables:
        glz_cols = {c["name"] for c in insp.get_columns("global_live_zone_configs")}
        glz_additions = {
            "version": "INTEGER DEFAULT 1",
            "is_active": "INTEGER DEFAULT 1",
            "created_at": "DATETIME",
        }
        with engine.begin() as c:
            for column, sql_type in glz_additions.items():
                if column not in glz_cols:
                    c.execute(text(f"ALTER TABLE global_live_zone_configs ADD COLUMN {column} {sql_type}"))

    # Users table: additive enterprise administration metadata (preserves all existing users, hashes, roles).
    if "users" in tables:
        user_cols = {c["name"] for c in insp.get_columns("users")}
        user_additions = {
            "email": "VARCHAR(160)",
            "employee_id": "VARCHAR(80)",
            "department": "VARCHAR(120)",
            "designation": "VARCHAR(120)",
            "must_change_password": "INTEGER DEFAULT 0",
            "is_locked": "INTEGER DEFAULT 0",
            "failed_login_attempts": "INTEGER DEFAULT 0",
            "last_activity_at": "DATETIME",
            "last_password_reset_at": "DATETIME",
            "account_expires_at": "DATETIME",
            "activate_at": "DATETIME",
        }
        with engine.begin() as c:
            for column, sql_type in user_additions.items():
                if column not in user_cols:
                    c.execute(text(f"ALTER TABLE users ADD COLUMN {column} {sql_type}"))

    if "batches" not in tables:
        return
    cols = {c["name"] for c in insp.get_columns("batches")}
    with engine.begin() as c:
        if "group_id" not in cols:
            c.execute(text("ALTER TABLE batches ADD COLUMN group_id VARCHAR(40)"))
            c.execute(text("CREATE INDEX IF NOT EXISTS ix_batches_group_id ON batches (group_id)"))
        if "basket_no" not in cols:
            c.execute(text("ALTER TABLE batches ADD COLUMN basket_no INTEGER DEFAULT 1"))
        if "session_id" not in cols:
            c.execute(text("ALTER TABLE batches ADD COLUMN session_id VARCHAR(40) REFERENCES analysis_sessions(id)"))
            c.execute(text("CREATE INDEX IF NOT EXISTS ix_batches_session_id ON batches (session_id)"))
        if "video_job_id" not in cols:
            c.execute(text("ALTER TABLE batches ADD COLUMN video_job_id VARCHAR(40) REFERENCES video_jobs(id)"))
            c.execute(text("CREATE INDEX IF NOT EXISTS ix_batches_video_job_id ON batches (video_job_id)"))


def _protect_audit(engine):
    """Audit log append-only: SQLite triggers block UPDATE and DELETE on audit_logs (protected audit records)."""
    if engine.dialect.name != "sqlite":
        return
    with engine.begin() as c:
        c.execute(text("CREATE TRIGGER IF NOT EXISTS audit_logs_no_update BEFORE UPDATE ON audit_logs "
                       "BEGIN SELECT RAISE(ABORT, 'audit_logs is append-only'); END"))
        c.execute(text("CREATE TRIGGER IF NOT EXISTS audit_logs_no_delete BEFORE DELETE ON audit_logs "
                       "BEGIN SELECT RAISE(ABORT, 'audit_logs is append-only'); END"))


def get_engine():
    if _engine is None:
        init_db()
    return _engine


@contextmanager
def session_scope():
    if _Session is None:
        init_db()
    s = _Session()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()
