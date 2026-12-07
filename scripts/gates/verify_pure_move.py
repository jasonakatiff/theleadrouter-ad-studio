"""Verify Strangler pure-move PR maps (.moves/*.json) preserve behavior and forwarding shims."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import tempfile

FORWARDER_MARKERS = ("# @moved-to ", "// @moved-to ")


def _apply_rewrites(text: str, rewrites: dict[str, str]) -> str:
    out = text
    for src, dst in rewrites.items():
        out = out.replace(src, dst)
    return out


def evaluate_trees(base_root: Path, head_root: Path) -> list[str]:
    moves_dir = head_root / ".moves"
    if not moves_dir.exists():
        return []
    errors: list[str] = []

    for map_file in sorted(moves_dir.glob("*.json")):
        spec = json.loads(map_file.read_text())
        for entry in spec.get("moves", []):
            src_rel = entry["from"]
            dst_rel = entry["to"]
            rewrites = entry.get("import_rewrites", {})

            base_src = base_root / src_rel
            head_src = head_root / src_rel
            head_dst = head_root / dst_rel

            if not base_src.exists():
                errors.append(f"{map_file.name}: source '{src_rel}' did not exist in base tree")
                continue
            if not head_dst.exists():
                errors.append(f"{map_file.name}: destination '{dst_rel}' missing in head tree")
                continue
            if not head_src.exists():
                errors.append(
                    f"{map_file.name}: old path '{src_rel}' must remain as a forwarding shim until callers migrate"
                )
            else:
                shim_text = head_src.read_text()
                if not any(f"{marker}{dst_rel}" in shim_text for marker in FORWARDER_MARKERS):
                    errors.append(
                        f"{map_file.name}: old path '{src_rel}' lacks required '@moved-to {dst_rel}' forwarding shim header"
                    )

            expected = _apply_rewrites(base_src.read_text(), rewrites)
            actual = head_dst.read_text()
            if expected != actual:
                errors.append(
                    f"{map_file.name}: moved file '{dst_rel}' differs beyond mapped imports from '{src_rel}'; keep move commits pure"
                )

    return errors


def evaluate_git(root: Path, base_ref: str = "origin/main") -> list[str]:
    moves_dir = root / ".moves"
    if not moves_dir.exists() or not list(moves_dir.glob("*.json")):
        return []
    # Only evaluate maps added or modified since base_ref
    changed = subprocess.check_output(
        ["git", "diff", "--name-only", f"{base_ref}...HEAD", "--", ".moves/"],
        cwd=root,
        text=True,
    ).splitlines()
    if not changed:
        return []

    merge_base = subprocess.check_output(
        ["git", "merge-base", base_ref, "HEAD"], cwd=root, text=True
    ).strip()

    with tempfile.TemporaryDirectory() as tmp:
        base_dir = Path(tmp)
        for map_rel in changed:
            map_path = root / map_rel
            if not map_path.exists():
                continue
            spec = json.loads(map_path.read_text())
            for entry in spec.get("moves", []):
                src_rel = entry["from"]
                try:
                    content = subprocess.check_output(
                        ["git", "show", f"{merge_base}:{src_rel}"], cwd=root
                    )
                except subprocess.CalledProcessError:
                    continue
                out_file = base_dir / src_rel
                out_file.parent.mkdir(parents=True, exist_ok=True)
                out_file.write_bytes(content)
        return evaluate_trees(base_dir, root)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--base", default="origin/main")
    args = parser.parse_args()
    errors = evaluate_git(args.root, args.base)
    for err in errors:
        print(f"FAIL [pure-move]: {err}")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
