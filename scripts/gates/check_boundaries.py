"""Enforce package, slice, client-entry, and logic-vs-UI import boundaries."""

from __future__ import annotations

import argparse
import ast
import json
from pathlib import Path
import re

DEFAULT_LOGIC_UI_BASELINE = Path(__file__).resolve().parent / "logic-ui-baseline.json"
JS_IMPORT_RE = re.compile(
    r"""(?:import\s+(?:[^'"]*?\s+from\s+)?|export\s+[^'"]*?\s+from\s+|import\s*\(|require\s*\()\s*['"]([^'"]+)['"]"""
)
SERVER_ONLY_SPECIFIERS = {
    "server-only",
    "fs",
    "path",
    "crypto",
    "child_process",
    "net",
    "tls",
    "os",
}


def iter_files(base: Path, suffixes: set[str]) -> list[Path]:
    if not base.exists():
        return []
    return [
        p
        for p in sorted(base.rglob("*"))
        if p.is_file()
        and not p.is_symlink()
        and p.suffix in suffixes
        and "node_modules" not in p.parts
        and "__pycache__" not in p.parts
    ]


def is_test_file(path: Path) -> bool:
    name = path.name
    return (
        "__tests__" in path.parts
        or "tests" in path.parts
        or name.startswith("test_")
        or name.endswith(
            (
                "_test.py",
                ".test.js",
                ".test.jsx",
                ".test.ts",
                ".test.tsx",
                ".spec.js",
                ".spec.jsx",
                ".spec.ts",
                ".spec.tsx",
            )
        )
    )


