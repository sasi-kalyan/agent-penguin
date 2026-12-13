"""Users, password hashing, and server-side login sessions (stdlib only)."""
import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta, timezone

from storage.db import _connect

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,64}$")
MIN_PASSWORD_LENGTH = 10
MAX_PASSWORD_LENGTH = 256
SESSION_HOURS = 8
_SCRYPT = {"n": 2 ** 14, "r": 8, "p": 1}


class UserError(ValueError):
    pass


def _now() -> datetime:
    return datetime.now(timezone.utc)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, **_SCRYPT)
    return f"scrypt${_SCRYPT['n']}${_SCRYPT['r']}${_SCRYPT['p']}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, n, r, p, salt, digest = stored.split("$")
        candidate = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(candidate, bytes.fromhex(digest))


# Verified against when the username does not exist, so a missing user takes as long as a wrong password.
_DUMMY_HASH = hash_password(secrets.token_urlsafe(16))


def _check_password_rules(password: str) -> None:
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        raise UserError(f"Password must be {MIN_PASSWORD_LENGTH}-{MAX_PASSWORD_LENGTH} characters")


def create_user(username: str, password: str) -> None:
    if not USERNAME_RE.match(username):
        raise UserError("Username must be 3-64 characters: letters, digits, '_', '.', '-'")
    _check_password_rules(password)
    with _connect() as conn:
        if conn.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone():
            raise UserError(f"User '{username}' already exists")
        conn.execute("INSERT INTO users (username, password_hash, created_at) VALUES (?, ?, ?)",
                     (username, hash_password(password), _now().isoformat()))


def set_password(username: str, password: str) -> None:
    _check_password_rules(password)
    with _connect() as conn:
        cursor = conn.execute("UPDATE users SET password_hash = ? WHERE username = ?",
                              (hash_password(password), username))
        if cursor.rowcount == 0:
            raise UserError(f"User '{username}' does not exist")
        conn.execute("DELETE FROM auth_sessions WHERE username = ? COLLATE NOCASE", (username,))


def has_users() -> bool:
    with _connect() as conn:
        return conn.execute("SELECT 1 FROM users LIMIT 1").fetchone() is not None


def authenticate(username: str, password: str) -> str | None:
    """Return the canonical username if the credentials are valid."""
    with _connect() as conn:
        row = conn.execute("SELECT username, password_hash, disabled FROM users WHERE username = ?",
                           (username,)).fetchone()
    valid = verify_password(password, row["password_hash"] if row else _DUMMY_HASH)
    if row and valid and not row["disabled"]:
        return row["username"]
    return None


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_login_session(username: str) -> str:
    token = secrets.token_urlsafe(32)
    now = _now()
    with _connect() as conn:
        conn.execute("DELETE FROM auth_sessions WHERE expires_at < ?", (now.isoformat(),))
        conn.execute("INSERT INTO auth_sessions (token_hash, username, created_at, expires_at) VALUES (?, ?, ?, ?)",
                     (_token_hash(token), username, now.isoformat(),
                      (now + timedelta(hours=SESSION_HOURS)).isoformat()))
    return token


def get_user_for_token(token: str | None) -> str | None:
    if not token:
        return None
    with _connect() as conn:
        row = conn.execute(
            "SELECT s.username FROM auth_sessions s JOIN users u ON u.username = s.username "
            "WHERE s.token_hash = ? AND s.expires_at > ? AND u.disabled = 0",
            (_token_hash(token), _now().isoformat())).fetchone()
    return row["username"] if row else None


def delete_login_session(token: str | None) -> None:
    if token:
        with _connect() as conn:
            conn.execute("DELETE FROM auth_sessions WHERE token_hash = ?", (_token_hash(token),))
