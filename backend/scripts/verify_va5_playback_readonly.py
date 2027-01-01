r"""Read-only diagnostic script for RCPL 5-Camera Recorded Video Analysis playback.

- Opens SQLite in READ-ONLY mode (`?mode=ro`) — never writes to or modifies any DB record.
- Never saves extracted frames, JPG/PNG screenshots, or temporary files.
- Never modifies or deletes original uploaded videos.
- Never stops, starts, or restarts Uvicorn.

Usage (Windows CMD):
    cd /d C:\Users\pc\Documents\RCPL-ROOTS\Roots_Impregnation\backend
    .venv\Scripts\python.exe scripts\verify_va5_playback_readonly.py
"""
from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import sys
import urllib.request

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import get_settings
from app.services.va5_playback_service import PlaybackDecodeError, va5_playback_service


def _sqlite_path_from_url(url: str) -> Path | None:
    if not url.startswith("sqlite"):
        return None
    raw = url.split("///", 1)[-1]
    return Path(raw).resolve()


def main() -> int:
    print("=== 1. LIVE SERVER OPENAPI CHECK (http://127.0.0.1:8000) ===")
    try:
        with urllib.request.urlopen("http://127.0.0.1:8000/openapi.json", timeout=5) as resp:
            spec = json.loads(resp.read().decode("utf-8"))
        paths = sorted(p for p in spec.get("paths", {}) if "video-analysis-5cam" in p)
        has_mjpeg = any(p.endswith("/mjpeg") for p in paths)
        has_frame = any(p.endswith("/frame") for p in paths)
        has_stream = any(p.endswith("/stream") for p in paths)
        print(
            f"Server reachable: YES | /frame={has_frame} | /mjpeg={has_mjpeg} | /stream={has_stream}"
        )
        if not has_frame or not has_mjpeg or not has_stream:
            print("ACTION: Running Uvicorn process is OUTDATED (reload=False). Restart safely ONLY after checking active sessions below.")
    except Exception as exc:
        print(f"Server reachable: NO ({exc})")

    print("\n=== 2. READ-ONLY SESSION & UPLOAD METADATA CHECK ===")
    db_path = _sqlite_path_from_url(get_settings().database_url)
    if db_path is None or not db_path.is_file():
        print(f"SQLite DB not found: {db_path}")
        return 1

    conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        sessions = conn.execute(
            "SELECT id, name, status, progress, created_at FROM va5_sessions ORDER BY created_at DESC LIMIT 5"
        ).fetchall()
        for s in sessions:
            print(f"Session {s['id']} | status={s['status']} | progress={round((s['progress'] or 0)*100,1)}% | name={s['name']}")
        if not sessions:
            print("No va5_sessions found.")
            return 0

        req_sid = sys.argv[1] if len(sys.argv) > 1 else "VA5-9BABFDA47A"
        target_sid = req_sid if any(s["id"] == req_sid for s in sessions) else sessions[0]["id"]
        exists_row = conn.execute("SELECT id, status FROM va5_sessions WHERE id = ?", (req_sid,)).fetchone()
        if exists_row:
            target_sid = req_sid
            print(f"Requested session {req_sid} EXISTS (status={exists_row['status']})")
        else:
            print(f"Requested session {req_sid} NOT FOUND in DB — inspecting latest session {target_sid}")
        uploads = conn.execute(
            "SELECT camera_id, filename, stored_path, size_bytes, status, width, height, fps, total_frames "
            "FROM va5_uploads WHERE session_id = ? ORDER BY camera_id",
            (target_sid,),
        ).fetchall()
    finally:
        conn.close()

    print(f"\n=== 3. IN-MEMORY OPENCV DECODE & STREAM CHECK (Session {target_sid}) ===")
    va_root = Path(get_settings().data_dir).resolve() / "va5_uploads"
    print(f"Configured data_dir: {get_settings().data_dir}")
    print(f"va5_uploads exists: {va_root.is_dir()}")
    if va_root.is_dir():
        sub = sorted(p.name for p in va_root.iterdir() if p.is_dir())
        print(f"Session folders on disk ({len(sub)}): {sub[:10]}")
    if not uploads:
        print("No uploads found for latest session.")
        return 0

    for u in uploads:
        cam = u["camera_id"]
        fpath = Path(u["stored_path"])
        exists = fpath.is_file()
        print(f"\n[{cam}] {u['filename']} | exists={exists} | db_status={u['status']} | size={u['size_bytes']} B")
        print(f"  stored_path={fpath}")
        if not exists:
            print(f"  FAIL: Stored file missing on disk.")
            continue
        try:
            meta = va5_playback_service.probe_metadata(str(fpath))
            jpg0, _ = va5_playback_service.decode_single_frame_jpeg(str(fpath), time_s=0.0)
            jpg5, _ = va5_playback_service.decode_single_frame_jpeg(str(fpath), time_s=5.0)
            gen_fn, _ = va5_playback_service.create_mjpeg_stream(
                str(fpath), session_id=target_sid, camera_id=cam, start_s=0.0, speed=1.0
            )
            gen = gen_fn()
            first_chunk = next(gen, b"")
            gen.close()
            print(
                f"  OK: backend={meta['decoder_backend']} codec={meta['codec']} "
                f"{meta['width']}x{meta['height']} fps={meta['fps']} frames={meta['total_frames']} "
                f"dur={meta['duration_s']}s | f0_jpg={len(jpg0)}B seek5s_jpg={len(jpg5)}B mjpeg_chunk={len(first_chunk)}B"
            )
        except PlaybackDecodeError as exc:
            print(f"  DECODE FAIL: {exc}")
        except Exception as exc:
            print(f"  ERROR: {exc}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
