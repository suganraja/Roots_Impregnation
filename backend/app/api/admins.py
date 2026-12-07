from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .auth import password_hasher, require_roles
from ..database.models import AuditLog, User
from ..database.session import session_scope

router = APIRouter(prefix="/api/admins", tags=["admin-management"])


class AdminCreateBody(BaseModel):
    username: str = Field(min_length=1, max_length=80)
    full_name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=8, max_length=256)


class AdminUpdateBody(BaseModel):
    full_name: str | None = Field(default=None, max_length=120)
    is_active: bool | None = None


class AdminPasswordResetBody(BaseModel):
    password: str = Field(min_length=8, max_length=256)


def _admin_data(admin: User) -> dict:
    return {
        "id": admin.id,
        "username": admin.username,
        "full_name": admin.full_name,
        "role": admin.role,
        "is_active": admin.is_active,
        "created_by_user_id": admin.created_by_user_id,
        "created_at": admin.created_at.isoformat() if admin.created_at else None,
        "updated_at": admin.updated_at.isoformat() if admin.updated_at else None,
        "last_login_at": admin.last_login_at.isoformat() if admin.last_login_at else None,
    }


def _audit(db, actor: User, action: str, target: User, details: dict):
    db.add(AuditLog(
        actor_user_id=actor.id,
        actor_username=actor.username,
        action=action,
        resource_type="ADMIN",
        resource_id=str(target.id),
        details=details,
    ))


def _get_admin(db, admin_id: int) -> User:
    admin = (
        db.query(User)
        .filter(
            User.id == admin_id,
            User.role == "ADMIN",
        )
        .first()
    )
    if admin is None:
        raise HTTPException(status_code=404, detail="Admin not found")
    return admin


@router.get("/")
def list_admins(actor: User = Depends(require_roles("SUPER_ADMIN"))):
    with session_scope() as db:
        admins = (
            db.query(User)
            .filter(User.role == "ADMIN")
            .order_by(User.created_at.desc(), User.id.desc())
            .all()
        )
        return {"admins": [_admin_data(admin) for admin in admins]}


@router.post("/", status_code=201)
def create_admin(
    body: AdminCreateBody,
    actor: User = Depends(require_roles("SUPER_ADMIN")),
):
    username = body.username.strip()
    full_name = body.full_name.strip()

    if not username or not full_name:
        raise HTTPException(status_code=400, detail="Username and full name are required")

    with session_scope() as db:
        existing = db.query(User).filter(User.username == username).first()
        if existing:
            raise HTTPException(status_code=409, detail="Username already exists")

        admin = User(
            username=username,
            full_name=full_name,
            password_hash=password_hasher.hash(body.password),
            role="ADMIN",
            is_active=True,
            created_by_user_id=actor.id,
        )
        db.add(admin)
        db.flush()

        _audit(db, actor, "ADMIN_CREATED", admin, {
            "username": username,
            "role": "ADMIN",
        })

        db.refresh(admin)
        return {"admin": _admin_data(admin), "message": "Admin account created"}


@router.patch("/{admin_id}")
def update_admin(
    admin_id: int,
    body: AdminUpdateBody,
    actor: User = Depends(require_roles("SUPER_ADMIN")),
):
    changes = body.model_dump(exclude_unset=True)

    if not changes:
        raise HTTPException(status_code=400, detail="No changes supplied")

    with session_scope() as db:
        admin = _get_admin(db, admin_id)
        audit_changes = {}

        if "full_name" in changes:
            full_name = (changes["full_name"] or "").strip()
            if not full_name:
                raise HTTPException(status_code=400, detail="Full name cannot be empty")
            admin.full_name = full_name
            audit_changes["full_name"] = full_name

        if "is_active" in changes:
            if changes["is_active"] is None:
                raise HTTPException(status_code=400, detail="Account status is required")
            admin.is_active = changes["is_active"]
            audit_changes["is_active"] = changes["is_active"]

        if not audit_changes:
            raise HTTPException(status_code=400, detail="No valid changes supplied")

        _audit(db, actor, "ADMIN_UPDATED", admin, audit_changes)
        db.flush()
        db.refresh(admin)

        return {"admin": _admin_data(admin), "message": "Admin account updated"}


@router.post("/{admin_id}/reset-password")
def reset_admin_password(
    admin_id: int,
    body: AdminPasswordResetBody,
    actor: User = Depends(require_roles("SUPER_ADMIN")),
):
    with session_scope() as db:
        admin = _get_admin(db, admin_id)
        admin.password_hash = password_hasher.hash(body.password)

        _audit(db, actor, "ADMIN_PASSWORD_RESET", admin, {
            "username": admin.username,
        })

        db.flush()
        return {"message": "Admin password reset successfully"}
