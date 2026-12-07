"""Enforce 69-table slice ownership, cross-slice ForeignKey ban, PostgreSQL RLS, and with_workspace scoping."""

from __future__ import annotations

import argparse
import ast
import json
from pathlib import Path

DEFAULT_OWNERSHIP = Path(__file__).resolve().parent / "slice-table-ownership.json"
DEFAULT_FK_BASELINE = Path(__file__).resolve().parent / "table-isolation-baseline.json"
DEFAULT_RLS_PENDING = Path(__file__).resolve().parent / "rls-pending-baseline.json"
QUERY_CALLS = {"select", "update", "delete", "query"}


def _str_literal(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def load_rls_enforced_tables(root: Path) -> set[str]:
    rls_file = root / "backend/app/slices/rls.py"
    if not rls_file.exists():
        return set()
    tree = ast.parse(rls_file.read_text(), filename=str(rls_file))
    for node in tree.body:
        value = None
        if isinstance(node, ast.Assign):
            if any(isinstance(t, ast.Name) and t.id == "RLS_ENFORCED_TABLES" for t in node.targets):
                value = node.value
        elif isinstance(node, ast.AnnAssign):
            if isinstance(node.target, ast.Name) and node.target.id == "RLS_ENFORCED_TABLES":
                value = node.value
        if isinstance(value, (ast.Tuple, ast.List, ast.Set)):
            return {lit for elt in value.elts if (lit := _str_literal(elt))}
    return set()


def extract_tables_and_fks(path: Path) -> tuple[dict[str, str], list[tuple[str, str]]]:
    """Return ({class_or_var_name: table_name}, [(source_table, target_table)])."""
    tree = ast.parse(path.read_text(), filename=str(path))
    model_tables: dict[str, str] = {}
    fks: list[tuple[str, str]] = []

    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            table_name = None
            for stmt in node.body:
                if isinstance(stmt, ast.Assign):
                    for target in stmt.targets:
                        if isinstance(target, ast.Name) and target.id == "__tablename__":
                            table_name = _str_literal(stmt.value)
            if not table_name:
                continue
            model_tables[node.name] = table_name
            for sub in ast.walk(node):
                if isinstance(sub, ast.Call):
                    fn = sub.func.id if isinstance(sub.func, ast.Name) else (sub.func.attr if isinstance(sub.func, ast.Attribute) else None)
                    if fn == "ForeignKey" and sub.args:
                        ref = _str_literal(sub.args[0])
                        if ref and "." in ref:
                            fks.append((table_name, ref.split(".", 1)[0]))
                    elif fn == "ForeignKeyConstraint" and len(sub.args) >= 2 and isinstance(sub.args[1], (ast.List, ast.Tuple)):
                        targets = {
                            lit.split(".", 1)[0]
                            for elt in sub.args[1].elts
                            if (lit := _str_literal(elt)) and "." in lit
                        }
                        for tgt in sorted(targets):
                            fks.append((table_name, tgt))
        elif isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
            fn = node.value.func.id if isinstance(node.value.func, ast.Name) else None
            if fn == "Table" and node.value.args:
                table_name = _str_literal(node.value.args[0])
                if table_name:
                    for target in node.targets:
                        if isinstance(target, ast.Name):
                            model_tables[target.id] = table_name
                    for sub in ast.walk(node.value):
                        if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name) and sub.func.id == "ForeignKey" and sub.args:
                            ref = _str_literal(sub.args[0])
                            if ref and "." in ref:
                                fks.append((table_name, ref.split(".", 1)[0]))

    return model_tables, fks


def _collect_scoped_calls(tree: ast.AST) -> set[int]:
    """Return AST node ids of query calls wrapped inside with_workspace(...)."""
    wrapped: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            fn = node.func.id if isinstance(node.func, ast.Name) else (node.func.attr if isinstance(node.func, ast.Attribute) else None)
            if fn == "with_workspace" and node.args:
                for sub in ast.walk(node.args[0]):
                    if isinstance(sub, ast.Call):
                        wrapped.add(id(sub))
    return wrapped


