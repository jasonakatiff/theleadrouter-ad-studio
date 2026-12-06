"""Freeze CHANGELOG.md and validate conflict-free changelog.d/ fragments."""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import re

DEFAULT_DIGEST = Path(__file__).resolve().parent / "changelog-archive.sha256"
FRAGMENT_NAME_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})-[a-z0-9][a-z0-9-]*\.md$")
PLAN_OR_ISSUE_RE = re.compile(r"^(?:Plan:\s*(\S+)|Issue:\s*#\d+)\s*$", re.M)
TESTS_LINE_RE = re.compile(r"^Tests:\s*\d+\s+passing,\s*\d+\s+failing\b", re.M)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def evaluate(root: Path, digest_path: Path = DEFAULT_DIGEST) -> list[str]:
    errors: list[str] = []
    archive = root / "CHANGELOG.md"
    if not archive.exists():
        errors.append("CHANGELOG.md archive is missing")
    else:
        expected = digest_path.read_text().strip()
        actual = sha256_file(archive)
        if actual != expected:
            errors.append(
                "CHANGELOG.md is frozen to prevent merge conflicts; add a new file in changelog.d/<YYYY-MM-DD>-<slug>.md instead"
            )

    frag_dir = root / "changelog.d"
    if not frag_dir.exists():
        errors.append("changelog.d/ directory is missing")
        return errors

    for path in sorted(frag_dir.glob("*.md")):
        if path.name == "README.md":
            continue
        m = FRAGMENT_NAME_RE.match(path.name)
        if not m:
            errors.append(
                f"changelog.d/{path.name}: filename must match <YYYY-MM-DD>-<kebab-slug>.md"
            )
            continue
        date_prefix = m.group(1)
        text = path.read_text()
        if f"## [{date_prefix}]" not in text:
            errors.append(
                f"changelog.d/{path.name}: missing required heading '## [{date_prefix}]'"
            )
        ref_match = PLAN_OR_ISSUE_RE.search(text)
        if not ref_match:
            errors.append(
                f"changelog.d/{path.name}: missing 'Plan: docs/plans/<slug>.md' or 'Issue: #<number>' line"
            )
        elif ref_match.group(1) and not (root / ref_match.group(1)).exists():
            errors.append(
                f"changelog.d/{path.name}: linked plan '{ref_match.group(1)}' does not exist"
            )
        if not TESTS_LINE_RE.search(text):
            errors.append(
                f"changelog.d/{path.name}: missing 'Tests: X passing, Y failing' verification summary"
            )

    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--digest", type=Path, default=DEFAULT_DIGEST)
    args = parser.parse_args()
    errors = evaluate(args.root, args.digest)
    for err in errors:
        print(f"FAIL [changelog]: {err}")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
