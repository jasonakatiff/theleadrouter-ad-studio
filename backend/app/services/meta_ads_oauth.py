"""Meta OAuth helpers for Ads Studio's per-user Marketing API connection."""
from urllib.parse import urlencode

import httpx

from app.delivery.config import GRAPH_VERSION

META_API_VERSION = GRAPH_VERSION
META_AUTH_URL = f"https://www.facebook.com/{META_API_VERSION}/dialog/oauth"
META_GRAPH_URL = f"https://graph.facebook.com/{META_API_VERSION}"
META_SCOPES = [
    "ads_read",
    "ads_management",
    "business_management",
    "pages_show_list",
    "pages_read_engagement",
]


class MetaOAuthError(Exception):
    pass


def build_oauth_url(client_id: str, redirect_uri: str, state: str) -> str:
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "state": state,
        "scope": ",".join(META_SCOPES),
        "response_type": "code",
    }
    return f"{META_AUTH_URL}?{urlencode(params)}"


async def exchange_code(code: str, client_id: str, client_secret: str, redirect_uri: str) -> dict:
    params = {
        "client_id": client_id,
        "client_secret": client_secret,
        "redirect_uri": redirect_uri,
        "code": code,
    }
    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.get(f"{META_GRAPH_URL}/oauth/access_token", params=params)
        data = _token_response(response)
        response = await client.get(
            f"{META_GRAPH_URL}/oauth/access_token",
            params={
                "grant_type": "fb_exchange_token",
                "client_id": client_id,
                "client_secret": client_secret,
                "fb_exchange_token": data["access_token"],
            },
        )
        return _token_response(response)


def _token_response(response: httpx.Response) -> dict:
    data = response.json()
    if response.status_code != 200 or data.get("error") or not data.get("access_token"):
        error = data.get("error", {})
        raise MetaOAuthError(error.get("message") or f"Meta token exchange failed (HTTP {response.status_code}).")
    return data


MAX_AD_ACCOUNT_PAGES = 25


async def list_ad_accounts(access_token: str) -> list[dict]:
    headers = {"Authorization": f"Bearer {access_token}"}
    params = {
        "fields": "id,name,account_id,account_status,currency,timezone_name",
        "limit": 200,
    }
    accounts: list[dict] = []
    seen_cursors: set[str] = set()
    after = None
    async with httpx.AsyncClient(timeout=30) as client:
        for _ in range(MAX_AD_ACCOUNT_PAGES):
            page_params = {**params, **({"after": after} if after else {})}
            response = await client.get(
                f"{META_GRAPH_URL}/me/adaccounts",
                params=page_params,
                headers=headers,
            )
            data = response.json()
            if response.status_code != 200 or data.get("error"):
                error = data.get("error", {})
                raise MetaOAuthError(
                    error.get("message")
                    or f"Failed to list Meta ad accounts (HTTP {response.status_code})."
                )
            accounts.extend(data.get("data", []))
            paging = data.get("paging") or {}
            next_cursor = (paging.get("cursors") or {}).get("after") if paging.get("next") else None
            if not next_cursor or next_cursor in seen_cursors:
                break
            seen_cursors.add(next_cursor)
            after = next_cursor
    return accounts