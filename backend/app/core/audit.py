"""Small shared helper so every new module writes audit events the same way."""
from ..database.models import AuditLog, User


def write_audit(db, actor: User | None, action: str, resource_type: str = "", resource_id: str = "", details: dict | None = None):
    db.add(AuditLog(
        actor_user_id=actor.id if actor else None,
        actor_username=actor.username if actor else "SYSTEM",
        action=action, resource_type=resource_type, resource_id=str(resource_id),
        details=details or {},
    ))
