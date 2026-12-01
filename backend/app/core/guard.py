"""Request guard: per-IP rate limiting, login lockout and security headers.

State is in memory, so it is per-process: fine for a single container / worker. With several workers or
replicas, move the counters to Redis (or enforce limits at the reverse proxy)."""
import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request

from app.core.config import settings

_lock = threading.Lock()
_hits: dict[str, deque] = defaultdict(deque)
_fails: dict[str, deque] = defaultdict(deque)
_locked_until: dict[str, float] = {}


def client_ip(request: Request) -> str:
    if settings.TRUST_PROXY:
        fwd = request.headers.get("x-forwarded-for")
        if fwd:
            return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _allow(key: str, limit: int, window: float = 60.0) -> bool:
    now = time.monotonic()
    with _lock:
        q = _hits[key]
        while q and now - q[0] > window:
            q.popleft()
        if len(q) >= limit:
            return False
        q.append(now)
        return True


def rate_limited(request: Request) -> bool:
    if not settings.RATE_LIMIT_ENABLED:
        return False
    ip = client_ip(request)
    if request.url.path == "/api/auth/login" and not _allow(f"login:{ip}", settings.LOGIN_RATE_PER_MIN):
        return True
    return not _allow(f"all:{ip}", settings.RATE_LIMIT_PER_MIN)


# ---- account lockout (keyed by the submitted e-mail, whether or not the account exists) ----
def check_lock(email: str):
    key = email.strip().lower()
    with _lock:
        until = _locked_until.get(key, 0)
        if until > time.time():
            mins = int((until - time.time()) // 60) + 1
            raise HTTPException(429, f"Too many failed sign-in attempts. Try again in about {mins} minute(s).")
        if until:
            _locked_until.pop(key, None)


def is_locked(email: str) -> bool:
    with _lock:
        return _locked_until.get(email.strip().lower(), 0) > time.time()


def register_failure(email: str):
    key = email.strip().lower()
    now = time.time()
    window = settings.LOCKOUT_MINUTES * 60
    with _lock:
        q = _fails[key]
        while q and now - q[0] > window:
            q.popleft()
        q.append(now)
        if len(q) >= settings.LOCKOUT_ATTEMPTS:
            _locked_until[key] = now + window
            q.clear()


def register_success(email: str):
    key = email.strip().lower()
    with _lock:
        _fails.pop(key, None)
        _locked_until.pop(key, None)


def apply_headers(request: Request, response):
    h = response.headers
    h["X-Content-Type-Options"] = "nosniff"
    h["X-Frame-Options"] = "DENY"
    h["Referrer-Policy"] = "no-referrer"
    if request.url.path.startswith("/api"):
        h["Cache-Control"] = "no-store"
        if not request.url.path.startswith(("/api/docs", "/api/redoc")):
            h["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
    if settings.ENVIRONMENT == "production":
        h["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
