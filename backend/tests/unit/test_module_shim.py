"""Regression tests for compatibility shims across unittest.mock and pytest 9.2+ monkeypatch undo."""

import importlib
from unittest.mock import patch

import pytest

SHIM_CASES = [
    ("app.creatives.api", "store_upload"),
    ("app.api.v1.leadrouter", "provider"),
    ("app.api.v1.tiktok_ads", "date"),
    ("app.api.v1.plugins", "service"),
    ("app.api.v1.generated_ads", "require_provider_key"),
    ("app.api.v1.google_ads", "exchange_code_for_tokens"),
    ("app.api.v1.overview", "get_valid_tiktok_access_token"),
    ("app.api.v1.campaign_settings", "capture_exception"),
    ("app.api.v1.facebook", "get_facebook_service"),
]


@pytest.mark.parametrize("module_path,attr_name", SHIM_CASES)
def test_shim_preserves_target_attributes_across_patch_and_delattr_undo(
    module_path: str, attr_name: str
):
    shim = importlib.import_module(module_path)
    assert attr_name in shim.__dict__
    original = getattr(shim, attr_name)
    sentinel = object()

    with patch(f"{module_path}.{attr_name}", sentinel):
        assert getattr(shim, attr_name) is sentinel
    assert getattr(shim, attr_name) is original

    # Simulate pytest 9.2+ MonkeyPatch.undo() when oldval is treated as NOTSET
    setattr(shim, attr_name, sentinel)
    assert getattr(shim, attr_name) is sentinel
    delattr(shim, attr_name)
    assert getattr(shim, attr_name) is original
    assert attr_name in shim.__dict__
