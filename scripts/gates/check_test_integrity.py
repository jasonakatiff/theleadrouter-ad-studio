"""Block focused (.only) tests, un-ticketed test skips, and orphaned test files."""

from __future__ import annotations

import argparse
import ast
import json
from pathlib import Path
import re

DEFAULT_SKIP_BASELINE = Path(__file__).resolve().parent / "test-skip-baseline.json"
SKIP_REASON_RE = re.compile(r"skip-reason:\s*#\d+")
JS_ONLY_RE = re.compile(r"\b(?:it|test|describe)\.only\s*\(|\b(?:fit|fdescribe)\s*\(")
JS_SKIP_RE = re.compile(r"\b(?:it|test|describe)\.skip\s*\(|\b(?:it|test)\.todo\s*\(")
TEST_SUFFIXES = (".test.js", ".test.jsx", ".test.ts", ".test.tsx", ".spec.js", ".spec.jsx", ".spec.ts", ".spec.tsx")


def is_candidate_test_file(rel: str, path: Path) -> bool:
    if "node_modules" in path.parts or "__pycache__" in path.parts:
        return False
    name = path.name
    if path.suffix == ".py":
        return name.startswith("test_") or name.endswith("_test.py")
    return name.endswith(TEST_SUFFIXES) or rel.startswith("frontend/tests/fixtures/") and path.suffix in {".js", ".ts"}


def is_registered_test_path(rel: str, path: Path) -> bool:
    if path.suffix == ".py":
        return (
            rel.startswith("backend/tests/")
            or (rel.startswith("backend/app/slices/") and "/tests/" in rel)
            or (rel.startswith("packages/py/") and "/tests/" in rel)
            or (rel.startswith("tests/") and "/" not in rel[len("tests/"):])
        )
    if path.name.endswith(TEST_SUFFIXES):
        return (
            rel.startswith("frontend/src/")
            or rel.startswith("frontend/packages/")
            or rel.startswith("frontend/tests/")
            or rel.startswith("tests/unit/")
            or rel.startswith("packages/ts/")
        )
    return True


def _has_skip_reason(lines: list[str], line_no: int) -> bool:
    start = max(0, line_no - 2)
    end = min(len(lines), line_no + 1)
    return any(SKIP_REASON_RE.search(lines[idx]) for idx in range(start, end))


def _py_untracked_skips(path: Path) -> list[int]:
    source = path.read_text()
    lines = source.splitlines()
    tree = ast.parse(source, filename=str(path))
    untracked: list[int] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            for dec in node.decorator_list:
                dec_src = ast.unparse(dec)
                if "mark.skip" in dec_src or "unittest.skip" in dec_src or dec_src.startswith("skip("):
                    if not _has_skip_reason(lines, dec.lineno):
                        untracked.append(dec.lineno)
    return untracked


def _js_violations(path: Path) -> tuple[list[int], list[int]]:
    lines = path.read_text(errors="ignore").splitlines()
    only_lines: list[int] = []
    untracked_skips: list[int] = []
    for idx, line in enumerate(lines, start=1):
        stripped = line.strip()
        if stripped.startswith("//"):
            continue
        if JS_ONLY_RE.search(line):
            only_lines.append(idx)
        if JS_SKIP_RE.search(line) and not _has_skip_reason(lines, idx):
            untracked_skips.append(idx)
    return only_lines, untracked_skips


def load_skip_baseline(baseline_path: Path) -> dict[str, int]:
    raw = json.loads(baseline_path.read_text())
    if isinstance(raw, list):
        return {}
    if not isinstance(raw, dict):
        raise ValueError("Skip baseline must be a JSON object mapping file -> count")
    return {str(k): int(v) for k, v in raw.items()}


def evaluate(root: Path, skip_baseline_path: Path = DEFAULT_SKIP_BASELINE) -> list[str]:
    baseline = load_skip_baseline(skip_baseline_path)
    errors: list[str] = []
    actual_untracked: dict[str, int] = {}

    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        if "node_modules" in path.parts or "__pycache__" in path.parts or ".git" in path.parts:
            continue
        rel = path.relative_to(root).as_posix()
        if not is_candidate_test_file(rel, path):
            continue

        if not is_registered_test_path(rel, path):
            errors.append(
                f"{rel}: orphaned test file is not matched by any registered pytest, unittest, Vitest, or browser runner"
            )

        if path.suffix == ".py":
            skips = _py_untracked_skips(path)
            if skips:
                actual_untracked[rel] = len(skips)
        elif path.suffix in {".js", ".jsx", ".ts", ".tsx"}:
            only_lines, skips = _js_violations(path)
            for line_no in only_lines:
                errors.append(f"{rel}:{line_no}: focused test (.only/fit/fdescribe) is forbidden")
            if skips:
                actual_untracked[rel] = len(skips)

    for rel, count in sorted(actual_untracked.items()):
        allowed = baseline.get(rel, 0)
        if count > allowed:
            errors.append(
                f"{rel}: {count} untracked skip(s) (allowed baseline: {allowed}); add 'skip-reason: #<issue>' on the line above"
            )

    for rel, allowed in sorted(baseline.items()):
        actual = actual_untracked.get(rel, 0)
        if actual < allowed:
            errors.append(
                f"test-skip-baseline.json: '{rel}' shrank from {allowed} to {actual} skip(s); lower or remove its baseline entry"
            )

    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--baseline", type=Path, default=DEFAULT_SKIP_BASELINE)
    args = parser.parse_args()
    errors = evaluate(args.root, args.baseline)
    for err in errors:
        print(f"FAIL [test-integrity]: {err}")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
