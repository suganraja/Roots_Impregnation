from fastapi import APIRouter, Depends

from .auth import get_current_user
from ..core import runtime_settings as rs
from ..database.models import User

router = APIRouter(
    prefix="/api/ui",
    tags=["ui-preferences"],
)

@router.get("/sidebar-preferences")
def get_sidebar_preferences(user: User = Depends(get_current_user)):
    return {
        "sidebar_hover_enabled": bool(
            rs.get_setting("ui.sidebar_hover_enabled")
        )
    }
