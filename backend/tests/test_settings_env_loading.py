"""Isolated tests verifying Settings loads AUTH_SECRET_KEY & CAMERA_ENCRYPTION_KEY from a dummy .env.

Never reads or modifies the production .env, secrets, database, or camera credentials.
"""
from __future__ import annotations

from cryptography.fernet import Fernet

from app.core.config import Settings, _load_dotenv_stdlib


def test_stdlib_dotenv_loader_and_settings_accept_dummy_env(tmp_path, monkeypatch):
    dummy_env = tmp_path / ".env"
    dummy_secret = "DUMMY_TEST_ONLY_SECRET_VALUE_AT_LEAST_32_CHARS"
    dummy_fernet = Fernet.generate_key().decode("ascii")
    dummy_env.write_text(
        f"\ufeffAUTH_SECRET_KEY={dummy_secret}\n"
        f"CAMERA_ENCRYPTION_KEY={dummy_fernet}\n",
        encoding="utf-8",
    )

    monkeypatch.delenv("AUTH_SECRET_KEY", raising=False)
    monkeypatch.delenv("CAMERA_ENCRYPTION_KEY", raising=False)

    assert _load_dotenv_stdlib(dummy_env) is True
    s = Settings(_env_file=str(dummy_env))
    assert s.auth_secret_key == dummy_secret
    assert s.camera_encryption_key == dummy_fernet


def test_stdlib_dotenv_loader_does_not_overwrite_existing_env(tmp_path, monkeypatch):
    dummy_env = tmp_path / ".env"
    dummy_env.write_text(
        "AUTH_SECRET_KEY=FROM_FILE_SHOULD_NOT_WIN_32_CHARACTERS_LONG\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("AUTH_SECRET_KEY", "FROM_OS_ENV_SHOULD_WIN_32_CHARACTERS_LONG")
    assert _load_dotenv_stdlib(dummy_env) is True
    import os
    assert os.environ["AUTH_SECRET_KEY"] == "FROM_OS_ENV_SHOULD_WIN_32_CHARACTERS_LONG"
