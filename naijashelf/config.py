"""Configuration: stores.yaml + .env, with ${VAR} secret expansion.

Secrets are never written into stores.yaml — they live in environment
variables (or a local .env file, which is git-ignored) and are referenced
as ${VAR_NAME} in the YAML.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

_VAR_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


def load_dotenv(path: str | Path = ".env") -> None:
    """Tiny .env loader (KEY=VALUE lines, # comments). Never overwrites
    variables already present in the environment."""
    p = Path(path)
    if not p.exists():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


def _expand(value):
    if isinstance(value, str):
        def repl(m: re.Match) -> str:
            return os.environ.get(m.group(1), "")
        return _VAR_RE.sub(repl, value)
    if isinstance(value, dict):
        return {k: _expand(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_expand(v) for v in value]
    return value


@dataclass
class StoreConfig:
    name: str
    type: str                      # woocommerce | obejor | omnimart
    settings: dict = field(default_factory=dict)

    def get(self, key: str, default=None):
        return self.settings.get(key, default)


def load_stores(path: str | Path = "stores.yaml") -> dict[str, StoreConfig]:
    """Load stores.yaml (after load_dotenv) and return {name: StoreConfig}."""
    load_dotenv()
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(
            f"No stores config found at {p}. Copy stores.example.yaml to "
            f"stores.yaml and fill in your store details."
        )
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    stores: dict[str, StoreConfig] = {}
    for name, raw in (data.get("stores") or {}).items():
        raw = _expand(dict(raw))
        stores[name] = StoreConfig(name=name, type=raw.pop("type", ""), settings=raw)
    return stores


def get_store(stores: dict[str, StoreConfig], name: str) -> StoreConfig:
    if name not in stores:
        known = ", ".join(sorted(stores)) or "(none configured)"
        raise KeyError(f"Unknown store '{name}'. Configured stores: {known}")
    return stores[name]
