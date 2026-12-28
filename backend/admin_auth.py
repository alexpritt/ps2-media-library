import secrets
import threading
import time
from typing import Dict, Optional

from fastapi import HTTPException


SESSION_SECONDS = 12 * 60 * 60
LOGIN_WINDOW_SECONDS = 5 * 60
LOGIN_ATTEMPTS = 5
MAX_TRACKED_CLIENTS = 10000

tokens: Dict[str, float] = {}
_failures: Dict[str, list[float]] = {}
_lock = threading.Lock()


def login(password: str, configured_password: str, client: str) -> str:
    now = time.monotonic()
    with _lock:
        for key in list(_failures):
            recent = [attempt for attempt in _failures[key] if now - attempt < LOGIN_WINDOW_SECONDS]
            if recent:
                _failures[key] = recent
            else:
                del _failures[key]
        attempts = _failures.get(client, [])
        if len(attempts) >= LOGIN_ATTEMPTS:
            retry_after = max(1, int(LOGIN_WINDOW_SECONDS - (now - attempts[0])) + 1)
            raise HTTPException(
                status_code=429,
                detail="Too many login attempts. Please try again later.",
                headers={"Retry-After": str(retry_after)},
            )
        if not secrets.compare_digest(password.encode("utf-8"), configured_password.encode("utf-8")):
            if client not in _failures and len(_failures) >= MAX_TRACKED_CLIENTS:
                raise HTTPException(status_code=503, detail="Login is temporarily unavailable.")
            _failures.setdefault(client, []).append(now)
            raise HTTPException(status_code=401, detail="Invalid password")
        _failures.pop(client, None)
        for token, expiry in list(tokens.items()):
            if expiry <= now:
                del tokens[token]
        token = secrets.token_urlsafe(32)
        tokens[token] = now + SESSION_SECONDS
        return token


def require_admin(authorization: Optional[str]) -> None:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Admin authorization required")
    token = authorization.removeprefix("Bearer ").strip()
    with _lock:
        expiry = tokens.get(token)
        if expiry is None or expiry <= time.monotonic():
            tokens.pop(token, None)
            raise HTTPException(status_code=401, detail="Invalid or expired admin token")


def logout(authorization: Optional[str]) -> None:
    require_admin(authorization)
    token = authorization.removeprefix("Bearer ").strip()
    with _lock:
        tokens.pop(token, None)
