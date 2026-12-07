from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .auth import password_hasher, require_roles
from ..database.models import AuditLog, User
from ..database.session import session_scope

router = APIRouter(prefix="/api/users", tags=["user-management"])


class UserCreateBody(BaseModel):
    username: str = Field(min_length=1, max_length=80)
    full_name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=8, max_length=256)


class UserUpdateBody(BaseModel):
    full_name: str | None = Field(default=None, max_length=120)
    is_active: bool | None = None


class PasswordResetBody(BaseModel):
    password: str = Field(min_length=8, max_length=256)


def _user_data(user: User) -> dict:
    return {
        "id": user.id,
        "username": user.username,
        "full_name": user.full_name,
        "role": user.role,
        "is_active": user.is_active,
        "created_at": user.created_at.isoformat() if user.created_at else None,
        "updated_at": user.updated_at.isoformat() if user.updated_at else None,
        "last_login_at": user.last_login_at.isoformat() if user.last_login_at else None,
    }


def _audit(db, actor: User, action: str, target: User, details: dict):
    db.add(AuditLog(
        actor_user_id=actor.id,
        actor_username=actor.username,
        action=action,
        resource_type="USER",
        resource_id=str(target.id),
        details=details,
    ))


def _get_owned_user(db, user_id: int, actor: User) -> User:
    query = db.query(User).filter(
        User.id == user_id,
        User.role == "USER",
    )
    if actor.role == "ADMIN":
        query = query.filter(User.created_by_user_id == actor.id)

    user = query.first()
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    return user


@router.get("/")
def list_users(actor: User = Depends(require_roles("ADMIN", "SUPER_ADMIN"))):
    with session_scope() as db:
        query = db.query(User).filter(User.role == "USER")
        if actor.role == "ADMIN":
            query = query.filter(User.created_by_user_id == actor.id)

        users = query.order_by(User.created_at.desc(), User.id.desc()).all()
        return {"users": [_user_data(user) for user in users]}


@router.post("/", status_code=201)
def create_user(
    body: UserCreateBody,
    actor: User = Depends(require_roles("ADMIN", "SUPER_ADMIN")),
):
    username = body.username.strip()
    full_name = body.full_name.strip()

    if not username or not full_name:
        raise HTTPException(status_code=400, detail="Username and full name are required")

    with session_scope() as db:
        existing = db.query(User).filter(User.username == username).first()
        if existing:
            raise HTTPException(status_code=409, detail="Username already exists")

        user = User(
            username=username,
            full_name=full_name,
            password_hash=password_hasher.hash(body.password),
            role="USER",
            is_active=True,
            created_by_user_id=actor.id,
        )
        db.add(user)
        db.flush()

        _audit(db, actor, "USER_CREATED", user, {
            "username": username,
            "role": "USER",
        })

        db.refresh(user)
        return {"user": _user_data(user), "message": "User account created"}


@router.patch("/{user_id}")
def update_user(
    user_id: int,
    body: UserUpdateBody,
    actor: User = Depends(require_roles("ADMIN", "SUPER_ADMIN")),
):
    changes = body.model_dump(exclude_unset=True)

    if not changes:
        raise HTTPException(status_code=400, detail="No changes supplied")

    with session_scope() as db:
        user = _get_owned_user(db, user_id, actor)
        audit_changes = {}

        if "full_name" in changes:
            full_name = (changes["full_name"] or "").strip()
            if not full_name:
                raise HTTPException(status_code=400, detail="Full name cannot be empty")
            user.full_name = full_name
            audit_changes["full_name"] = full_name

        if "is_active" in changes:
            if changes["is_active"] is None:
                raise HTTPException(status_code=400, detail="Account status is required")
            user.is_active = changes["is_active"]
            audit_changes["is_active"] = changes["is_active"]

        if not audit_changes:
            raise HTTPException(status_code=400, detail="No valid changes supplied")

        _audit(db, actor, "USER_UPDATED", user, audit_changes)
        db.flush()
        db.refresh(user)

        return {"user": _user_data(user), "message": "User account updated"}


@router.post("/{user_id}/reset-password")
def reset_user_password(
    user_id: int,
    body: PasswordResetBody,
    actor: User = Depends(require_roles("ADMIN", "SUPER_ADMIN")),
):
    with session_scope() as db:
        user = _get_owned_user(db, user_id, actor)
        user.password_hash = password_hasher.hash(body.password)

        _audit(db, actor, "USER_PASSWORD_RESET", user, {
            "username": user.username,
        })

        db.flush()
        return {"message": "Password reset successfully"}
