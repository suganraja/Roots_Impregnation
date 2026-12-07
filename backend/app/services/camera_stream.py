"""Secure camera credential handling and ONVIF RTSP stream resolution."""
from __future__ import annotations

import ipaddress
from urllib.parse import quote, urlsplit, urlunsplit

from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException
from onvif import ONVIFCamera

from ..core.config import get_settings


def _fernet() -> Fernet:
    key = get_settings().camera_encryption_key.encode("ascii")
    return Fernet(key)
    # hello this edited 


def encrypt_camera_password(password: str) -> str:
    if not isinstance(password, str) or not password:
        raise ValueError("Camera password cannot be empty")
    return _fernet().encrypt(password.encode("utf-8")).decode("ascii")


def decrypt_camera_password(encrypted: str) -> str:
    try:
        return _fernet().decrypt(encrypted.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError, UnicodeError):
        raise HTTPException(status_code=500, detail="Stored camera credentials could not be decrypted")


def validate_camera_address(address: str) -> str:
    value = (address or "").strip()
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        raise HTTPException(status_code=422, detail="Enter a valid camera IPv4 or IPv6 address")


def validate_onvif_port(port: int) -> int:
    if isinstance(port, bool) or not 1 <= int(port) <= 65535:
        raise HTTPException(status_code=422, detail="ONVIF port must be between 1 and 65535")
    return int(port)


def _inject_credentials(uri: str, username: str, password: str) -> str:
    try:
        parsed = urlsplit(uri)
        if parsed.scheme.lower() != "rtsp" or not parsed.hostname:
            raise ValueError("Invalid RTSP URI")
        host = parsed.hostname
        if parsed.port:
            host = f"{host}:{parsed.port}"
        if ":" in parsed.hostname and not parsed.hostname.startswith("["):
            host = f"[{parsed.hostname}]" + (f":{parsed.port}" if parsed.port else "")
        user_info = f"{quote(username, safe='')}:{quote(password, safe='')}@"
        return urlunsplit(("rtsp", user_info + host, parsed.path, parsed.query, parsed.fragment))
    except (ValueError, TypeError):
        raise HTTPException(status_code=502, detail="Camera returned an invalid RTSP stream address")


def resolve_camera_stream(camera) -> str:
    """Resolve a configured camera to an RTSP URI without exposing credentials."""
    address = getattr(camera, "ip_address", None)
    username = getattr(camera, "username", None)
    encrypted = getattr(camera, "password_encrypted", None)

    if address and username and encrypted:
        address = validate_camera_address(address)
        port = validate_onvif_port(getattr(camera, "onvif_port", None) or 80)
        password = decrypt_camera_password(encrypted)
        try:
            device = ONVIFCamera(address, port, username, password)
            media = device.create_media_service()
            profiles = media.GetProfiles()
            if not profiles:
                raise HTTPException(status_code=502, detail="Camera has no ONVIF media profiles")
            result = media.GetStreamUri({
                "StreamSetup": {
                    "Stream": "RTP-Unicast",
                    "Transport": {"Protocol": "RTSP"},
                },
                "ProfileToken": profiles[0].token,
            })
            uri = getattr(result, "Uri", None)
            if not uri:
                raise HTTPException(status_code=502, detail="Camera did not provide an RTSP stream")
            return _inject_credentials(uri, username, password)
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(
                status_code=502,
                detail="ONVIF connection failed; verify camera IP, ONVIF port, credentials and network",
            )

    # Backward compatibility for cameras configured before IP/ONVIF integration.
    legacy_url = getattr(camera, "rtsp_url", None)
    if legacy_url:
        parsed = urlsplit(legacy_url)
        if parsed.scheme.lower() == "rtsp" and parsed.hostname:
            return legacy_url
        raise HTTPException(status_code=400, detail="Legacy camera stream configuration is invalid")

    raise HTTPException(status_code=400, detail="Camera is not configured; add its IP and ONVIF credentials")
