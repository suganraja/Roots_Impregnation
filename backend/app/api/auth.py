"""Authentication: Argon2 password check, signed cookie session (JWT), server-side logout revocation,
login rate limiting / lockout and audit of login / failed login / logout.
RBAC helper `require_roles` is UNCHANGED (roles: USER, ADMIN, SUPER_ADMIN)."""
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from pwdlib import PasswordHash
from pwdlib.hashers.argon2 import Argon2Hasher

from ..core.config import get_settings
from ..core.runtime_settings import get_setting
from ..core.time_utils import utc_now
from ..database.models import AuditLog, User
from ..database.models_ext import RevokedToken
from ..database.session import session_scope

router = APIRouter(prefix="/api/auth", tags=["authentication"])

COOKIE_NAME = "rcpl_session"
SESSION_HOURS = 8                      # fallback; the live value comes from System Settings (security.session_hours)
VALID_ROLES = frozenset({"USER", "ADMIN", "SUPER_ADMIN"})
password_hasher = PasswordHash((Argon2Hasher(),))
_DUMMY_HASH = password_hasher.hash("rcpl-timing-equalizer")   # unknown username-ku kooda same time edukka (user enumeration avoid)


# =====================  LOGIN RATE LIMIT / LOCKOUT  =====================
_fail_lock = threading.Lock()
_failures: dict[str, list[float]] = {}          # key "username|ip" -> failure timestamps
SHORT_LOCKOUT_SECONDS = 60
MINIMUM_RATE_LIMIT_ATTEMPTS = 10


def _fail_key(username: str, request: Request) -> str:
    ip = request.client.host if request.client else "?"
    return f"{username.lower()}|{ip}"


def _locked_for(key: str) -> int:
    """Seconds still locked (0 = allowed)."""
    window = SHORT_LOCKOUT_SECONDS
    configured_limit = int(get_setting("security.max_login_attempts"))
    limit = max(configured_limit, MINIMUM_RATE_LIMIT_ATTEMPTS)
    now = time.time()
    with _fail_lock:
        recent = [t for t in _failures.get(key, []) if now - t < window]
        _failures[key] = recent
        if len(recent) >= limit:
            return int(window - (now - recent[0])) + 1
    return 0


def _record_failure(key: str):
    with _fail_lock:
        _failures.setdefault(key, []).append(time.time())


def _clear_failures(key: str):
    with _fail_lock:
        _failures.pop(key, None)


def reset_rate_limits():
    """Used by tests."""
    with _fail_lock:
        _failures.clear()


class LoginBody(BaseModel):
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=256)


def _create_token(user: User) -> str:
    now = datetime.now(timezone.utc)
    hours = int(get_setting("security.session_hours") or SESSION_HOURS)
    payload = {
        "sub": str(user.id),
        "username": user.username,
        "role": user.role,
        "iat": now,
        "exp": now + timedelta(hours=hours),
        "type": "access",
        "jti": uuid.uuid4().hex,                 # unique id => logout-la server-side revoke panna mudiyum
    }
    return jwt.encode(payload, get_settings().auth_secret_key, algorithm="HS256")


def decode_token(token: str) -> dict:
    return jwt.decode(token, get_settings().auth_secret_key, algorithms=["HS256"])


def _is_revoked(db, payload: dict) -> bool:
    jti = payload.get("jti")
    return bool(jti and db.get(RevokedToken, jti))


def get_current_user(request: Request) -> User:
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        raise HTTPException(status_code=401, detail="Authentication required")

    try:
        payload = decode_token(token)
        if payload.get("type") != "access":
            raise HTTPException(status_code=401, detail="Invalid session")
        user_id = int(payload["sub"])
    except (jwt.InvalidTokenError, KeyError, TypeError, ValueError):
        raise HTTPException(status_code=401, detail="Invalid or expired session")

    with session_scope() as db:
        if _is_revoked(db, payload):
            raise HTTPException(status_code=401, detail="Session was logged out")
        user = db.get(User, user_id)
        if user is None or not user.is_active:
            raise HTTPException(status_code=401, detail="User is inactive or unavailable")
        if user.role not in VALID_ROLES:
            raise HTTPException(status_code=403, detail="Account role is not permitted")
        return user


