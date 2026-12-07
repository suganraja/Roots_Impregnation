"""One-time bootstrap: create the FIRST SUPER_ADMIN (the API can never create a SUPER_ADMIN).
Refuses to run if a SUPER_ADMIN already exists. Run from the backend folder:
    cd backend && uv run scripts/create_super_admin.py
Non-interactive (automation): set RCPL_SA_USERNAME, RCPL_SA_FULLNAME, RCPL_SA_PASSWORD."""
import os
import sys
from getpass import getpass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.api.auth import password_hasher            # noqa: E402
from app.database.models import AuditLog, User       # noqa: E402
from app.database.session import init_db, session_scope   # noqa: E402

init_db()
with session_scope() as db:
    if db.query(User).filter(User.role == "SUPER_ADMIN").first():
        raise SystemExit("STOP: a SUPER_ADMIN already exists. Use reset_admin_password.py or the Admin Management page.")

username = (os.getenv("RCPL_SA_USERNAME") or input("Super admin username: ")).strip()
full_name = (os.getenv("RCPL_SA_FULLNAME") or input("Full name: ")).strip()
password = os.getenv("RCPL_SA_PASSWORD") or getpass("Password (min 12 characters): ")
if os.getenv("RCPL_SA_PASSWORD") is None and password != getpass("Confirm password: "):
    raise SystemExit("STOP: passwords do not match.")
if not username or not full_name or len(password) < 12:
    raise SystemExit("STOP: username/full name required and password must be at least 12 characters.")

with session_scope() as db:
    if db.query(User).filter(User.username == username).first():
        raise SystemExit("STOP: that username already exists.")
    u = User(username=username, full_name=full_name, role="SUPER_ADMIN", password_hash=password_hasher.hash(password))
    db.add(u)
    db.flush()
    db.add(AuditLog(actor_user_id=None, actor_username="LOCAL_BOOTSTRAP", action="SUPER_ADMIN_CREATED",
                    resource_type="USER", resource_id=str(u.id), details={"username": username}))
print("SUCCESS: SUPER_ADMIN created. Sign in, then create Admin accounts from Admin Management.")
