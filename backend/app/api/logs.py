from fastapi import APIRouter, Depends, Query

from .auth import require_roles
from ..database.models import AuditLog, User
from ..database.session import session_scope

router = APIRouter(prefix="/api/logs", tags=["activity-logs"])


def _log_data(item: AuditLog) -> dict:
    return {
        "id": item.id,
        "actor_user_id": item.actor_user_id,
        "actor_username": item.actor_username,
        "action": item.action,
        "resource_type": item.resource_type,
        "resource_id": item.resource_id,
        "details": item.details or {},
        "created_at": item.created_at.isoformat() if item.created_at else None,
    }


@router.get("/users")
def list_user_logs(
    limit: int = Query(default=100, ge=1, le=200),
    actor: User = Depends(require_roles("ADMIN", "SUPER_ADMIN")),
):
    with session_scope() as db:
        user_query = db.query(User.id).filter(User.role == "USER")
        if actor.role == "ADMIN":
            user_query = user_query.filter(User.created_by_user_id == actor.id)

        user_ids = user_query.subquery()

        logs = (
            db.query(AuditLog)
            .filter(AuditLog.actor_user_id.in_(user_ids))
            .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
            .limit(limit)
            .all()
        )

        return {
            "logs": [_log_data(item) for item in logs],
            "count": len(logs),
            "scope": "OWNED_USERS_ONLY" if actor.role == "ADMIN" else "ALL_USERS_ONLY",
        }


@router.get("/admins")
def list_admin_logs(
    limit: int = Query(default=100, ge=1, le=200),
    actor: User = Depends(require_roles("SUPER_ADMIN")),
):
    with session_scope() as db:
        admin_ids = (
            db.query(User.id)
            .filter(User.role == "ADMIN")
            .subquery()
        )

        logs = (
            db.query(AuditLog)
            .filter(AuditLog.actor_user_id.in_(admin_ids))
            .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
            .limit(limit)
            .all()
        )

        return {
            "logs": [_log_data(item) for item in logs],
            "count": len(logs),
            "scope": "ALL_ADMINS_ONLY",
        }
