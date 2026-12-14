"""Database-free foreign provider error mapping and credential redaction boundary."""

from __future__ import annotations

from dataclasses import dataclass
import re

__all__ = [
    "ProviderFailure",
    "map_foreign_error",
    "redact_provider_text",
]

_FILE_URL_RE = re.compile(r"(?i)\bfile://[^\s\"')\]]+")
_URL_USERINFO_RE = re.compile(r"([a-zA-Z][a-zA-Z0-9+.-]*://)([^\s/@\"']+)@")
_AUTH_SCHEME_RE = re.compile(r"(?i)\b(Bearer|Basic)\s+[^\s,;\"')\]}]+")
_QUERY_SECRET_RE = re.compile(
    r"(?i)([?&](?:access_token|refresh_token|id_token|client_secret|api[_-]?key|secret|password|passwd|token|key|sig|signature)=)[^&#\s,;\"')\]}]+"
)
_KV_SECRET_RE = re.compile(
    r"""(?i)\b((?:access_token|refresh_token|id_token|client_secret|api[_-]?key|x-goog-api-key|x-api-key|authorization|password|passwd|secret|token|key)\s*["']?\s*[=:]\s*["']?)(?!\[REDACTED\])([^\s,&"';})\]#]+)"""
)
_KNOWN_TOKEN_RE = re.compile(
    r"\b(?:eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+|sk-[A-Za-z0-9_-]{8,}|AIza[A-Za-z0-9_-]{10,}|ya29\.[A-Za-z0-9._-]+|EAA[A-Za-z0-9]{10,}|bw_(?:tlm|live)_[A-Za-z0-9_-]+|bwp_worker_[A-Za-z0-9_-]+)\b"
)
_UNIX_PATH_RE = re.compile(r"(?<![A-Za-z0-9._/-])/(?:[A-Za-z0-9._-]+/)+[A-Za-z0-9._-]+")
_WINDOWS_PATH_RE = re.compile(
    r"""\b[A-Za-z]:\\(?:[^\s,;"'\\/:*?<>|]+\\)*[^\s,;"'\\/:*?<>|]+"""
)

_MAX_MESSAGE_LENGTH = 500


@dataclass(frozen=True)
class ProviderFailure:
    """Normalized, redacted error boundary object for external provider calls."""

    provider: str
    code: str
    message: str
    retryable: bool
    status_code: int | None = None


def redact_provider_text(text: str) -> str:
    """Strip credentials, tokens, URL userinfo, and local file paths from provider text."""
    if not isinstance(text, str):
        text = "" if text is None else str(text)
    if not text:
        return ""

    cleaned = _FILE_URL_RE.sub("[REDACTED]", text)
    cleaned = _URL_USERINFO_RE.sub(r"\1[REDACTED]@", cleaned)
    cleaned = _AUTH_SCHEME_RE.sub(r"\1 [REDACTED]", cleaned)
    cleaned = _QUERY_SECRET_RE.sub(r"\1[REDACTED]", cleaned)
    cleaned = _KV_SECRET_RE.sub(r"\1[REDACTED]", cleaned)
    cleaned = _KNOWN_TOKEN_RE.sub("[REDACTED]", cleaned)
    cleaned = _UNIX_PATH_RE.sub("[REDACTED]", cleaned)
    cleaned = _WINDOWS_PATH_RE.sub("[REDACTED]", cleaned)
    return cleaned


def _extract_status_code(exc: BaseException, explicit: int | None) -> int | None:
    if explicit is not None:
        if isinstance(explicit, bool) or not isinstance(explicit, int):
            raise TypeError("status_code must be an integer or None")
        return explicit

    direct = getattr(exc, "status_code", None)
    if isinstance(direct, int) and not isinstance(direct, bool):
        return direct

    response = getattr(exc, "response", None)
    resp_status = getattr(response, "status_code", None)
    if isinstance(resp_status, int) and not isinstance(resp_status, bool):
        return resp_status

    return None


def _is_timeout_exception(exc: BaseException) -> bool:
    if isinstance(exc, TimeoutError):
        return True
    return any("timeout" in cls.__name__.lower() for cls in type(exc).__mro__)


def _is_connection_exception(exc: BaseException) -> bool:
    if isinstance(exc, ConnectionError):
        return True
    return any(
        marker in cls.__name__.lower()
        for cls in type(exc).__mro__
        for marker in ("connecterror", "networkerror", "connectionerror")
    )


def map_foreign_error(
    provider: str, exc: BaseException, *, status_code: int | None = None
) -> ProviderFailure:
    """Map an arbitrary SDK or HTTP exception into a safe, redacted ProviderFailure."""
    if not isinstance(provider, str) or not provider.strip():
        raise ValueError("provider must be a non-empty string")
    if not isinstance(exc, BaseException):
        raise TypeError("exc must be a BaseException instance")

    normalized_provider = provider.strip()
    effective_status = _extract_status_code(exc, status_code)

    if _is_timeout_exception(exc) or effective_status == 408:
        code = "TIMEOUT"
        retryable = True
    elif effective_status == 429:
        code = "RATE_LIMITED"
        retryable = True
    elif effective_status in {401, 403}:
        code = "AUTH_FAILED"
        retryable = False
    elif effective_status in {400, 422}:
        code = "INVALID_REQUEST"
        retryable = False
    elif effective_status == 404:
        code = "NOT_FOUND"
        retryable = False
    elif effective_status in {502, 503, 504}:
        code = "UPSTREAM_UNAVAILABLE"
        retryable = True
    elif effective_status is not None and 500 <= effective_status < 600:
        code = "UPSTREAM_ERROR"
        retryable = False
    elif effective_status is not None and 400 <= effective_status < 500:
        code = "CLIENT_ERROR"
        retryable = False
    elif _is_connection_exception(exc):
        code = "NETWORK_ERROR"
        retryable = True
    else:
        code = "PROVIDER_ERROR"
        retryable = False

    redacted = redact_provider_text(str(exc).strip())
    if not redacted:
        redacted = f"{normalized_provider} operation failed ({type(exc).__name__})"
    if len(redacted) > _MAX_MESSAGE_LENGTH:
        redacted = redacted[:_MAX_MESSAGE_LENGTH]

    return ProviderFailure(
        provider=normalized_provider,
        code=code,
        message=redacted,
        retryable=retryable,
        status_code=effective_status,
    )
