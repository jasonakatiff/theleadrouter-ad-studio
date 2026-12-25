"""Fernet-based encryption for OAuth tokens stored at rest (Google Ads, TikTok
Ads refresh/access tokens). Fails loudly at import time if the key is missing
or malformed — there is no silent plaintext fallback."""

import os
from pathlib import Path
import sys

try:
    from adstudio_crypto import decrypt_secret, encrypt_secret, validate_fernet_key
except ModuleNotFoundError:
    for _pkg_path in (
        Path(__file__).resolve().parents[3] / "packages/py",
        Path("/opt/adstudio/py"),
    ):
        if _pkg_path.exists() and str(_pkg_path) not in sys.path:
            sys.path.append(str(_pkg_path))
    from adstudio_crypto import decrypt_secret, encrypt_secret, validate_fernet_key

_KEY_ENV_VAR = "OAUTH_TOKEN_ENCRYPTION_KEY"


def _load_key() -> bytes:
    return validate_fernet_key(os.getenv(_KEY_ENV_VAR, ""), env_name=_KEY_ENV_VAR)


_KEY = _load_key()


def encrypt_token(plaintext: str) -> str:
    """Encrypt a token for storage. Returns a string safe to store in a Text column."""
    return encrypt_secret(plaintext, _KEY)


def decrypt_token(ciphertext: str) -> str:
    """Decrypt a token previously produced by encrypt_token. Raises ValueError
    if the ciphertext is corrupt or was encrypted with a different key."""
    return decrypt_secret(ciphertext, _KEY)
