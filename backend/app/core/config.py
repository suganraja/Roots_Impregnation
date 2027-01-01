"""Central configuration. Every value can be overridden from backend/.env or the environment."""
from functools import lru_cache
import os
from pathlib import Path
from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from cryptography.fernet import Fernet

BACKEND_DIR = Path(__file__).resolve().parents[2]
ENV_FILE = BACKEND_DIR / ".env"


def _load_dotenv_stdlib(env_path: Path) -> bool:
    """Populate os.environ from .env without requiring python-dotenv.

    Real environment variables always win (os.environ.setdefault).
    Never prints, logs, or exposes values.
    """
    if not env_path.is_file():
        return False
    for raw_line in env_path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        if key:
            os.environ.setdefault(key, val)
    return True


_load_dotenv_stdlib(ENV_FILE)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ENV_FILE),
        env_file_encoding="utf-8-sig",
        case_sensitive=False,
        extra="ignore",
    )

    model_path: str = str(BACKEND_DIR / "models" / "best.pt")
    database_url: str = f"sqlite:///{(BACKEND_DIR / 'data' / 'RCPL_FULL.db').as_posix()}"
    data_dir: str = str(BACKEND_DIR / "data")
    # false => configured SQLite file illana startup STOP aagum (silent-a empty DB create aagaadhu).
    # Fresh install-ku mattum ALLOW_CREATE_DB=true set pannunga.
    allow_create_db: bool = False
    batch_prefix: str = "RCPL"       # BASKET id prefix  -> RCPL-20261124-0007
    group_prefix: str = "BATCH"      # BATCH id prefix   -> BATCH-20261124-001 (baskets that travel together)
    default_camera_id: str = "CAM-01"

    # detection
    conf_threshold: float = 0.35
    iou_threshold: float = 0.5
    imgsz: int = 640
    device: str = "auto"            # auto | cpu | 0
    process_fps: float = 5.0        # frames analysed per second of video time
    camera_preview_fps: float = Field(default=5.0, ge=1.0, le=30.0)
    camera_preview_width: int = Field(default=640, ge=320, le=1920)
    camera_open_timeout_ms: int = Field(default=5000, ge=500, le=10000)
    camera_read_timeout_ms: int = Field(default=5000, ge=500, le=10000)
    camera_jpeg_quality: int = Field(default=75, ge=40, le=95)
    camera_reconnect_max_s: float = Field(default=15.0, ge=2.0, le=60.0)

    # zone rules (overridable per run from the UI)
    enter_fraction: float = 0.80    # share of basket box inside zone => "fully inside"
    exit_fraction: float = 0.03     # share of basket box still inside zone => "completely left"
    enter_confirm_s: float = 2.0
    exit_confirm_s: float = 2.0
    # Wash route: True = Z4->Z5 / Z6->Z7 mattum; False = endha Cold + endha Hot
    wash_route_paired: bool = True
    max_hidden_s: float = 900.0     # hidden longer than this => record a process warning (never auto-exited)
    reassoc_max_gap_s: float = 120.0
    reassoc_max_dist_px: float = 350.0
    camera_gap_review_s: float = 30.0
    min_track_frames: int = 3
    tank_hidden_max_s: float = 6 * 3600.0   # a basket hidden INSIDE a tank may stay hidden this long and keep its ID
    tank_capacity: int = 2                  # baskets that fit in the first (VIP) tank at once
    stack_order: str = "LIFO"               # LIFO: last basket in a tank is the first out | FIFO | NONE (flag for review)
    baskets_per_batch: int = 2              # baskets processed together under one Batch ID

    # upload
    max_upload_bytes: int = 2 * 1024 ** 3
    chunk_size: int = 8 * 1024 * 1024
    allowed_extensions: str = ".mp4"

    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    auth_secret_key: str            # REQUIRED: min 32 chars (generate with scripts/generate_secret.py)
    camera_encryption_key: str       # Dedicated Fernet key for camera credentials
    cookie_secure: bool = False     # true when served over HTTPS (also auto-true if request scheme is https)
    backup_dir: str = ""            # empty => <data_dir>/backups

    # ---- Secret strength check (reject weak or placeholder keys before startup) ----
    @field_validator("auth_secret_key")
    @classmethod
    def _strong_secret(cls, v: str) -> str:
        if len(v) < 32 or v.upper().startswith("CHANGE_ME"):
            raise ValueError("AUTH_SECRET_KEY must be at least 32 characters and not the placeholder. "
                             "Run: python scripts/generate_secret.py")
        return v


    @field_validator("camera_encryption_key")
    @classmethod
    def _valid_camera_encryption_key(cls, v: str) -> str:
        try:
            Fernet(v.encode("ascii"))
        except Exception:
            raise ValueError("CAMERA_ENCRYPTION_KEY must be a valid Fernet key")
        return v


@lru_cache
def get_settings() -> Settings:
    return Settings()
