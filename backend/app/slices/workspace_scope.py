"""Mandatory workspace scoping helpers for slice queries and writes."""

from __future__ import annotations

from typing import Any


def require_workspace_id(workspace_id: str | None) -> str:
    """Return a validated non-empty workspace ID or fail closed."""
    if not isinstance(workspace_id, str) or not workspace_id.strip():
        raise ValueError("Workspace context required for workspace-scoped operation")
    return workspace_id.strip()


def with_workspace(statement: Any, workspace_id: str | None, *entities: Any) -> Any:
    """Constrain a SQLAlchemy Select/Update/Delete or Query to one workspace_id."""
    resolved = require_workspace_id(workspace_id)
    targets = list(entities)
    if not targets and hasattr(statement, "column_descriptions"):
        targets = [
            desc["entity"]
            for desc in statement.column_descriptions
            if desc.get("entity") is not None
        ]
    if not targets and hasattr(statement, "get_final_froms"):
        targets = list(statement.get_final_froms())
    if not targets and hasattr(statement, "table"):
        targets = [statement.table]
    if not targets:
        raise ValueError("with_workspace requires at least one target table or model")

    scoped = statement
    for target in targets:
        col = getattr(target, "workspace_id", None)
        if col is None and hasattr(target, "c"):
            col = target.c.get("workspace_id")
        if col is None:
            raise ValueError(f"Target {target!r} has no workspace_id column")
        if hasattr(scoped, "where"):
            scoped = scoped.where(col == resolved)
        elif hasattr(scoped, "filter"):
            scoped = scoped.filter(col == resolved)
        else:
            raise TypeError(
                f"Unsupported query object for with_workspace: {type(scoped)!r}"
            )
    return scoped
