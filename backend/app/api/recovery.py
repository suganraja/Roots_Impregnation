from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .auth import require_roles
from ..core.time_utils import utc_now
from ..database.models import AuditLog, PasswordRecoveryRequest, User
from ..database.session import session_scope

router = APIRouter(prefix="/api/auth/recovery", tags=["password-recovery"])


class RecoveryRequestBody(BaseModel):
    username: str = Field(min_length=1, max_length=80)


class RecoveryReviewBody(BaseModel):
    status: Literal["RESOLVED", "REJECTED"]
    resolution_note: str = Field(default="", max_length=500)


def _visible_request_query(db, actor: User):
    query = db.query(PasswordRecoveryRequest).join(
        User, PasswordRecoveryRequest.user_id == User.id
    )

    if actor.role == "ADMIN":
        return query.filter(
            User.role == "USER",
            User.created_by_user_id == actor.id,
        )

    return query.filter(User.role.in_(["ADMIN", "USER"]))


def _request_is_visible(db, item: PasswordRecoveryRequest, actor: User) -> bool:
    target = db.get(User, item.user_id)

    if target is None:
        return False

    if actor.role == "ADMIN":
        return (
            target.role == "USER"
            and target.created_by_user_id == actor.id
        )

    if actor.role == "SUPER_ADMIN":
        return target.role in {"ADMIN", "USER"}

    return False


@router.post("/requests")
def submit_recovery_request(body: RecoveryRequestBody):
    username = body.username.strip()

    if username:
        with session_scope() as db:
            user = db.query(User).filter(
                User.username == username,
                User.is_active.is_(True),
                User.role.in_(["USER", "ADMIN"]),
            ).first()

            if user is not None:
                pending = db.query(PasswordRecoveryRequest).filter(
                    PasswordRecoveryRequest.user_id == user.id,
                    PasswordRecoveryRequest.status == "PENDING",
                ).first()

                if pending is None:
                    recovery_request = PasswordRecoveryRequest(
                        user_id=user.id,
                        username=user.username,
                        status="PENDING",
                    )
                    db.add(recovery_request)
                    db.flush()

                    db.add(AuditLog(
                        actor_user_id=None,
                        actor_username="ANONYMOUS",
                        action="PASSWORD_RECOVERY_REQUESTED",
                        resource_type="PASSWORD_RECOVERY",
                        resource_id=str(recovery_request.id),
                        details={"user_id": user.id},
                    ))

    return {
        "accepted": True,
        "message": "If the account is eligible, the recovery request has been recorded. Please contact your system administrator through the company's approved channel.",
    }


@router.get("/requests")
def list_recovery_requests(
    actor: User = Depends(require_roles("ADMIN", "SUPER_ADMIN")),
):
    with session_scope() as db:
        requests = (
            _visible_request_query(db, actor)
            .order_by(PasswordRecoveryRequest.created_at.desc())
            .limit(200)
            .all()
        )

        return {
            "requests": [
                {
                    "id": item.id,
                    "user_id": item.user_id,
                    "username": item.username,
                    "status": item.status,
                    "created_at": item.created_at.isoformat() if item.created_at else None,
                    "reviewed_at": item.reviewed_at.isoformat() if item.reviewed_at else None,
                    "reviewer_username": item.reviewer_username,
                    "resolution_note": item.resolution_note,
                }
                for item in requests
            ]
        }


@router.patch("/requests/{request_id}")
def review_recovery_request(
    request_id: int,
    body: RecoveryReviewBody,
    actor: User = Depends(require_roles("ADMIN", "SUPER_ADMIN")),
):
    with session_scope() as db:
        item = db.get(PasswordRecoveryRequest, request_id)

        if item is None or not _request_is_visible(db, item, actor):
            raise HTTPException(status_code=404, detail="Recovery request not found")

        if item.status != "PENDING":
            raise HTTPException(status_code=409, detail="Recovery request has already been reviewed")

        item.status = body.status
        item.reviewed_at = utc_now()
        item.reviewer_user_id = actor.id
        item.reviewer_username = actor.username
        item.resolution_note = body.resolution_note.strip()

        db.add(AuditLog(
            actor_user_id=actor.id,
            actor_username=actor.username,
            action=f"PASSWORD_RECOVERY_{body.status}",
            resource_type="PASSWORD_RECOVERY",
            resource_id=str(item.id),
            details={"user_id": item.user_id},
        ))

        if actor.role == "ADMIN":
            message = "Recovery request reviewed. Use your User Management page to reset the password after verifying the user's identity."
        else:
            message = "Recovery request reviewed. Use Admin Management to reset the password after verifying the admin's identity."

        return {
            "success": True,
            "request_id": item.id,
            "status": item.status,
            "message": message,
        }
