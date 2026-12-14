"""Unit tests for the database-free adstudio_providers contract package."""

from __future__ import annotations

import ast
from dataclasses import FrozenInstanceError
from pathlib import Path
from types import SimpleNamespace

import pytest

from adstudio_providers import ProviderFailure, map_foreign_error, redact_provider_text


def test_provider_failure_is_frozen_dataclass() -> None:
    failure = ProviderFailure(
        provider="meta",
        code="RATE_LIMITED",
        message="Too many calls",
        retryable=True,
        status_code=429,
    )
    assert failure.provider == "meta"
    assert failure.code == "RATE_LIMITED"
    assert failure.message == "Too many calls"
    assert failure.retryable is True
    assert failure.status_code == 429

    default_status = ProviderFailure(
        provider="gemini",
        code="TIMEOUT",
        message="Timed out",
        retryable=True,
    )
    assert default_status.status_code is None

    with pytest.raises(FrozenInstanceError):
        failure.message = "mutated"  # type: ignore[misc]


def test_redact_provider_text_strips_tokens_keys_userinfo_and_local_paths() -> None:
    raw = (
        "Upstream failed: Authorization: Bearer test_bearer_secret_8899, "
        "url=https://svc_user:svc_pass_7766@api.provider.example/v1/ads"
        "?access_token=ya29.secret_access_111&api_key=fal_secret_222&key=AIzaSecretKey333444, "
        'payload={"api_key": "sk-secret-55556666", "key": "raw_key_val_777"}, '
        "cert=/home/worker/.secrets/client_cert.pem, "
        r"win_cfg=D:\worker\secrets\provider_token.json"
    )
    cleaned = redact_provider_text(raw)

    for leaked in [
        "test_bearer_secret_8899",
        "svc_user",
        "svc_pass_7766",
        "ya29.secret_access_111",
        "fal_secret_222",
        "AIzaSecretKey333444",
        "sk-secret-55556666",
        "raw_key_val_777",
        "/home/worker/.secrets/client_cert.pem",
        "client_cert.pem",
        r"D:\worker\secrets\provider_token.json",
        "provider_token.json",
    ]:
        assert leaked not in cleaned

    assert "api.provider.example/v1/ads" in cleaned
    assert "[REDACTED]" in cleaned


class CustomReadTimeoutError(Exception):
    """Simulates httpx.ReadTimeout without inheriting builtin TimeoutError."""


def test_map_foreign_error_classifications_and_redaction() -> None:
    secret_tok = "Bearer live_secret_token_xyz987"
    secret_qs = "access_token=oauth_secret_abc123&key=secret_q_key_456"

    t1 = map_foreign_error("gemini", TimeoutError(f"Timed out calling {secret_tok}"))
    assert t1.provider == "gemini"
    assert t1.retryable is True
    assert "live_secret_token_xyz987" not in t1.message

    t2 = map_foreign_error("fal", CustomReadTimeoutError(f"Read timeout {secret_qs}"))
    assert t2.retryable is True
    assert "oauth_secret_abc123" not in t2.message
    assert "secret_q_key_456" not in t2.message

    for retryable_status in (429, 502, 503, 504):
        mapped = map_foreign_error(
            "meta",
            RuntimeError(f"HTTP {retryable_status} api_key=secret_meta_key_99"),
            status_code=retryable_status,
        )
        assert mapped.retryable is True
        assert mapped.status_code == retryable_status
        assert "secret_meta_key_99" not in mapped.message

    for auth_status in (401, 403):
        mapped = map_foreign_error(
            "google_ads",
            RuntimeError(f"Rejected {secret_tok}"),
            status_code=auth_status,
        )
        assert mapped.code == "AUTH_FAILED"
        assert mapped.retryable is False
        assert mapped.status_code == auth_status
        assert "live_secret_token_xyz987" not in mapped.message

    for invalid_status in (400, 422):
        mapped = map_foreign_error(
            "tiktok_ads",
            ValueError("Bad budget field key=secret_tiktok_key"),
            status_code=invalid_status,
        )
        assert mapped.code == "INVALID_REQUEST"
        assert mapped.retryable is False
        assert mapped.status_code == invalid_status
        assert "secret_tiktok_key" not in mapped.message

    exc_with_response = Exception("Upstream unauthorized")
    exc_with_response.response = SimpleNamespace(status_code=401)  # type: ignore[attr-defined]
    inferred = map_foreign_error("meta", exc_with_response)
    assert inferred.code == "AUTH_FAILED"
    assert inferred.retryable is False
    assert inferred.status_code == 401


def test_package_has_zero_app_backend_or_orm_imports() -> None:
    pkg_init = Path(__file__).resolve().parents[1] / "__init__.py"
    tree = ast.parse(pkg_init.read_text(), filename=str(pkg_init))
    forbidden_prefixes = ("app", "backend", "sqlalchemy")
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert not alias.name.startswith(forbidden_prefixes)
        elif isinstance(node, ast.ImportFrom) and node.module:
            assert not node.module.startswith(forbidden_prefixes)