def evaluate(
    root: Path,
    ownership_path: Path = DEFAULT_OWNERSHIP,
    fk_baseline_path: Path = DEFAULT_FK_BASELINE,
    rls_pending_path: Path = DEFAULT_RLS_PENDING,
    rls_enforced_tables: set[str] | None = None,
) -> list[str]:
    spec = json.loads(ownership_path.read_text())
    root_identity = set(spec.get("root_identity_tables", []))
    global_tables = set(spec.get("global_tables", []))
    slices_map: dict[str, list[str]] = spec.get("slices", {})

    errors: list[str] = []
    table_owner: dict[str, str] = {}
    for slice_name, tables in slices_map.items():
        for t in tables:
            if t in table_owner:
                errors.append(
                    f"slice-table-ownership.json: table '{t}' assigned to both '{table_owner[t]}' and '{slice_name}'"
                )
            table_owner[t] = slice_name

    known_fks = set(json.loads(fk_baseline_path.read_text()))
    rls_pending = set(json.loads(rls_pending_path.read_text())) if rls_pending_path.exists() else set()
    rls_enforced = load_rls_enforced_tables(root) if rls_enforced_tables is None else set(rls_enforced_tables)

    seen_cross_fks: set[str] = set()
    discovered_tables: dict[str, str] = {}
    slice_defined_tables: set[str] = set()
    slice_workspace_models: dict[str, set[str]] = {}

    app_dir = root / "backend/app"
    if not app_dir.exists():
        return errors

    for path in sorted(app_dir.rglob("*.py")):
        if "__pycache__" in path.parts or "tests" in path.parts:
            continue
        rel = path.relative_to(root).as_posix()
        model_tables, fks = extract_tables_and_fks(path)
        for tbl_name in model_tables.values():
            discovered_tables[tbl_name] = rel

        parts = Path(rel).parts
        if len(parts) > 4 and parts[:3] == ("backend", "app", "slices"):
            s_name = parts[3]
            ws_models = slice_workspace_models.setdefault(s_name, set())
            for cls_name, tbl_name in model_tables.items():
                slice_defined_tables.add(tbl_name)
                if tbl_name not in global_tables:
                    ws_models.add(cls_name)
                if table_owner.get(tbl_name) not in {None, s_name}:
                    errors.append(
                        f"{rel}: table '{tbl_name}' belongs to slice '{table_owner[tbl_name]}', not '{s_name}'"
                    )

        for cls_name, tbl_name in model_tables.items():
            if tbl_name not in table_owner:
                errors.append(
                    f"{rel}: table '{tbl_name}' ({cls_name}) has no owner in slice-table-ownership.json"
                )

        for src_tbl, dst_tbl in fks:
            src_slice = table_owner.get(src_tbl)
            dst_slice = table_owner.get(dst_tbl)
            if dst_tbl in root_identity or src_slice is None or dst_slice is None or src_slice == dst_slice:
                continue
            edge = f"{rel}:{src_tbl}->{dst_tbl}"
            seen_cross_fks.add(edge)
            if edge not in known_fks:
                errors.append(
                    f"{rel}: cross-slice ForeignKey ({src_tbl} [{src_slice}] -> {dst_tbl} [{dst_slice}]); store UUID + snapshot and validate via slice service"
                )

    for missing in sorted(set(table_owner) - set(discovered_tables)):
        errors.append(
            f"slice-table-ownership.json: declared table '{missing}' not found in backend/app models"
        )

    for stale in sorted(known_fks - seen_cross_fks):
        errors.append(
            f"table-isolation-baseline.json: stale ForeignKey entry '{stale}'; remove it so the baseline ratchets down"
        )

    # Enforce PostgreSQL Row-Level Security registration on all workspace-scoped tables
    workspace_tables = set(table_owner) - global_tables
    for tbl in sorted(workspace_tables & set(discovered_tables)):
        rel = discovered_tables[tbl]
        if tbl in slice_defined_tables:
            if tbl not in rls_enforced:
                errors.append(
                    f"{rel}: slice table '{tbl}' is missing PostgreSQL RLS registration in RLS_ENFORCED_TABLES (app.slices.rls)"
                )
            if tbl in rls_pending:
                errors.append(
                    f"rls-pending-baseline.json: slice table '{tbl}' cannot stay in pending baseline; register it in RLS_ENFORCED_TABLES"
                )
        elif tbl not in rls_enforced and tbl not in rls_pending:
            errors.append(
                f"{rel}: workspace table '{tbl}' is missing PostgreSQL RLS registration in RLS_ENFORCED_TABLES"
            )

    for stale_rls in sorted(rls_pending - (workspace_tables - rls_enforced - slice_defined_tables)):
        errors.append(
            f"rls-pending-baseline.json: stale or migrated entry '{stale_rls}'; remove it so the baseline ratchets down"
        )

    # Enforce with_workspace(...) on queries inside backend/app/slices/<slice>/
    slices_dir = app_dir / "slices"
    if slices_dir.exists():
        for path in sorted(slices_dir.rglob("*.py")):
            if "__pycache__" in path.parts or "tests" in path.parts or path.name.startswith("test_"):
                continue
            rel = path.relative_to(root).as_posix()
            parts = Path(rel).parts
            if len(parts) <= 4:
                continue
            s_name = parts[3]
            ws_models = slice_workspace_models.get(s_name, set())
            if not ws_models:
                continue
            tree = ast.parse(path.read_text(), filename=str(path))
            wrapped = _collect_scoped_calls(tree)
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and id(node) not in wrapped:
                    fn = node.func.id if isinstance(node.func, ast.Name) else (node.func.attr if isinstance(node.func, ast.Attribute) else None)
                    if fn in QUERY_CALLS and node.args and isinstance(node.args[0], ast.Name) and node.args[0].id in ws_models:
                        errors.append(
                            f"{rel}:{node.lineno}: unscoped query on workspace table ({node.args[0].id}); wrap statement in with_workspace(...)"
                        )

    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--ownership", type=Path, default=DEFAULT_OWNERSHIP)
    parser.add_argument("--baseline", type=Path, default=DEFAULT_FK_BASELINE)
    parser.add_argument("--rls-pending", type=Path, default=DEFAULT_RLS_PENDING)
    args = parser.parse_args()
    errors = evaluate(args.root, args.ownership, args.baseline, args.rls_pending)
    for err in errors:
        print(f"FAIL [table-isolation]: {err}")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
