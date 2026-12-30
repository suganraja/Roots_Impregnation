"""Authenticated Basket Entry/Exit Image Evidence APIs."""
from __future__ import annotations

import csv
import hashlib
import io
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from fastapi.responses import Response, StreamingResponse
from sqlalchemy import func, select

from .auth import get_current_user
from ..core.config import get_settings
from ..core.time_utils import format_datetime, utc_now
from ..database.global_live_models import BasketImageEvidence
from ..database.session import session_scope
from ..services.evidence_capture_service import evaluate_image_quality, evidence_capture_service
from ..zones.store import ZONE_TEMPLATES

_ZONE_NAMES = {t["zone_id"]: t["name"] for t in ZONE_TEMPLATES}

router = APIRouter(
    prefix="/api/global-live/evidence",
    tags=["global-live-evidence"],
    dependencies=[Depends(get_current_user)],
)


_HISTORICAL_EVIDENCE_ROOTS: tuple[Path, ...] = (
    Path(r"C:\Users\pc\Documents\ROOTS\Roots_Impregnation\backend\data\evidence"),
)


def _approved_evidence_roots() -> list[tuple[Path, Path]]:
    """Return (data_dir, resolved_evidence_root) pairs: active first, then read-only historical."""
    active_data_dir = Path(get_settings().data_dir).resolve()
    roots: list[tuple[Path, Path]] = [(active_data_dir, (active_data_dir / "evidence").resolve())]
    for hist_ev_root in _HISTORICAL_EVIDENCE_ROOTS:
        resolved = hist_ev_root.resolve()
        if resolved != roots[0][1]:
            roots.append((resolved.parent, resolved))
    return roots


def _resolve_evidence_file(row: BasketImageEvidence) -> tuple[Path | None, str | None]:
    """Resolve evidence file read-only inside approved evidence directories.

    Checks:
      1. Exact stored path (absolute or relative, with or without leading 'evidence/').
      2. Constrained nested filename lookup filtered by basket_id (and batch_id if present).
         Ambiguous (>1) matches are rejected — never serves an arbitrary basket image.
    """
    if not row.file_path:
        return None, "No file path recorded"
    try:
        raw_path = Path(row.file_path)
        approved = _approved_evidence_roots()
        if raw_path.is_absolute():
            candidate = raw_path.resolve()
            if any(candidate.is_relative_to(ev_root) for _, ev_root in approved):
                if candidate.is_file() and candidate.stat().st_size > 0:
                    return candidate, None
                return candidate, None
            return None, "Invalid evidence path"

        # Reject any explicit traversal segments early before probing disk.
        if ".." in raw_path.parts:
            return None, "Invalid evidence path"

        first_valid: Path | None = None
        for data_dir, ev_root in approved:
            for base, rel in ((data_dir, raw_path), (ev_root, raw_path)):
                candidate = (base / rel).resolve()
                if not candidate.is_relative_to(ev_root):
                    return None, "Invalid evidence path"
                if first_valid is None:
                    first_valid = candidate
                if candidate.is_file() and candidate.stat().st_size > 0:
                    return candidate, None

        # Constrained nested lookup by filename + basket_id (optional batch_id tie-break)
        filename = raw_path.name
        if filename and row.basket_id:
            matches: list[Path] = []
            seen: set[Path] = set()
            for _, ev_root in approved:
                if not ev_root.is_dir():
                    continue
                for hit in ev_root.rglob(filename):
                    try:
                        resolved = hit.resolve()
                    except OSError:
                        continue
                    if not resolved.is_relative_to(ev_root) or not resolved.is_file():
                        continue
                    if resolved.stat().st_size <= 0 or resolved in seen:
                        continue
                    if row.basket_id not in resolved.parts:
                        continue
                    seen.add(resolved)
                    matches.append(resolved)
            if len(matches) == 1:
                return matches[0], None
            if len(matches) > 1:
                if row.batch_id:
                    narrowed = [m for m in matches if row.batch_id in m.parts]
                    if len(narrowed) == 1:
                        return narrowed[0], None
                return None, "Ambiguous evidence filename match"

        return first_valid, None
    except Exception:
        return None, "Invalid evidence path"


