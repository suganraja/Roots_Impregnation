"""Authentication: Argon2 password check, signed cookie session (JWT), server-side logout revocation,
login rate limiting / lockout and audit of login / failed login / logout.
RBAC helper `require_roles` is UNCHANGED (roles: USER, ADMIN, SUPER_ADMIN)."""
import hashlib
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
        if getattr(user, "is_locked", False):
            raise HTTPException(status_code=401, detail="Account is locked")
        exp_at = getattr(user, "account_expires_at", None)
        if exp_at and exp_at < utc_now():
            raise HTTPException(status_code=401, detail="Account has expired")
        reset_at = getattr(user, "last_password_reset_at", None)
        iat_raw = payload.get("iat")
        if iat_raw is not None:
            try:
                token_iat = datetime.fromtimestamp(int(iat_raw), timezone.utc).replace(tzinfo=None)
                if reset_at and token_iat + timedelta(seconds=2) < reset_at:
                    raise HTTPException(status_code=401, detail="Session expired due to password reset")
                force_logout_ev = (
                    db.query(AuditLog.created_at)
                    .filter(
                        AuditLog.resource_id == str(user.id),
                        AuditLog.action.in_(["USER_FORCE_LOGOUT", "ADMIN_FORCE_LOGOUT", "SUPER_ADMIN_FORCE_LOGOUT"]),
                    )
                    .order_by(AuditLog.created_at.desc())
                    .first()
                )
                if force_logout_ev and force_logout_ev[0] and token_iat + timedelta(seconds=2) < force_logout_ev[0]:
                    raise HTTPException(status_code=401, detail="Session was revoked by an administrator")
            except (TypeError, ValueError, OSError):
                pass
        if user.role not in VALID_ROLES:
            raise HTTPException(status_code=403, detail="Account role is not permitted")
        user.last_activity_at = utc_now()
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

    block_reason = None
    with session_scope() as db:
        user = db.query(User).filter(User.username == username).first()
        now = utc_now()
        ok = False
        if user is not None:
            if getattr(user, "is_locked", False):
                block_reason = "LOCKED"
                failed_user_id = user.id
            elif getattr(user, "activate_at", None) and user.activate_at > now:
                block_reason = "PENDING_ACTIVATION"
                failed_user_id = user.id
            elif getattr(user, "account_expires_at", None) and user.account_expires_at < now:
                block_reason = "EXPIRED"
                failed_user_id = user.id
            else:
                ok = (user.is_active and user.role in VALID_ROLES
                      and password_hasher.verify(body.password, user.password_hash))
                if not ok:
                    failed_user_id = user.id
                    attempts = int(getattr(user, "failed_login_attempts", 0) or 0) + 1
                    user.failed_login_attempts = attempts
                    configured_limit = int(get_setting("security.max_login_attempts"))
                    lock_threshold = max(configured_limit, MINIMUM_RATE_LIMIT_ATTEMPTS)
                    if attempts >= lock_threshold and user.role != "SUPER_ADMIN":
                        user.is_locked = True
                        db.add(AuditLog(
                            actor_user_id=user.id, actor_username=user.username,
                            action="ACCOUNT_AUTO_LOCKED", resource_type=user.role,
                            resource_id=str(user.id), details={"failed_attempts": attempts},
                        ))
        else:
            password_hasher.verify(body.password, _DUMMY_HASH)     # timing equalizer
            failed_user_id = None

        if ok:
            user.last_login_at = now
            user.last_activity_at = now
            user.failed_login_attempts = 0
            token = _create_token(user)
            try:
                _jti = str(decode_token(token).get("jti") or "")
                _sref = hashlib.sha256(_jti.encode("utf-8")).hexdigest()[:12] if _jti else ""
            except Exception:
                _sref = ""
            _ua = request.headers.get("user-agent", "")
            _browser = "Edge" if "Edg/" in _ua else ("Chrome" if "Chrome/" in _ua else ("Firefox" if "Firefox/" in _ua else ("Safari" if "Safari/" in _ua else "Unknown")))
            _os = "Windows" if "Windows" in _ua else ("macOS" if ("Mac OS X" in _ua or "Macintosh" in _ua) else ("Linux" if "Linux" in _ua else "Unknown"))
            db.add(AuditLog(
                actor_user_id=user.id, actor_username=user.username, action="LOGIN",
                resource_type="AUTH", resource_id=str(user.id),
                details={
                    "role": user.role,
                    "actor_role": user.role,
                    "ip": request.client.host if request.client else "",
                    "browser": _browser,
                    "os": _os,
                    "session_ref": _sref,
                },
            ))
            user_info = {
                "id": user.id,
                "username": user.username,
                "full_name": user.full_name,
                "role": user.role,
                "must_change_password": bool(getattr(user, "must_change_password", False)),
            }

    if block_reason:
        action_map = {
            "LOCKED": "LOGIN_LOCKED_BLOCKED",
            "PENDING_ACTIVATION": "LOGIN_PENDING_BLOCKED",
            "EXPIRED": "LOGIN_EXPIRED_BLOCKED",
        }
        detail_map = {
            "LOCKED": "This account is locked. Contact your administrator to unlock it.",
            "PENDING_ACTIVATION": "This account is pending activation.",
            "EXPIRED": "This account has expired. Contact your administrator.",
        }
        with session_scope() as db:
            db.add(AuditLog(actor_user_id=failed_user_id, actor_username=username[:80],
                            action=action_map[block_reason], resource_type="AUTH",
                            resource_id=str(failed_user_id or ""),
                            details={"ip": request.client.host if request.client else ""}))
        raise HTTPException(status_code=403, detail=detail_map[block_reason])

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
    response.delete_cookie(
        key=COOKIE_NAME,
        path="/",
        httponly=True,
        secure=_cookie_secure(request),
        samesite="lax",
    )
    return {"authenticated": False, "message": "Logged out"}
