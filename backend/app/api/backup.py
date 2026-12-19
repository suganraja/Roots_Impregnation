"""Data Backup & Recovery (SUPER_ADMIN only) for the SQLite production database.
* Backup  : consistent online copy using SQLite's backup API (safe while the app runs).
* Verify  : SHA-256 + PRAGMA integrity_check + required-table check.
* Restore : needs typed confirmation, refuses while an analysis is running, ALWAYS takes a 'prerestore' backup first
            (that is the rollback point - restore it the same way), verifies the file before touching live data.
* Retention: keeps newest N manual backups (System Settings); prerestore backups are never auto-deleted.
Backup metadata lives in sidecar .json files (NOT in the DB) so a restore cannot erase the backup history."""
from __future__ import annotations
import hashlib
import json
import os
import re
import sqlite3
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .auth import require_roles
from .sessions import registry
from .notifications import notify
from ..core.audit import write_audit
from ..core.config import get_settings
from ..core.runtime_settings import get_setting
from ..core.time_utils import utc_now
from ..database import session as dbsession
from ..database.models import User
from ..database.session import get_engine, session_scope

router = APIRouter(prefix="/api/backup", tags=["backup"], dependencies=[Depends(require_roles("SUPER_ADMIN"))])
NAME_RE = re.compile(r"^rcpl_(manual|prerestore)_\d{8}_\d{6}(_\d+)?\.db$")      # blocks path traversal
REQUIRED_TABLES = {"users", "batches", "audit_logs"}


class BackupBody(BaseModel):
    note: str = Field(default="", max_length=200)


class RestoreBody(BaseModel):
    confirm: str            # must equal "RESTORE <backup file name>"


# ---------- helpers ----------
def _live_path() -> str:
    url = get_engine().url
    if url.get_backend_name() != "sqlite":
        raise HTTPException(501, "Backup & restore here supports SQLite only. Use your database's own tooling for other engines.")
    return url.database


def _dir() -> Path:
    s = get_settings()
    d = Path(s.backup_dir or os.path.join(s.data_dir, "backups"))
    d.mkdir(parents=True, exist_ok=True)
    return d


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def _check_db(p: Path) -> tuple[bool, str]:
    try:
        con = sqlite3.connect(f"file:{p.as_posix()}?mode=ro", uri=True)
        try:
            res = con.execute("PRAGMA integrity_check").fetchone()[0]
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        finally:
            con.close()
    except sqlite3.Error as e:
        return False, f"Cannot open: {e}"
    if res != "ok":
        return False, f"Integrity check failed: {res}"
    missing = REQUIRED_TABLES - tables
    if missing:
        return False, f"Missing tables: {', '.join(sorted(missing))}"
    return True, "ok"


def _meta(p: Path) -> dict:
    m = p.with_suffix(".json")
    return json.loads(m.read_text()) if m.exists() else {}


def _describe(p: Path) -> dict:
    m = _meta(p)
    return dict(name=p.name, kind=m.get("kind") or ("prerestore" if "prerestore" in p.name else "manual"),
                size_bytes=p.stat().st_size, created_at=m.get("created_at"), created_by=m.get("created_by", ""),
                note=m.get("note", ""), sha256=m.get("sha256"))


def _resolve(name: str) -> Path:
    if not NAME_RE.match(name):
        raise HTTPException(400, "Invalid backup name")
    p = _dir() / name
    if not p.is_file():
        raise HTTPException(404, "Backup not found")
    return p


def make_backup(kind: str, note: str, who: str) -> dict:
    live = _live_path()
    d = _dir()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    name, n = f"rcpl_{kind}_{stamp}.db", 0
    while (d / name).exists():
        n += 1
        name = f"rcpl_{kind}_{stamp}_{n}.db"
    final, tmp = d / name, d / (name + ".part")
    src = sqlite3.connect(live)
    dst = sqlite3.connect(tmp)
    try:
        src.backup(dst)                         # consistent snapshot even while writers are active
    finally:
        dst.close()
        src.close()
    ok, msg = _check_db(tmp)
    if not ok:
        tmp.unlink(missing_ok=True)
        raise HTTPException(500, f"Backup failed verification: {msg}")
    os.replace(tmp, final)
    meta = dict(kind=kind, created_at=utc_now().isoformat(timespec="seconds"), created_by=who, note=note,
                sha256=_sha(final), size_bytes=final.stat().st_size)
    final.with_suffix(".json").write_text(json.dumps(meta, indent=2))
    return _describe(final)


