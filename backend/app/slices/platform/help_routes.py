"""Documentation endpoints generated from the running API contract."""

import io
import json
from pathlib import Path
import sys
from typing import Optional
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from fastapi.security import HTTPAuthorizationCredentials

from app.core.config import settings
from app.core.deps import bearer_scheme, get_current_active_user, get_current_user
from app.database import get_db
from app.services.knowledge_hub import knowledge_hub

router = APIRouter()
DOCS = Path(__file__).resolve().parents[2] / "docs"


async def _require_docs_access(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
) -> None:
    if settings.PUBLIC_DOCS_ENABLED:
        return
    db_provider = request.app.dependency_overrides.get(get_db, get_db)
    gen = db_provider()
    db = next(gen)
    try:
        user = await get_current_user(request=request, credentials=credentials, db=db)
        await get_current_active_user(current_user=user)
    finally:
        try:
            next(gen)
        except StopIteration:
            pass


def available_docs():
    return {path.stem: path for path in sorted(DOCS.glob("*.md"))}


@router.get("/knowledge-hub", summary="theLeadRouter Blog & Labs playbooks")
def read_knowledge_hub():
    shim = sys.modules.get("app.api.v1.help")
    hub_fn = getattr(shim, "knowledge_hub", knowledge_hub) if shim is not None else knowledge_hub
    return {"data": hub_fn().snapshot()}


@router.get("/docs", dependencies=[Depends(_require_docs_access)])
def list_docs():
    return {
        "data": [
            {
                "slug": slug,
                "title": path.read_text().splitlines()[0].removeprefix("# "),
                "filename": path.name,
            }
            for slug, path in available_docs().items()
        ]
    }


@router.get("/docs/{slug}", response_class=Response, dependencies=[Depends(_require_docs_access)])
def read_doc(slug: str, download: bool = False):
    path = available_docs().get(slug)
    if path is None:
        raise HTTPException(404, "Guide not found")
    headers = (
        {"Content-Disposition": f'attachment; filename="{path.name}"'}
        if download
        else {}
    )
    return Response(path.read_text(), media_type="text/markdown", headers=headers)


def endpoint_index(schema):
    lines = [
        "# theLeadRouter — Ad Studio API endpoint index",
        "",
        "Generated from this deployment’s OpenAPI contract. See openapi.json for schemas and permissions.",
        "",
        "| Method | Path | Operation |",
        "| --- | --- | --- |",
    ]
    for path, methods in schema["paths"].items():
        for method, operation in methods.items():
            if method in {"get", "post", "put", "patch", "delete", "head", "options"}:
                summary = (
                    operation.get("summary", "").replace("|", "\\|").replace("\n", " ")
                )
                lines.append(f"| {method.upper()} | `{path}` | {summary} |")
    return "\n".join(lines) + "\n"


@router.get("/download", response_class=Response, dependencies=[Depends(_require_docs_access)])
def download_bundle(request: Request):
    schema = request.app.openapi()
    output = io.BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as bundle:
        for path in available_docs().values():
            bundle.writestr(path.name, path.read_text())
        bundle.writestr("openapi.json", json.dumps(schema, indent=2))
        bundle.writestr("endpoint-index.md", endpoint_index(schema))
        bundle.writestr(
            "release.json",
            json.dumps(
                {
                    "application": schema["info"]["title"],
                    "version": schema["info"]["version"],
                }
            ),
        )
    return Response(
        output.getvalue(),
        media_type="application/zip",
        headers={
            "Content-Disposition": 'attachment; filename="theleadrouter-ad-studio-docs.zip"',
            "Cache-Control": "no-cache",
        },
    )
