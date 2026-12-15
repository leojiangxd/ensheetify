"""Password hashing and cookie sessions."""
import hashlib
import hmac
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import Cookie, HTTPException

from api import db

COOKIE_NAME = "session"
SessionCookie = Annotated[str | None, Cookie(alias=COOKIE_NAME)]
SESSION_DAYS = 30
MIN_PASSWORD_LENGTH = 8  # same as web/src/auth.ts
EMAIL_PATTERN = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")  # same rule as web/src/auth.ts
SCRYPT_COST = {"n": 2**14, "r": 8, "p": 1}  # deliberately slow so leaked hashes are expensive to guess


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, **SCRYPT_COST)
    return f"scrypt${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    _scheme, salt, digest = stored_hash.split("$")
    candidate = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), **SCRYPT_COST)
    return hmac.compare_digest(candidate.hex(), digest)


def validate_registration(name: str, email: str, password: str) -> str | None:
    """The first problem as a user-facing message, or None. Mirrors web/src/auth.ts."""
    if not name.strip():
        return "Enter your name."
    if not EMAIL_PATTERN.match(email.strip()):
        return "Enter an email address like name@example.com."
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Use at least {MIN_PASSWORD_LENGTH} characters."
    return None


def _hash_token(token: str) -> str:
    """Only the hash is stored, so a leaked database holds no usable session tokens."""
    return hashlib.sha256(token.encode()).hexdigest()


def create_session(user_id: str) -> str:
    token = secrets.token_urlsafe(32)
    expires_at = (datetime.now(timezone.utc) + timedelta(days=SESSION_DAYS)).isoformat(timespec="seconds")
    with db.connect() as connection:
        connection.execute(
            "INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (?, ?, ?)",
            (_hash_token(token), user_id, expires_at),
        )
    return token


def delete_session(token: str) -> None:
    with db.connect() as connection:
        connection.execute("DELETE FROM sessions WHERE token_hash = ?", (_hash_token(token),))


def current_user(session_token: SessionCookie = None) -> dict:
    """FastAPI dependency: the logged-in user, or 401."""
    if session_token:
        with db.connect() as connection:
            row = connection.execute(
                "SELECT users.id, users.name, users.email FROM sessions JOIN users ON users.id = sessions.user_id"
                " WHERE sessions.token_hash = ? AND sessions.expires_at > ?",
                (_hash_token(session_token), db.utc_now()),
            ).fetchone()
        if row is not None:
            return dict(row)
    raise HTTPException(status_code=401, detail="Log in first.")
