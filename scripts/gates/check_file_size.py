"""Ratchet production source files at <= 1,000 lines."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

MAX_LINES = 1000
SCAN_ROOTS = ("backend/app", "frontend/src", "frontend/packages", "packages/py", "packages/ts")
SOURCE_SUFFIXES = {".py", ".js", ".jsx", ".ts", ".tsx"}
DEFAULT_BASELINE = Path(__file__).resolve().parent / "file-size-baseline.json"


def is_production_source(rel: str, path: Path) -> bool:
    if path.suffix not in SOURCE_SUFFIXES:
        return False
    parts = set(Path(rel).parts)
    if parts & {"node_modules", "__pycache__", "__tests__", "tests", "migrations", "alembic", "dist", "build"}:
        return False
    name = path.name
    if name.startswith("test_") or name.endswith(("_test.py", ".test.js", ".test.jsx", ".test.ts", ".test.tsx", ".spec.js", ".spec.jsx", ".spec.ts", ".spec.tsx")):
        return False
    return True


def iter_production_files(root: Path) -> dict[str, int]:
    counts: dict[str, int] = {}
    for scan_dir in SCAN_ROOTS:
        base = root / scan_dir
        if not base.exists():
            continue
        for path in sorted(base.rglob("*")):
            if not path.is_file() or path.is_symlink():
                continue
            rel = path.relative_to(root).as_posix()
            if is_production_source(rel, path):
                counts[rel] = len(path.read_bytes().splitlines())
    return counts


def load_baseline(baseline_path: Path) -> dict[str, dict]:
    data = json.loads(baseline_path.read_text())
    if not isinstance(data, dict):
        raise ValueError("Baseline must be a JSON object")
    return data


def evaluate(root: Path, baseline_path: Path = DEFAULT_BASELINE) -> list[str]:
    baseline = load_baseline(baseline_path)
    counts = iter_production_files(root)
    errors: list[str] = []

    for rel, entry in sorted(baseline.items()):
        allowed = entry.get("max")
        if not isinstance(allowed, int) or allowed <= MAX_LINES:
            errors.append(f"{rel}: invalid baseline max {allowed!r}; must be an integer > {MAX_LINES}")
            continue
        if rel not in counts:
            errors.append(
                f"{rel}: file no longer exists; run 'python3 scripts/gates/check_file_size.py --write' to remove this entry"
            )
            continue
        actual = counts[rel]
        if actual <= MAX_LINES:
            errors.append(
                f"{rel} ({actual} lines): now <= {MAX_LINES} lines; run 'python3 scripts/gates/check_file_size.py --write' to remove this entry"
            )
        elif actual > allowed:
            errors.append(
                f"{rel} ({actual} lines): exceeds allowed max {allowed} by {actual - allowed} lines; extract concepts into focused modules"
            )
        elif actual < allowed:
            errors.append(
                f"{rel} ({actual} lines): shrank below {allowed}; run 'python3 scripts/gates/check_file_size.py --write' to lower max"
            )

    for rel, actual in sorted(counts.items()):
        if actual > MAX_LINES and rel not in baseline:
            errors.append(
                f"{rel} ({actual} lines): new oversized file (> {MAX_LINES} lines); split it into modules <= {MAX_LINES} lines"
            )

    return errors


def ratchet_down(root: Path, baseline_path: Path = DEFAULT_BASELINE) -> None:
    baseline = load_baseline(baseline_path)
    counts = iter_production_files(root)
    updated: dict[str, dict] = {}
    for rel, entry in sorted(baseline.items()):
        actual = counts.get(rel)
        if actual is None or actual <= MAX_LINES:
            continue
        new_entry = dict(entry)
        if actual < entry["max"]:
            new_entry["max"] = actual
        updated[rel] = new_entry
    baseline_path.write_text(json.dumps(updated, indent=2) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--baseline", type=Path, default=DEFAULT_BASELINE)
    parser.add_argument("--write", action="store_true", help="Ratchet max values down or remove entries <= 1000")
    args = parser.parse_args()
    if args.write:
        ratchet_down(args.root, args.baseline)
    errors = evaluate(args.root, args.baseline)
    for err in errors:
        print(f"FAIL [file-size]: {err}")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