def _detect_mime_and_format(raw_bytes: bytes) -> tuple[str | None, str | None]:
    if len(raw_bytes) >= 3 and raw_bytes[:3] == b"\xff\xd8\xff":
        return "image/jpeg", "JPEG"
    if len(raw_bytes) >= 8 and raw_bytes[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png", "PNG"
    return None, None


def _inspect_evidence_file(row: BasketImageEvidence, include_sha256: bool = False) -> dict:
    """Read-only verification of evidence file existence, readability, format, and optional SHA-256."""
    capture_status = str(row.capture_status or "").upper()
    if capture_status != "SAVED":
        return {
            "file_exists": False,
            "image_readable": False,
            "file_size_bytes": None,
            "mime_type": None,
            "image_format": None,
            "quality_info": None,
            "verification_status": "CAPTURE FAILED" if capture_status else "VERIFICATION PENDING",
            "sha256": None,
            "error_detail": f"Capture status: {row.capture_status or 'UNKNOWN'}",
        }

    candidate, path_err = _resolve_evidence_file(row)
    if path_err or candidate is None or not candidate.is_file():
        return {
            "file_exists": False,
            "image_readable": False,
            "file_size_bytes": None,
            "mime_type": None,
            "image_format": None,
            "quality_info": None,
            "verification_status": "MISSING EVIDENCE",
            "sha256": None,
            "error_detail": path_err or "Evidence file missing on storage",
        }

    try:
        raw_bytes = candidate.read_bytes()
    except Exception:
        return {
            "file_exists": True,
            "image_readable": False,
            "file_size_bytes": None,
            "mime_type": None,
            "image_format": None,
            "quality_info": None,
            "verification_status": "FILE CORRUPTED",
            "sha256": None,
            "error_detail": "Unable to read evidence file",
        }

    size_bytes = len(raw_bytes)
    if size_bytes == 0:
        return {
            "file_exists": True,
            "image_readable": False,
            "file_size_bytes": 0,
            "mime_type": None,
            "image_format": None,
            "quality_info": None,
            "verification_status": "FILE CORRUPTED",
            "sha256": None,
            "error_detail": "Evidence file is empty (0 bytes)",
        }

    mime_type, img_fmt = _detect_mime_and_format(raw_bytes)
    quality_info = None
    try:
        quality_info = evaluate_image_quality(raw_bytes)
    except Exception:
        quality_info = None

    readable = bool(mime_type) and (quality_info is not None)
    sha256 = hashlib.sha256(raw_bytes).hexdigest() if include_sha256 else None
    return {
        "file_exists": True,
        "image_readable": readable,
        "file_size_bytes": size_bytes,
        "mime_type": mime_type,
        "image_format": img_fmt,
        "quality_info": quality_info,
        "verification_status": "SAVED SUCCESSFULLY" if readable else "FILE CORRUPTED",
        "sha256": sha256,
        "error_detail": None if readable else "Corrupted or unsupported image data",
    }


def _serialize_evidence(row: BasketImageEvidence, include_sha256: bool = False) -> dict:
    inspect = _inspect_evidence_file(row, include_sha256=include_sha256)
    quality_info = inspect["quality_info"]
    has_image = row.capture_status == "SAVED" and inspect["file_exists"]
    return {
        "id": row.id,
        "evidence_id": row.id,
        "global_basket_id": row.global_basket_id,
        "batch_id": row.batch_id,
        "basket_id": row.basket_id,
        "camera_id": row.camera_id,
        "zone_id": row.zone_id,
        "zone_name": _ZONE_NAMES.get(row.zone_id, row.zone_id),
        "tank_id": row.zone_id,
        "visit_no": row.visit_no,
        "visit_number": row.visit_no,
        "event_type": row.event_type,
        "event_key": row.event_key,
        "captured_at": format_datetime(row.captured_at) if row.captured_at else None,
        "captured_at_iso": row.captured_at.isoformat() if row.captured_at else None,
        "capture_status": row.capture_status,
        "width": row.width,
        "height": row.height,
        "original_width": row.width,
        "original_height": row.height,
        "file_name": Path(row.file_path).name if row.file_path else None,
        "file_size_bytes": inspect["file_size_bytes"],
        "mime_type": inspect["mime_type"],
        "image_format": inspect["image_format"] or ("JPEG" if row.file_path else None),
        "file_exists": inspect["file_exists"],
        "image_readable": inspect["image_readable"],
        "verification_status": inspect["verification_status"],
        "sha256": inspect["sha256"],
        "verification_error": inspect["error_detail"],
        "image_quality": (quality_info or {}).get("quality_status", "UNAVAILABLE"),
        "sharpness_score": (quality_info or {}).get("sharpness_score"),
        "visibility_status": (quality_info or {}).get("quality_status", row.capture_status),
        "image_url": f"/api/global-live/evidence/image/{row.id}" if has_image else None,
    }


def _query_filtered_evidence(
    q: str | None = None,
    zone: str | None = None,
    event_type: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    capture_status: str | None = None,
    verification_status: str | None = None,
    basket_id: str | None = None,
    sort_dir: str = "desc",
):
    if date_from and date_to and date_from > date_to:
        raise HTTPException(status_code=422, detail="date_from must be on or before date_to")

    with session_scope() as db:
        total_images = db.scalar(select(func.count()).select_from(BasketImageEvidence)) or 0
        missing_failed = db.scalar(
            select(func.count()).select_from(BasketImageEvidence).where(
                BasketImageEvidence.capture_status != "SAVED"
            )
        ) or 0
        baskets_with_evidence = db.scalar(
            select(func.count(func.distinct(BasketImageEvidence.basket_id))).where(
                BasketImageEvidence.basket_id.is_not(None)
            )
        ) or 0

        stmt = select(BasketImageEvidence)
        if basket_id and basket_id.strip():
            stmt = stmt.where(BasketImageEvidence.basket_id == basket_id.strip())
        if zone and zone.strip() and zone.strip().upper() != "ALL":
            stmt = stmt.where(BasketImageEvidence.zone_id == zone.strip().upper())
        if event_type and event_type.strip() and event_type.strip().upper() != "ALL":
            stmt = stmt.where(BasketImageEvidence.event_type == event_type.strip().upper())
        if capture_status and capture_status.strip() and capture_status.strip().upper() != "ALL":
            stmt = stmt.where(BasketImageEvidence.capture_status == capture_status.strip().upper())
        if date_from:
            stmt = stmt.where(BasketImageEvidence.captured_at >= datetime.combine(date_from, datetime.min.time()))
        if date_to:
            stmt = stmt.where(BasketImageEvidence.captured_at < datetime.combine(date_to + timedelta(days=1), datetime.min.time()))
        if q and q.strip():
            term = f"%{q.strip()}%"
            cond = (
                (BasketImageEvidence.basket_id.ilike(term))
                | (BasketImageEvidence.batch_id.ilike(term))
                | (BasketImageEvidence.camera_id.ilike(term))
            )
            if q.strip().isdigit():
                cond = cond | (BasketImageEvidence.id == int(q.strip()))
            stmt = stmt.where(cond)

        if sort_dir.lower() == "asc":
            stmt = stmt.order_by(BasketImageEvidence.captured_at.asc(), BasketImageEvidence.id.asc())
        else:
            stmt = stmt.order_by(BasketImageEvidence.captured_at.desc(), BasketImageEvidence.id.desc())

        rows = db.execute(stmt).scalars().all()
        serialized = [_serialize_evidence(r) for r in rows]

        if verification_status and verification_status.strip() and verification_status.strip().upper() != "ALL":
            target_vs = verification_status.strip().upper()
            serialized = [item for item in serialized if str(item["verification_status"]).upper() == target_vs]

        summary = {
            "total_images": int(total_images),
            "filtered_captures": len(serialized),
            "baskets_with_evidence": int(baskets_with_evidence),
            "missing_failed": int(missing_failed),
        }
        return summary, serialized


@router.get("/status")
def evidence_status():
    return evidence_capture_service.status()


@router.get("/list")
def list_evidence(
    q: str | None = None,
    zone: str | None = None,
    event_type: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    capture_status: str | None = None,
    verification_status: str | None = None,
    basket_id: str | None = None,
    sort_dir: str = "desc",
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
):
    summary, items = _query_filtered_evidence(
        q=q,
        zone=zone,
        event_type=event_type,
        date_from=date_from,
        date_to=date_to,
        capture_status=capture_status,
        verification_status=verification_status,
        basket_id=basket_id,
        sort_dir=sort_dir,
    )
    total = len(items)
    start = (page - 1) * page_size
    paged = items[start:start + page_size]
    return {
        "summary": summary,
        "items": paged,
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": max(1, (total + page_size - 1) // page_size),
    }


@router.get("/recent")
def recent_evidence(limit: int = Query(default=12, ge=1, le=100)):
    with session_scope() as db:
        rows = db.execute(
            select(BasketImageEvidence)
            .order_by(BasketImageEvidence.captured_at.desc(), BasketImageEvidence.id.desc())
            .limit(limit)
        ).scalars().all()
        failure_count = db.scalar(
            select(func.count()).select_from(BasketImageEvidence).where(
                BasketImageEvidence.capture_status.in_(("STORAGE_ERROR", "MISSING_FRAME"))
            )
        ) or 0
        return {
            "items": [_serialize_evidence(r) for r in rows],
            "failure_count": int(failure_count),
            "queue_status": evidence_capture_service.status(),
        }


@router.get("/baskets/{basket_id}")
def evidence_for_basket(basket_id: str):
    with session_scope() as db:
        rows = db.execute(
            select(BasketImageEvidence)
            .where(BasketImageEvidence.basket_id == basket_id)
            .order_by(BasketImageEvidence.captured_at.asc(), BasketImageEvidence.id.asc())
        ).scalars().all()
        return {"basket_id": basket_id, "items": [_serialize_evidence(r) for r in rows]}


@router.get("/baskets/{basket_id}/pairs")
def entry_exit_pairs_for_basket(basket_id: str):
    """Automatically pair ENTRY (ZONE_ENTER) and EXIT (ZONE_EXIT) evidence for the same Basket ID & Zone ID."""
    with session_scope() as db:
        rows = db.execute(
            select(BasketImageEvidence)
            .where(BasketImageEvidence.basket_id == basket_id)
            .order_by(BasketImageEvidence.captured_at.asc(), BasketImageEvidence.id.asc())
        ).scalars().all()
        serialized = [_serialize_evidence(r) for r in rows]

    pairs: list[dict] = []
    open_entries_by_zone: dict[str, list[dict]] = {}
    for item in serialized:
        zid = item["zone_id"]
        etype = str(item.get("event_type") or "").upper()
        if etype in {"ZONE_ENTER", "ENTRY"}:
            open_entries_by_zone.setdefault(zid, []).append(item)
        elif etype in {"ZONE_EXIT", "EXIT"}:
            queue = open_entries_by_zone.get(zid) or []
            entry_item = queue.pop(0) if queue else None
            pairs.append({
                "basket_id": basket_id,
                "zone_id": zid,
                "zone_name": item.get("zone_name") or _ZONE_NAMES.get(zid, zid),
                "entry": entry_item,
                "exit": item,
                "pair_status": "PAIRED EVIDENCE" if entry_item else "ENTRY EVIDENCE NOT AVAILABLE",
            })

    for zid, leftover in open_entries_by_zone.items():
        for entry_item in leftover:
            pairs.append({
                "basket_id": basket_id,
                "zone_id": zid,
                "zone_name": entry_item.get("zone_name") or _ZONE_NAMES.get(zid, zid),
                "entry": entry_item,
                "exit": None,
                "pair_status": "EXIT EVIDENCE NOT AVAILABLE",
            })

    pairs.sort(key=lambda p: (
        (p["entry"] or p["exit"] or {}).get("captured_at_iso") or "",
        (p["entry"] or p["exit"] or {}).get("id") or 0,
    ))
    return {"basket_id": basket_id, "pairs": pairs, "total": len(pairs)}


@router.get("/baskets/{basket_id}/timeline")
def evidence_timeline_for_basket(
    basket_id: str,
    zone: str | None = None,
    event_type: str | None = None,
):
    """Chronological evidence timeline for a single Basket ID."""
    _, items = _query_filtered_evidence(
        basket_id=basket_id,
        zone=zone,
        event_type=event_type,
        sort_dir="asc",
    )
    timeline = [
        {
            "seq": idx,
            "evidence_id": item["id"],
            "event_label": "EXIT" if str(item.get("event_type") or "").upper() in {"ZONE_EXIT", "EXIT"} else "ENTRY",
            "event_type": item["event_type"],
            "zone_id": item["zone_id"],
            "zone_name": item["zone_name"],
            "camera_id": item["camera_id"],
            "captured_at": item["captured_at"],
            "capture_status": item["capture_status"],
            "verification_status": item["verification_status"],
            "image_url": item["image_url"],
            "item": item,
        }
        for idx, item in enumerate(items, start=1)
    ]
    return {"basket_id": basket_id, "items": timeline, "total": len(timeline)}


@router.get("/batches/{batch_id}")
def evidence_for_batch(batch_id: str):
    with session_scope() as db:
        rows = db.execute(
            select(BasketImageEvidence)
            .where(BasketImageEvidence.batch_id == batch_id)
            .order_by(BasketImageEvidence.captured_at.asc(), BasketImageEvidence.id.asc())
        ).scalars().all()
        return {"batch_id": batch_id, "items": [_serialize_evidence(r) for r in rows]}


@router.get("/zones/{zone_id}")
def evidence_for_zone(zone_id: str, limit: int = Query(default=100, ge=1, le=500)):
    with session_scope() as db:
        rows = db.execute(
            select(BasketImageEvidence)
            .where(BasketImageEvidence.zone_id == zone_id)
            .order_by(BasketImageEvidence.captured_at.desc(), BasketImageEvidence.id.desc())
            .limit(limit)
        ).scalars().all()
        return {"zone_id": zone_id, "items": [_serialize_evidence(r) for r in rows]}


@router.get("/{evidence_id}/verify")
def verify_evidence(evidence_id: int):
    """Read-only verification of stored evidence file, dimensions, MIME type, and SHA-256 checksum."""
    with session_scope() as db:
        row = db.get(BasketImageEvidence, evidence_id)
        if not row:
            raise HTTPException(status_code=404, detail="Evidence record not found")
        serialized = _serialize_evidence(row, include_sha256=True)
        return {
            "evidence_id": serialized["id"],
            "verification_status": serialized["verification_status"],
            "file_exists": serialized["file_exists"],
            "image_readable": serialized["image_readable"],
            "file_size_bytes": serialized["file_size_bytes"],
            "mime_type": serialized["mime_type"],
            "sha256": serialized["sha256"],
            "verified_at": format_datetime(utc_now().replace(tzinfo=None)),
            "error_detail": serialized["verification_error"],
        }


def _export_rows_for_metadata(items: list[dict]) -> list[list]:
    rows = []
    for item in items:
        ts = item.get("captured_at") or ""
        parts = ts.split()
        c_date = parts[0] if parts else "Not Available"
        c_time = " ".join(parts[1:]) if len(parts) > 1 else "Not Available"
        res = f"{item['width']} × {item['height']}" if item.get("width") and item.get("height") else "Not Available"
        size_kb = f"{round(item['file_size_bytes'] / 1024, 1)} KB" if item.get("file_size_bytes") is not None else "Not Available"
        rows.append([
            item["id"],
            item.get("basket_id") or "Not Available",
            item.get("batch_id") or "Not Available",
            item.get("event_type") or "Not Available",
            item.get("zone_id") or "Not Available",
            item.get("camera_id") or "Not Available",
            c_date,
            c_time,
            res,
            item.get("image_format") or "Not Available",
            size_kb,
            f"v{item.get('visit_no', 1)}",
            item.get("capture_status") or "Not Available",
            item.get("verification_status") or "Not Available",
        ])
    return rows


_EXPORT_HEADERS = [
    "Evidence ID",
    "Basket ID",
    "Batch ID",
    "Event Type",
    "Zone ID",
    "Camera ID",
    "Capture Date",
    "Capture Time",
    "Image Resolution",
    "Image Format",
    "File Size",
    "Image Version",
    "Capture Status",
    "Verification Status",
]


@router.get("/export.csv")
def export_evidence_csv(
    q: str | None = None,
    zone: str | None = None,
    event_type: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    capture_status: str | None = None,
    verification_status: str | None = None,
    basket_id: str | None = None,
    sort_dir: str = "desc",
):
    _, items = _query_filtered_evidence(
        q=q, zone=zone, event_type=event_type, date_from=date_from, date_to=date_to,
        capture_status=capture_status, verification_status=verification_status,
        basket_id=basket_id, sort_dir=sort_dir,
    )
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(_EXPORT_HEADERS)
    for r in _export_rows_for_metadata(items):
        writer.writerow(r)
    filename = f"RCPL_Evidence_Metadata_{utc_now():%Y%m%d_%H%M%S}.csv"
    return Response(
        buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/export.xlsx")
def export_evidence_xlsx(
    q: str | None = None,
    zone: str | None = None,
    event_type: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    capture_status: str | None = None,
    verification_status: str | None = None,
    basket_id: str | None = None,
    sort_dir: str = "desc",
):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    _, items = _query_filtered_evidence(
        q=q, zone=zone, event_type=event_type, date_from=date_from, date_to=date_to,
        capture_status=capture_status, verification_status=verification_status,
        basket_id=basket_id, sort_dir=sort_dir,
    )
    wb = Workbook()
    ws = wb.active
    ws.title = "Evidence Metadata"
    ws.append(_EXPORT_HEADERS)
    fill = PatternFill(start_color="171717", end_color="171717", fill_type="solid")
    font = Font(color="FFFFFF", bold=True)
    for idx in range(1, len(_EXPORT_HEADERS) + 1):
        cell = ws.cell(row=1, column=idx)
        cell.fill = fill
        cell.font = font
        cell.alignment = Alignment(horizontal="left", vertical="center")
    for r in _export_rows_for_metadata(items):
        ws.append(r)
    for idx in range(1, len(_EXPORT_HEADERS) + 1):
        ws.column_dimensions[get_column_letter(idx)].width = 18

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    filename = f"RCPL_Evidence_Metadata_{utc_now():%Y%m%d_%H%M%S}.xlsx"
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/export.zip")
def export_selected_evidence_zip(payload: dict = Body(...)):
    evidence_ids = payload.get("evidence_ids") or []
    if not isinstance(evidence_ids, list) or not evidence_ids:
        raise HTTPException(status_code=422, detail="evidence_ids must be a non-empty list")

    clean_ids = [int(eid) for eid in evidence_ids if str(eid).isdigit()]
    if not clean_ids:
        raise HTTPException(status_code=422, detail="No valid evidence IDs provided")

    buf = io.BytesIO()
    added = 0
    with session_scope() as db:
        rows = db.execute(
            select(BasketImageEvidence).where(BasketImageEvidence.id.in_(clean_ids))
        ).scalars().all()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for row in rows:
                if row.capture_status != "SAVED":
                    continue
                candidate, err = _resolve_evidence_file(row)
                if err or candidate is None or not candidate.is_file():
                    continue
                ext = candidate.suffix or ".jpg"
                arc_name = f"{row.basket_id or 'UNRESOLVED'}_{row.zone_id}_{row.event_type}_{row.id}{ext}"
                zf.writestr(arc_name, candidate.read_bytes())
                added += 1

    if added == 0:
        raise HTTPException(status_code=404, detail="No readable evidence files found for selected IDs")

    buf.seek(0)
    filename = f"RCPL_Evidence_Images_{utc_now():%Y%m%d_%H%M%S}.zip"
    return StreamingResponse(
        buf,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/image/{evidence_id}")
def get_evidence_image(evidence_id: int, download: bool = False):
    with session_scope() as db:
        row = db.get(BasketImageEvidence, evidence_id)
        if not row:
            raise HTTPException(status_code=404, detail="Evidence record not found")
        if row.capture_status != "SAVED" or not row.file_path:
            raise HTTPException(status_code=404, detail="Evidence image unavailable")
        candidate, err = _resolve_evidence_file(row)
        if err:
            raise HTTPException(status_code=403, detail=err)
        if candidate is None or not candidate.is_file():
            raise HTTPException(status_code=404, detail="Evidence image file missing")
        raw = candidate.read_bytes()
        mime_type, _ = _detect_mime_and_format(raw)
        headers = {"Cache-Control": "no-store"}
        if download:
            ext = candidate.suffix or ".jpg"
            dl_name = f"{row.basket_id or 'evidence'}_{row.zone_id}_{row.event_type}_{row.id}{ext}"
            headers["Content-Disposition"] = f'attachment; filename="{dl_name}"'
        return Response(
            content=raw,
            media_type=mime_type or "image/jpeg",
            headers=headers,
        )
