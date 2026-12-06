"""Bootstrap monorepo Python contract packages onto sys.path for backend processes."""

from pathlib import Path
import sys


def _bootstrap_package_paths() -> None:
    candidates = (
        Path(__file__).resolve().parents[1] / "packages/py",
        Path("/app/packages/py"),
    )
    for candidate in candidates:
        resolved = str(candidate)
        if candidate.exists() and resolved not in sys.path:
            sys.path.append(resolved)


_bootstrap_package_paths()
