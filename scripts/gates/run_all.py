"""Run all Ad Studio monorepo engineering and public-hygiene gates."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT_DEFAULT = Path(__file__).resolve().parents[2]
if str(ROOT_DEFAULT) not in sys.path:
    sys.path.insert(0, str(ROOT_DEFAULT))

from scripts import check_public_hygiene
from scripts.gates import (
    check_boundaries,
    check_changelog,
    check_file_size,
    check_table_isolation,
    check_test_integrity,
    verify_pure_move,
)


def run_checks(root: Path) -> dict:
    checks = {
        "public_hygiene": [
            f"{item['path']}:{item['line']} ({item['rule']})"
            for item in check_public_hygiene.scan(root)["findings"]
        ],
        "file_size": check_file_size.evaluate(root),
        "boundaries": check_boundaries.evaluate(root),
        "table_isolation": check_table_isolation.evaluate(root),
        "test_integrity": check_test_integrity.evaluate(root),
        "pure_move": verify_pure_move.evaluate_git(root),
        "changelog": check_changelog.evaluate(root),
    }
    failures = [
        f"[{gate}] {msg}"
        for gate, errs in checks.items()
        for msg in errs
    ]
    return {"passed": len(failures) == 0, "checks": checks, "failures": failures}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT_DEFAULT)
    args = parser.parse_args()
    report = run_checks(args.root)
    if report["failures"]:
        for line in report["failures"]:
            print(f"FAIL {line}")
        return 1
    print(
        f"PASS: all {len(report['checks'])} engineering gates succeeded with 0 violations."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
