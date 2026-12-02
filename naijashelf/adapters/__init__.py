"""Adapter registry — lazy imports so `validate` works without Playwright."""

from __future__ import annotations

from .base import BaseAdapter

_ADAPTERS = {
    "woocommerce": ("woocommerce", "WooCommerceAdapter"),
    "obejor": ("obejor", "ObejorAdapter"),
    "omnimart": ("omnimart", "OmniMartAdapter"),
}


def get_adapter(store_type: str, settings: dict) -> BaseAdapter:
    if store_type not in _ADAPTERS:
        known = ", ".join(sorted(_ADAPTERS))
        raise ValueError(f"Unknown adapter type '{store_type}'. Known: {known}")
    module_name, class_name = _ADAPTERS[store_type]
    import importlib
    module = importlib.import_module(f".{module_name}", __package__)
    return getattr(module, class_name)(settings)


def known_adapters() -> list[str]:
    return sorted(_ADAPTERS)
