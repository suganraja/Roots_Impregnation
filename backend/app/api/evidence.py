"""Authenticated Basket Entry/Exit Image Evidence APIs."""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import func, select

from .auth import get_current_user
from ..core.config import get_settings
from ..core.time_utils import format_datetime
from ..database.global_live_models import BasketImageEvidence
from ..database.session import session_scope
from ..services.evidence_capture_service import evaluate_image_quality, evidence_capture_service

router = APIRouter(
    prefix="/api/global-live/evidence",
    tags=["global-live-evidence"],
    dependencies=[Depends(get_current_user)],
)


def _serialize_evidence(row: BasketImageEvidence) -> dict:
    has_image = row.capture_status == "SAVED" and bool(row.file_path)
    quality_info = None
    if has_image:
        try:
            data_dir = Path(get_settings().data_dir)
            raw_path = Path(row.file_path)
            candidate = (raw_path if raw_path.is_absolute() else data_dir / raw_path).resolve()
            if candidate.is_file():
                quality_info = evaluate_image_quality(candidate.read_bytes())
        except Exception:
            quality_info = None
    return {
        "id": row.id,
        "evidence_id": row.id,
        "global_basket_id": row.global_basket_id,
        "batch_id": row.batch_id,
        "basket_id": row.basket_id,
        "camera_id": row.camera_id,
        "zone_id": row.zone_id,
        "tank_id": row.zone_id,
        "visit_no": row.visit_no,
        "visit_number": row.visit_no,
        "event_type": row.event_type,
        "event_key": row.event_key,
        "captured_at": format_datetime(row.captured_at) if row.captured_at else None,
        "capture_status": row.capture_status,
        "width": row.width,
        "height": row.height,
        "original_width": row.width,
        "original_height": row.height,
        "image_format": "JPEG",
        "image_quality": (quality_info or {}).get("quality_status", "UNAVAILABLE"),
        "sharpness_score": (quality_info or {}).get("sharpness_score"),
        "visibility_status": (quality_info or {}).get("quality_status", row.capture_status),
        "storage_reference": row.file_path,
        "image_url": f"/api/global-live/evidence/image/{row.id}" if has_image else None,
    }


@router.get("/status")
def evidence_status():
    return evidence_capture_service.status()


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


@router.get("/image/{evidence_id}")
def get_evidence_image(evidence_id: int):
    with session_scope() as db:
        row = db.get(BasketImageEvidence, evidence_id)
        if not row:
            raise HTTPException(status_code=404, detail="Evidence record not found")
        if row.capture_status != "SAVED" or not row.file_path:
            raise HTTPException(status_code=404, detail="Evidence image unavailable")
        data_dir = Path(get_settings().data_dir)
        evidence_root = (data_dir / "evidence").resolve()
        raw_path = Path(row.file_path)
        candidate = (raw_path if raw_path.is_absolute() else data_dir / raw_path).resolve()
        if not candidate.is_relative_to(evidence_root):
            raise HTTPException(status_code=403, detail="Invalid evidence path")
        if not candidate.is_file():
            raise HTTPException(status_code=404, detail="Evidence image file missing")
        return Response(
            content=candidate.read_bytes(),
            media_type="image/jpeg",
            headers={"Cache-Control": "no-store"},
        )
