"""Test bootstrap: temp DB + temp data dir + strong test secret, and helpers to create users and logged-in clients."""
import os, sys, tempfile
BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND_DIR)
_tmp = tempfile.mkdtemp(prefix="rcpl_test_")
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/test.db"
os.environ["DATA_DIR"] = _tmp
os.environ["BACKUP_DIR"] = os.path.join(_tmp, "backups")
os.environ["ALLOW_CREATE_DB"] = "true"      # test temp DB fresh-a create aaganum
os.environ["CAMERA_ENCRYPTION_KEY"] = __import__("base64").urlsafe_b64encode(b"t" * 32).decode()   # test-only key; real backend/.env thevai illa
os.environ["MAX_UPLOAD_BYTES"] = str(2 * 1024 ** 3)
os.environ["AUTH_SECRET_KEY"] = "test-secret-key-for-pytest-only-0123456789abcdef"


def make_user(username, role, password="Passw0rd!x", created_by=None, full_name=None):
    """Insert a user directly (tests need SUPER_ADMIN which the API can't create)."""
    from app.api.auth import password_hasher
    from app.database.models import User
    from app.database.session import session_scope
    with session_scope() as db:
        u = db.query(User).filter(User.username == username).first()
        if u is None:
            u = User(username=username, full_name=full_name or username, role=role,
                     password_hash=password_hasher.hash(password), created_by_user_id=created_by)
            db.add(u)
            db.flush()
        return u.id


def login_client(app, username, password="Passw0rd!x"):
    from fastapi.testclient import TestClient
    c = TestClient(app)
    r = c.post("/api/auth/login", json=dict(username=username, password=password))
    assert r.status_code == 200, r.text
    return c
