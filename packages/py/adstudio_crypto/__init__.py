"""Database-free encryption, API-key hashing, and HMAC state signing primitives."""

from __future__ import annotations

import base64
import hashlib
import hmac
import re

from cryptography.fernet import Fernet, InvalidToken

__all__ = [
    "decrypt_secret",
    "encrypt_secret",
    "hash_api_key",
    "sign_state_payload",
    "validate_fernet_key",
    "verify_state_payload",
]

_FERNET_KEY_RE = re.compile(rb"^[A-Za-z0-9_+/-]{43}=$")
_B64URL_SEGMENT_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_HEX_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

_DECRYPT_FAILURE_MESSAGE = (
    "Failed to decrypt stored OAuth token — the encryption key may have "
    "changed, or the stored value is corrupt."
)


def _malformed_key_error(env_name: str) -> ValueError:
    return ValueError(
        f"{env_name} is malformed — it must be a base64-encoded 32-byte "
        "key as produced by Fernet.generate_key()."
    )


def validate_fernet_key(
    raw: str | bytes, env_name: str = "OAUTH_TOKEN_ENCRYPTION_KEY"
) -> bytes:
    """Validate a Fernet key from configuration and return canonical ASCII bytes."""
    if raw is None or (isinstance(raw, (str, bytes)) and len(raw) == 0):
        raise ValueError(
            f"{env_name} environment variable is required to store OAuth "
            "tokens securely.\n"
            'Generate one with: python -c "from cryptography.fernet import '
            'Fernet; print(Fernet.generate_key().decode())"'
        )
    if isinstance(raw, bool) or not isinstance(raw, (str, bytes)):
        raise _malformed_key_error(env_name)

    try:
        key_bytes = raw.encode("ascii") if isinstance(raw, str) else bytes(raw)
        if not _FERNET_KEY_RE.fullmatch(key_bytes):
            raise ValueError("Invalid Fernet base64 key format")
        decoded = base64.urlsafe_b64decode(key_bytes)
        if len(decoded) != 32:
            raise ValueError("Invalid decoded Fernet key length")
        Fernet(key_bytes)
    except (ValueError, TypeError):
        raise _malformed_key_error(env_name) from None

    return key_bytes


def encrypt_secret(plaintext: str, key: str | bytes) -> str:
    """Encrypt a plaintext string with a validated Fernet key."""
    if not isinstance(plaintext, str):
        raise TypeError("Plaintext secret must be a string")
    validated_key = validate_fernet_key(key)
    return Fernet(validated_key).encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt_secret(ciphertext: str, key: str | bytes) -> str:
    """Decrypt a Fernet ciphertext string without leaking secret or key material."""
    validated_key = validate_fernet_key(key)
    if not isinstance(ciphertext, str) or not ciphertext:
        raise ValueError(_DECRYPT_FAILURE_MESSAGE)
    try:
        return (
            Fernet(validated_key).decrypt(ciphertext.encode("ascii")).decode("utf-8")
        )
    except (InvalidToken, ValueError, TypeError, UnicodeError):
        raise ValueError(_DECRYPT_FAILURE_MESSAGE) from None


def hash_api_key(raw_key: str) -> str:
    """Return the lowercase SHA-256 hex digest for a non-empty API key string."""
    if not isinstance(raw_key, str):
        raise TypeError("API key must be a string")
    if not raw_key or not raw_key.strip():
        raise ValueError("API key must be a non-empty string")
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def _validate_signing_secret(secret: str) -> bytes:
    if not isinstance(secret, str):
        raise TypeError("Signing secret must be a string")
    if not secret or not secret.strip():
        raise ValueError("Signing secret must be a non-empty string")
    return secret.encode("utf-8")


def sign_state_payload(payload: str, secret: str) -> str:
    """Sign a non-empty state payload with HMAC-SHA256."""
    if not isinstance(payload, str):
        raise TypeError("State payload must be a string")
    if not payload:
        raise ValueError("State payload must be a non-empty string")
    secret_bytes = _validate_signing_secret(secret)
    encoded = base64.urlsafe_b64encode(payload.encode("utf-8")).decode("ascii").rstrip("=")
    signature = hmac.new(
        secret_bytes, encoded.encode("ascii"), hashlib.sha256
    ).hexdigest()
    return f"{encoded}.{signature}"


def verify_state_payload(signed: str, secret: str) -> str:
    """Verify a signed state string in constant time and return the original payload."""
    secret_bytes = _validate_signing_secret(secret)
    if not isinstance(signed, str) or not signed:
        raise ValueError("Invalid signed state token")

    parts = signed.split(".")
    if len(parts) != 2 or not parts[0] or not parts[1]:
        raise ValueError("Invalid signed state token")

    encoded, provided_sig = parts
    try:
        encoded_ascii = encoded.encode("ascii")
        provided_ascii = provided_sig.encode("ascii")
    except UnicodeEncodeError:
        raise ValueError("Invalid signed state token") from None

    expected_sig = hmac.new(
        secret_bytes, encoded_ascii, hashlib.sha256
    ).hexdigest().encode("ascii")

    if not hmac.compare_digest(provided_ascii, expected_sig):
        raise ValueError("Invalid signed state signature")

    if not _B64URL_SEGMENT_RE.fullmatch(encoded) or not _HEX_SHA256_RE.fullmatch(
        provided_sig
    ):
        raise ValueError("Invalid signed state token")

    padding = "=" * (-len(encoded) % 4)
    try:
        return base64.urlsafe_b64decode(encoded + padding).decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        raise ValueError("Invalid signed state payload") from None
