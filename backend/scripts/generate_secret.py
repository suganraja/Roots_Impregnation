"""Prints a strong random AUTH_SECRET_KEY. Usage: python scripts/generate_secret.py"""
import secrets
print(secrets.token_urlsafe(48))
