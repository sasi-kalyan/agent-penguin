"""Login cookie handling, the require_user dependency, and a login throttle."""
import os
import threading
import time

from fastapi import HTTPException, Request, Response

from auth import users

COOKIE_NAME = "penguin_session"
# Set AGENT_PENGUIN_SECURE_COOKIES=1 when the site is served over HTTPS.
SECURE_COOKIES = os.environ.get("AGENT_PENGUIN_SECURE_COOKIES") == "1"

MAX_FAILURES = 5
WINDOW_SECONDS = 300

_failures: dict[tuple[str, str], list[float]] = {}
_failures_lock = threading.Lock()


def client_key(request: Request, username: str) -> tuple[str, str]:
    return (username.lower(), request.client.host if request.client else "unknown")


def check_throttle(key: tuple[str, str]) -> None:
    now = time.monotonic()
    with _failures_lock:
        recent = [t for t in _failures.get(key, []) if now - t < WINDOW_SECONDS]
        _failures[key] = recent
        if len(recent) >= MAX_FAILURES:
            raise HTTPException(status_code=429, detail="Too many failed sign-in attempts. Try again in a few minutes.")


def record_failure(key: tuple[str, str]) -> None:
    with _failures_lock:
        _failures.setdefault(key, []).append(time.monotonic())


def clear_failures(key: tuple[str, str]) -> None:
    with _failures_lock:
        _failures.pop(key, None)


def set_login_cookie(response: Response, token: str) -> None:
    response.set_cookie(COOKIE_NAME, token, max_age=users.SESSION_HOURS * 3600, httponly=True,
                        samesite="strict", secure=SECURE_COOKIES, path="/")


def optional_user(request: Request) -> str | None:
    return users.get_user_for_token(request.cookies.get(COOKIE_NAME))


def require_user(request: Request) -> str:
    username = optional_user(request)
    if username is None:
        raise HTTPException(status_code=401, detail="Please sign in")
    return username
