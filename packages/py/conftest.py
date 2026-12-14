"""Ensure monorepo Python contract packages are importable during test collection."""

from pathlib import Path
import sys

_PACKAGES_PY = str(Path(__file__).resolve().parent)
if _PACKAGES_PY not in sys.path:
    sys.path.insert(0, _PACKAGES_PY)
