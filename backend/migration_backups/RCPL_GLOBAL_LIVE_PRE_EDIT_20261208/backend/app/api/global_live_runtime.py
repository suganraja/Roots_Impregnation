"""Authenticated read APIs for Global LIVE camera processing."""
from fastapi import APIRouter, Depends, HTTPException

from .auth import get_current_user
from ..services.global_live_runtime import CAMERA_IDS, global_live_runtime

router = APIRouter(
    prefix="/api/global-live/runtime",
    tags=["global-live-runtime"],
    dependencies=[Depends(get_current_user)],
)


@router.get("/cameras")
def runtime_cameras(user=Depends(get_current_user)):
    return global_live_runtime.snapshot()


@router.get("/cameras/{camera_id}")
def runtime_camera(camera_id: str, user=Depends(get_current_user)):
    if camera_id not in CAMERA_IDS:
        raise HTTPException(status_code=404, detail="Global LIVE camera not found")
    return global_live_runtime.snapshot(camera_id)[0]
