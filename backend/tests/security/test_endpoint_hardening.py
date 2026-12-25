"""Security regression tests for docs gating, release metadata, and proxy host parsing."""

import io
import json
from zipfile import ZipFile

from app.api.v1 import help as help_api
from app.main import parse_trusted_proxies


def test_parse_trusted_proxies_supports_wildcard_and_csv():
    assert parse_trusted_proxies("*") == ["*"]
    assert parse_trusted_proxies("") == ["*"]
    assert parse_trusted_proxies("10.0.0.1, 10.0.0.2 ,") == ["10.0.0.1", "10.0.0.2"]


def test_help_download_does_not_leak_commit_sha(client, monkeypatch):
    monkeypatch.setenv("RAILWAY_GIT_COMMIT_SHA", "deadbeef1234567890")
    response = client.get("/api/v1/help/download")
    assert response.status_code == 200
    with ZipFile(io.BytesIO(response.content)) as bundle:
        release = json.loads(bundle.read("release.json"))
    assert "commit" not in release
    assert "deadbeef1234567890" not in json.dumps(release)


def test_help_endpoints_require_auth_when_public_docs_disabled(client, auth_headers, monkeypatch):
    monkeypatch.setattr(help_api.settings, "PUBLIC_DOCS_ENABLED", False)

    assert client.get("/api/v1/help/docs").status_code == 401
    assert client.get("/api/v1/help/download").status_code == 401

    authed_docs = client.get("/api/v1/help/docs", headers=auth_headers)
    assert authed_docs.status_code == 200
    slug = authed_docs.json()["data"][0]["slug"]

    assert client.get(f"/api/v1/help/docs/{slug}").status_code == 401
    assert client.get(f"/api/v1/help/docs/{slug}", headers=auth_headers).status_code == 200
    assert client.get("/api/v1/help/download", headers=auth_headers).status_code == 200