def py_imports(path: Path) -> list[tuple[str, list[str]]]:
    tree = ast.parse(path.read_text(), filename=str(path))
    found: list[tuple[str, list[str]]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.append((alias.name, []))
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0 and node.module:
                found.append((node.module, [a.name for a in node.names]))
    return found


def js_imports(path: Path) -> list[str]:
    return JS_IMPORT_RE.findall(path.read_text(errors="ignore"))


def slice_dirs(base: Path) -> set[str]:
    if not base.exists():
        return set()
    return {p.name for p in base.iterdir() if p.is_dir() and not p.name.startswith((".", "_"))}


def evaluate(root: Path, logic_ui_baseline_path: Path = DEFAULT_LOGIC_UI_BASELINE) -> list[str]:
    known_logic_ui = set(json.loads(logic_ui_baseline_path.read_text()))
    seen_logic_ui: set[str] = set()
    errors: list[str] = []

    py_slices = slice_dirs(root / "backend/app/slices")
    fe_slices = slice_dirs(root / "frontend/src/features")

    # 1. Python packages under packages/py/
    for path in iter_files(root / "packages/py", {".py"}):
        rel = path.relative_to(root).as_posix()
        for mod, _ in py_imports(path):
            if mod == "app" or mod.startswith("app.") or mod == "backend" or mod.startswith("backend."):
                errors.append(f"{rel}: package may not import app code ({mod})")

    # 2. Backend Python slice and logic->UI checks
    for path in iter_files(root / "backend/app", {".py"}):
        rel = path.relative_to(root).as_posix()
        parts = Path(rel).parts
        caller_slice = parts[3] if len(parts) > 4 and parts[:3] == ("backend", "app", "slices") else None

        for mod, names in py_imports(path):
            for s in py_slices:
                if caller_slice == s:
                    continue
                if mod.startswith(f"app.slices.{s}."):
                    errors.append(
                        f"{rel}: slice internal import ({mod}); import only from app.slices.{s}"
                    )
                elif mod == f"app.slices.{s}":
                    for name in names:
                        if (root / "backend/app/slices" / s / f"{name}.py").exists():
                            errors.append(
                                f"{rel}: slice internal import (app.slices.{s}.{name}); export symbols from app.slices.{s}/__init__.py instead"
                            )

            is_service_layer = (
                rel.startswith("backend/app/services/")
                or (caller_slice is not None and path.name == "service.py")
            )
            if is_service_layer and not is_test_file(path) and (mod == "app.api" or mod.startswith("app.api.")):
                edge = f"{rel} -> {mod}"
                seen_logic_ui.add(edge)
                if edge not in known_logic_ui:
                    errors.append(
                        f"{rel}: logic layer may not import UI/route layer ({mod}); extract shared primitives to core or a package"
                    )

    # 3. TypeScript/JS packages under packages/ts/ and frontend/packages/
    for pkg_base_rel in ("packages/ts", "frontend/packages"):
        for path in iter_files(root / pkg_base_rel, {".js", ".jsx", ".ts", ".tsx"}):
            rel = path.relative_to(root).as_posix()
            parts = Path(rel).parts
            pkg_root = (
                (root / pkg_base_rel / parts[2]).resolve()
                if len(parts) > 3
                else (root / pkg_base_rel).resolve()
            )
            for spec in js_imports(path):
                if (
                    spec == "@"
                    or spec.startswith("@/")
                    or spec.startswith("src/")
                    or "frontend/" in spec
                    or "backend/" in spec
                ):
                    errors.append(f"{rel}: package may not import app code ({spec})")
                elif spec.startswith("."):
                    resolved = (path.parent / spec).resolve()
                    if resolved != pkg_root and pkg_root not in resolved.parents:
                        errors.append(f"{rel}: package may not import app code ({spec})")

    # 4. Frontend slices, client.ts purity, and logic->UI checks
    for path in iter_files(root / "frontend/src", {".js", ".jsx", ".ts", ".tsx"}):
        rel = path.relative_to(root).as_posix()
        parts = Path(rel).parts
        caller_slice = parts[3] if len(parts) > 4 and parts[:3] == ("frontend", "src", "features") else None

        is_client_entry = (
            caller_slice is not None
            and len(parts) == 5
            and path.stem == "client"
        )
        for spec in js_imports(path):
            if is_client_entry and (spec.startswith("node:") or spec in SERVER_ONLY_SPECIFIERS):
                errors.append(f"{rel}: client entry may not import server-only module ({spec})")

            # Check frontend slice front-door rule
            matched_slice = None
            subpath = None
            m = re.match(r"^(?:@/|(?:\.\./)+)features/([^/]+)(?:/(.*))?$", spec)
            if m and m.group(1) in fe_slices:
                matched_slice, subpath = m.group(1), m.group(2)
            if matched_slice and matched_slice != caller_slice:
                normalized = re.sub(r"\.(?:js|jsx|ts|tsx)$", "", subpath or "")
                if normalized not in {"", "index", "client"}:
                    errors.append(
                        f"{rel}: slice internal import ({spec}); import only features/{matched_slice} or features/{matched_slice}/client"
                    )

            # Check frontend logic -> UI rule
            is_fe_logic = rel.startswith(("frontend/src/lib/", "frontend/src/utils/", "frontend/src/context/"))
            if is_fe_logic and not is_test_file(path):
                hits_ui = bool(
                    re.match(r"^(?:@/|(?:\.\./)+)(?:pages|components)(?:/|$)", spec)
                )
                if hits_ui:
                    edge = f"{rel} -> {spec}"
                    seen_logic_ui.add(edge)
                    if edge not in known_logic_ui:
                        errors.append(
                            f"{rel}: logic layer may not import UI/route layer ({spec}); move shared primitive to @adstudio/ui or slice"
                        )

    for stale in sorted(known_logic_ui - seen_logic_ui):
        errors.append(
            f"logic-ui-baseline.json: stale entry '{stale}' is no longer present; remove it so the baseline ratchets down"
        )

    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--baseline", type=Path, default=DEFAULT_LOGIC_UI_BASELINE)
    args = parser.parse_args()
    errors = evaluate(args.root, args.baseline)
    for err in errors:
        print(f"FAIL [boundaries]: {err}")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
