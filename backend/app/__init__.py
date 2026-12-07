"""Backend application root with monorepo Python package path bootstrap."""

from pathlib import Path
import sys

for _pkg_path in (
    Path(__file__).resolve().parents[2] / "packages/py",
    Path("/opt/adstudio/py"),
):
    if _pkg_path.exists() and str(_pkg_path) not in sys.path:
        sys.path.append(str(_pkg_path))
