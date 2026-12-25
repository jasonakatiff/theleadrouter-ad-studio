from collections import defaultdict, deque
import threading
import time
from fastapi import HTTPException
from slowapi import Limiter
from slowapi.util import get_remote_address

# Rate limiter - uses client IP for rate limiting
limiter = Limiter(key_func=get_remote_address)

# Per-account failed login throttling (independent of IP / X-Forwarded-For)
LOGIN_ACCOUNT_MAX_FAILURES = 10
LOGIN_ACCOUNT_WINDOW_SECONDS = 15 * 60
LOGIN_ACCOUNT_MAX_TRACKED_KEYS = 10_000
_login_failures: dict[str, deque[float]] = defaultdict(deque)
_login_failures_lock = threading.Lock()


def _normalize_account_key(identifier: str) -> str:
    return (identifier or "").strip().lower()


def _prune_stale_login_keys_locked(cutoff: float) -> None:
    if len(_login_failures) < LOGIN_ACCOUNT_MAX_TRACKED_KEYS:
        return
    stale = [k for k, v in _login_failures.items() if not v or v[-1] <= cutoff]
    for k in stale:
        _login_failures.pop(k, None)
    if len(_login_failures) >= LOGIN_ACCOUNT_MAX_TRACKED_KEYS:
        oldest = min(_login_failures.items(), key=lambda item: item[1][-1])[0]
        _login_failures.pop(oldest, None)


def check_login_account_rate_limit(identifier: str) -> None:
    key = _normalize_account_key(identifier)
    if not key:
        return
    now = time.monotonic()
    cutoff = now - LOGIN_ACCOUNT_WINDOW_SECONDS
    with _login_failures_lock:
        attempts = _login_failures.get(key)
        if not attempts:
            return
        while attempts and attempts[0] <= cutoff:
            attempts.popleft()
        if not attempts:
            _login_failures.pop(key, None)
            return
        if len(attempts) >= LOGIN_ACCOUNT_MAX_FAILURES:
            retry_after = max(1, int(LOGIN_ACCOUNT_WINDOW_SECONDS - (now - attempts[0])))
            raise HTTPException(
                status_code=429,
                detail="Too many failed login attempts for this account. Please try again later.",
                headers={"Retry-After": str(retry_after)},
            )


def record_failed_login(identifier: str) -> None:
    key = _normalize_account_key(identifier)
    if not key:
        return
    now = time.monotonic()
    cutoff = now - LOGIN_ACCOUNT_WINDOW_SECONDS
    with _login_failures_lock:
        if key not in _login_failures:
            _prune_stale_login_keys_locked(cutoff)
        attempts = _login_failures[key]
        while attempts and attempts[0] <= cutoff:
            attempts.popleft()
        attempts.append(now)


def clear_failed_logins(identifier: str) -> None:
    key = _normalize_account_key(identifier)
    if not key:
        return
    with _login_failures_lock:
        _login_failures.pop(key, None)


def reset_login_account_limits() -> None:
    with _login_failures_lock:
        _login_failures.clear()
