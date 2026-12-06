"""Unit tests for the database-free adstudio_crypto contract package."""

from __future__ import annotations

import ast
import base64
import hashlib
import hmac
from pathlib import Path
from unittest.mock import patch

from cryptography.fernet import Fernet
import pytest

from adstudio_crypto import (
    decrypt_secret,
    encrypt_secret,
    hash_api_key,
    sign_state_payload,
    validate_fernet_key,
    verify_state_payload,
)


def test_validate_fernet_key_accepts_str_and_bytes() -> None:
    raw_bytes = Fernet.generate_key()
    raw_str = raw_bytes.decode("ascii")

    validated_from_bytes = validate_fernet_key(raw_bytes)
    validated_from_str = validate_fernet_key(raw_str)

    assert isinstance(validated_from_bytes, bytes)
    assert validated_from_bytes == raw_bytes
    assert validated_from_str == raw_bytes


@pytest.mark.parametrize("empty_value", ["", b"", None])
def test_validate_fernet_key_rejects_empty_with_env_name(empty_value: object) -> None:
    with pytest.raises(ValueError) as exc_info:
        validate_fernet_key(empty_value, env_name="CUSTOM_ENCRYPTION_KEY")  # type: ignore[arg-type]

    msg = str(exc_info.value)
    assert "CUSTOM_ENCRYPTION_KEY" in msg
    assert "is required to store OAuth tokens securely" in msg


def test_validate_fernet_key_rejects_malformed_without_echoing_secret() -> None:
    short_secret = base64.urlsafe_b64encode(b"k" * 31).decode("ascii")
    valid_secret = Fernet.generate_key().decode("ascii")
    bad_inputs: list[object] = [
        "raw-plaintext-secret-material-987654",
        short_secret,
        valid_secret + "extra",
        f"  {valid_secret}  ",
        12345,
        True,
    ]
    for bad in bad_inputs:
        with pytest.raises(ValueError) as exc_info:
            validate_fernet_key(bad, env_name="OAUTH_TOKEN_ENCRYPTION_KEY")  # type: ignore[arg-type]
        msg = str(exc_info.value)
        assert "OAUTH_TOKEN_ENCRYPTION_KEY is malformed" in msg
        if isinstance(bad, str) and bad.strip():
            assert bad.strip() not in msg


def test_encrypt_and_decrypt_roundtrip_unicode_and_ascii() -> None:
    key_bytes = Fernet.generate_key()
    key_str = key_bytes.decode("ascii")

    samples = [
        "test-oauth-refresh-token-12345",
        '{"scope":"ads:read","account":"act_99"}',
        "unicode-secret-cafe-\u2603-\u03a9",
        "",
    ]
    for sample in samples:
        ct_one = encrypt_secret(sample, key_str)
        ct_two = encrypt_secret(sample, key_bytes)
        assert isinstance(ct_one, str)
        assert ct_one != ct_two
        assert sample not in ct_one or sample == ""
        assert decrypt_secret(ct_one, key_bytes) == sample
        assert decrypt_secret(ct_two, key_str) == sample


def test_decrypt_secret_rejects_wrong_key_and_corrupt_ciphertext_safely() -> None:
    key_one = Fernet.generate_key().decode("ascii")
    key_two = Fernet.generate_key().decode("ascii")
    secret_plain = "test-super-sensitive-refresh-token"
    ciphertext = encrypt_secret(secret_plain, key_one)

    for bad_cipher, verify_key in [
        (ciphertext, key_two),
        ("corrupt-not-a-fernet-token-value", key_one),
        (ciphertext[:-6] + "AAAAAA", key_one),
        ("", key_one),
    ]:
        with pytest.raises(ValueError) as exc_info:
            decrypt_secret(bad_cipher, verify_key)
        msg = str(exc_info.value)
        assert "Failed to decrypt stored OAuth token" in msg
        assert secret_plain not in msg
        assert key_one not in msg
        assert key_two not in msg
        if bad_cipher:
            assert bad_cipher not in msg


def test_hash_api_key_computes_sha256_and_rejects_empty() -> None:
    raw = "bw_live_test_key_material_0123456789"
    expected = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    assert hash_api_key(raw) == expected
    assert len(hash_api_key(raw)) == 64

    for empty in ["", "   ", "\t\n"]:
        with pytest.raises(ValueError):
            hash_api_key(empty)

    for non_str in [None, 123, b"bw_live_bytes"]:
        with pytest.raises(TypeError):
            hash_api_key(non_str)  # type: ignore[arg-type]


def test_sign_and_verify_state_payload_roundtrip_and_constant_time_check() -> None:
    secret = "test-hmac-signing-secret-key-99"
    payload = '{"sub":"user-123","provider":"google.ads","nonce":"abc.def:1"}'

    signed = sign_state_payload(payload, secret)
    assert isinstance(signed, str)
    assert secret not in signed

    with patch("adstudio_crypto.hmac.compare_digest", wraps=hmac.compare_digest) as spy:
        recovered = verify_state_payload(signed, secret)
        assert spy.call_count == 1
    assert recovered == payload


def test_verify_state_payload_rejects_tampering_and_wrong_secret() -> None:
    secret = "test-signing-secret-alpha"
    other_secret = "test-signing-secret-beta"
    signed = sign_state_payload("state-payload-value", secret)
    body, sig = signed.split(".", 1)
    flipped_sig = ("0" if sig[0] != "0" else "1") + sig[1:]
    flipped_body = ("A" if body[0] != "A" else "B") + body[1:]

    for candidate, key in [
        (signed, other_secret),
        (f"{body}.{flipped_sig}", secret),
        (f"{flipped_body}.{sig}", secret),
        ("missing-delimiter-token", secret),
        (f"{body}.extra.{sig}", secret),
        ("", secret),
    ]:
        with pytest.raises(ValueError) as exc_info:
            verify_state_payload(candidate, key)
        msg = str(exc_info.value)
        assert secret not in msg
        assert other_secret not in msg

    with pytest.raises(ValueError):
        sign_state_payload("", secret)
    with pytest.raises(ValueError):
        sign_state_payload("valid", "")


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