def require_roles(*allowed_roles):
    def dependency(user: User = Depends(get_current_user)):
        if user.role not in allowed_roles:
            raise HTTPException(status_code=403, detail="Permission denied")
        return user
    return dependency


def _cookie_secure(request: Request) -> bool:
    return get_settings().cookie_secure or request.url.scheme == "https"


@router.post("/login")
def login(body: LoginBody, response: Response, request: Request):
    username = body.username.strip()
    key = _fail_key(username, request)

    wait = _locked_for(key)
    if wait:
        retry_seconds = max(1, wait)
        raise HTTPException(
            status_code=429,
            detail=f"Too many sign-in attempts. Try again in {retry_seconds} second(s).",
            headers={"Retry-After": str(retry_seconds)},
        )

    with session_scope() as db:
        user = db.query(User).filter(User.username == username).first()
        ok = False
        if user is not None:
            ok = (user.is_active and user.role in VALID_ROLES
                  and password_hasher.verify(body.password, user.password_hash))
        else:
            password_hasher.verify(body.password, _DUMMY_HASH)     # timing equalizer

        if not ok:
            failed_user_id = user.id if user is not None else None
        else:
            user.last_login_at = utc_now()
            db.add(AuditLog(actor_user_id=user.id, actor_username=user.username, action="LOGIN",
                            resource_type="AUTH", resource_id=str(user.id), details={"role": user.role}))
            token = _create_token(user)
            user_info = {"id": user.id, "username": user.username, "full_name": user.full_name, "role": user.role}

    if not ok:
        _record_failure(key)
        with session_scope() as db:            # failed attempt audit (separate commit, because we raise next)
            db.add(AuditLog(actor_user_id=failed_user_id, actor_username=username[:80], action="LOGIN_FAILED",
                            resource_type="AUTH", resource_id=str(failed_user_id or ""),
                            details={"ip": request.client.host if request.client else ""}))
        raise HTTPException(status_code=401, detail="Invalid username or password")

    _clear_failures(key)
    response.set_cookie(
        key=COOKIE_NAME, value=token, httponly=True, secure=_cookie_secure(request), samesite="lax",
        max_age=int(get_setting("security.session_hours") or SESSION_HOURS) * 3600, path="/",
    )
    return {"authenticated": True, "user": user_info}


@router.get("/me")
def me(user: User = Depends(get_current_user)):
    return {"authenticated": True,
            "user": {"id": user.id, "username": user.username, "full_name": user.full_name, "role": user.role}}


@router.post("/logout")
def logout(request: Request, response: Response):
    """Secure logout: revoke the token server-side, audit it, then clear the cookie."""
    token = request.cookies.get(COOKIE_NAME)
    if token:
        try:
            payload = decode_token(token)
            jti = payload.get("jti")
            uid = int(payload["sub"])
            with session_scope() as db:
                if jti and not db.get(RevokedToken, jti):
                    db.add(RevokedToken(jti=jti, user_id=uid,
                                        expires_at=datetime.fromtimestamp(
                                            int(payload["exp"]), timezone.utc
                                        ).replace(tzinfo=None)))
                    u = db.get(User, uid)
                    db.add(AuditLog(actor_user_id=uid, actor_username=u.username if u else "", action="LOGOUT",
                                    resource_type="AUTH", resource_id=str(uid), details={}))
                # housekeeping: expired revocations are no longer needed
                db.query(RevokedToken).filter(RevokedToken.expires_at < utc_now()).delete()
        except (jwt.InvalidTokenError, KeyError, TypeError, ValueError):
            pass                                  # expired / bad token => just clear cookie
    response.delete_cookie(key=COOKIE_NAME, path="/", httponly=True, samesite="lax")
    return {"authenticated": False, "message": "Logged out"}