def _prune():
    keep = int(get_setting("backup.retention_count"))
    manual = sorted((p for p in _dir().glob("rcpl_manual_*.db")), key=lambda p: p.name, reverse=True)
    for old in manual[keep:]:
        old.unlink(missing_ok=True)
        old.with_suffix(".json").unlink(missing_ok=True)


# ---------- endpoints ----------
@router.get("")
def list_backups():
    _live_path()
    items = sorted((_describe(p) for p in _dir().glob("rcpl_*.db")), key=lambda x: x["name"], reverse=True)
    return dict(items=items, retention_count=get_setting("backup.retention_count"))


@router.post("", status_code=201)
def create_backup(body: BackupBody, actor: User = Depends(require_roles("SUPER_ADMIN"))):
    info = make_backup("manual", body.note, actor.username)
    _prune()
    with session_scope() as db:
        write_audit(db, actor, "BACKUP_CREATED", "BACKUP", info["name"], {"size_bytes": info["size_bytes"]})
        notify(db, "INFO", "SYSTEM", f"Backup created: {info['name']}", f"By {actor.username}", "/backup", "SUPER_ADMIN")
    return info


@router.get("/{name}/verify")
def verify_backup(name: str, actor: User = Depends(require_roles("SUPER_ADMIN"))):
    p = _resolve(name)
    ok, msg = _check_db(p)
    expected = _meta(p).get("sha256")
    sha_ok = (expected is None) or (expected == _sha(p))
    with session_scope() as db:
        write_audit(db, actor, "BACKUP_VERIFIED" if (ok and sha_ok) else "BACKUP_VERIFY_FAILED", "BACKUP", name, {"message": msg})
    return dict(name=name, integrity_ok=ok, checksum_ok=sha_ok, message=msg if ok else msg,
                has_checksum=expected is not None, valid=ok and sha_ok)


@router.get("/{name}/download")
def download_backup(name: str, actor: User = Depends(require_roles("SUPER_ADMIN"))):
    p = _resolve(name)
    with session_scope() as db:
        write_audit(db, actor, "BACKUP_DOWNLOADED", "BACKUP", name)
    return FileResponse(p, media_type="application/octet-stream", filename=name)


@router.post("/{name}/restore")
def restore_backup(name: str, body: RestoreBody, actor: User = Depends(require_roles("SUPER_ADMIN"))):
    p = _resolve(name)
    if body.confirm.strip() != f"RESTORE {name}":
        raise HTTPException(400, f'Confirmation text must be exactly: RESTORE {name}')
    busy = [s.id for s in registry.all_sessions() if registry.is_active(s)]
    if busy:
        raise HTTPException(409, "Stop all running analysis / live sessions before restoring.")
    ok, msg = _check_db(p)
    expected = _meta(p).get("sha256")
    if not ok or (expected and expected != _sha(p)):
        raise HTTPException(422, f"Backup is not valid, restore refused ({msg if not ok else 'checksum mismatch'}).")

    rollback = make_backup("prerestore", f"Automatic rollback point before restoring {name}", actor.username)   # rollback point
    live = _live_path()
    engine = get_engine()
    engine.dispose()                                    # release pooled connections
    try:
        src = sqlite3.connect(f"file:{p.as_posix()}?mode=ro", uri=True)
        dst = sqlite3.connect(live, timeout=30)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
    except sqlite3.Error as e:
        dbsession.init_db()
        raise HTTPException(500, f"Restore failed, live database was not replaced: {e}. Rollback point: {rollback['name']}")
    dbsession.init_db()                                 # re-open + forward-only migrations for older backups
    with session_scope() as db:
        write_audit(db, actor, "BACKUP_RESTORED", "BACKUP", name, {"rollback_point": rollback["name"]})
        notify(db, "CRITICAL", "SYSTEM", f"Database restored from {name}", f"By {actor.username}. Rollback point: {rollback['name']}", "/backup", "SUPER_ADMIN")
    return dict(restored=name, rollback_point=rollback["name"],
                message="Restore complete. Users may need to log in again. To undo, restore the rollback point.")
