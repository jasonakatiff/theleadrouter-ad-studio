"""Response policy for browsers and shared caches."""

import asyncio

import pytest
from fastapi import Request, Response
from fastapi.responses import RedirectResponse

from app.main import add_security_headers


def apply_headers(path, response):
    async def respond(request):
        return response

    request = Request({"type": "http", "scheme": "https", "path": path, "headers": []})
    return asyncio.run(add_security_headers(request, respond)).headers


@pytest.mark.parametrize("path", ["/api/v1/brands/", "/api/v2/workspaces"])
@pytest.mark.parametrize("status", [200, 401, 422])
def test_api_defaults_to_no_store(path, status):
    headers = apply_headers(path, Response(status_code=status))
    assert headers.get("cache-control") == "no-store"


@pytest.mark.parametrize("provider", ["google-ads", "facebook", "tiktok-ads"])
def test_callback_redirect_is_private(provider):
    headers = apply_headers(
        f"/api/v1/{provider}/oauth/callback", RedirectResponse("/settings")
    )
    assert headers["referrer-policy"] == "no-referrer"
    assert headers.get("cache-control") == "no-store"
    assert headers["location"] == "/settings"
    assert "set-cookie" in headers


def test_explicit_cache_policy_is_preserved():
    headers = apply_headers(
        "/api/v1/help/download", Response(headers={"Cache-Control": "no-cache"})
    )
    assert headers["cache-control"] == "no-cache"


@pytest.mark.parametrize("path", ["/health", "/uploads/test-cover.png"])
def test_non_api_cache_behavior_is_unchanged(path):
    assert "cache-control" not in apply_headers(path, Response())
