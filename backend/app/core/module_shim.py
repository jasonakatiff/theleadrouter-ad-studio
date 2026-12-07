"""Attribute-forwarding compatibility shim safe across pytest 9.2+ monkeypatch and unittest.mock."""

from __future__ import annotations

import sys
from types import ModuleType
from typing import Any


def install_module_shim(
    module_name: str,
    module_doc: str | None,
    target: ModuleType,
    overrides: dict[str, Any] | None = None,
) -> ModuleType:
    existing = sys.modules.get(module_name)
    pinned = dict(overrides or {})
    originals = {
        key: value
        for key, value in target.__dict__.items()
        if not key.startswith("__") and key not in pinned
    }

    class _ShimModule(ModuleType):
        def __getattr__(self, name: str) -> Any:
            return getattr(target, name)

        def __setattr__(self, name: str, value: Any) -> None:
            super().__setattr__(name, value)
            if not name.startswith("__") and name not in pinned:
                setattr(target, name, value)

        def __delattr__(self, name: str) -> None:
            if name in pinned:
                super().__setattr__(name, pinned[name])
                return
            if name in originals:
                restored = originals[name]
                super().__setattr__(name, restored)
                setattr(target, name, restored)
                return
            if name in self.__dict__:
                super().__delattr__(name)
            if hasattr(target, name):
                delattr(target, name)

    shim = _ShimModule(module_name, module_doc)
    if existing is not None:
        for meta in ("__file__", "__package__", "__spec__", "__loader__", "__path__"):
            if meta in existing.__dict__:
                shim.__dict__[meta] = existing.__dict__[meta]
    shim.__dict__.update(originals)
    shim.__dict__.update(pinned)
    sys.modules[module_name] = shim
    return shim
