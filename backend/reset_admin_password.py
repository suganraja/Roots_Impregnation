from getpass import getpass

from pwdlib import PasswordHash
from pwdlib.hashers.argon2 import Argon2Hasher

from app.database.session import session_scope
from app.database.models import User, AuditLog
from app.core.time_utils import utc_now

password_hasher = PasswordHash((Argon2Hasher(),))

print("\nRCPL - LOCAL ADMIN PASSWORD RECOVERY")
username = input("Admin username: ").strip()

new_password = getpass("Enter new password (minimum 8 characters): ")
confirm_password = getpass("Confirm new password: ")

if len(new_password) < 8 or len(new_password) > 256:
    raise SystemExit("STOP: Password must contain 8 to 256 characters.")

if new_password != confirm_password:
    raise SystemExit("STOP: Password confirmation does not match.")

with session_scope() as db:
    user = db.query(User).filter(User.username == username).first()

    if user is None:
        raise SystemExit("STOP: Account not found.")

    if user.role != "ADMIN" or not user.is_active:
        raise SystemExit("STOP: Active ADMIN account required.")

    user.password_hash = password_hasher.hash(new_password)
    user.updated_at = utc_now()

    db.add(AuditLog(
        actor_user_id=None,
        actor_username="LOCAL_RECOVERY_CONSOLE",
        action="ADMIN_PASSWORD_RESET",
        resource_type="AUTH",
        resource_id=str(user.id),
        details={"method": "local_admin_recovery"}
    ))

print("\nSUCCESS: Admin password updated.")
print("You can now sign in with the new password.")
