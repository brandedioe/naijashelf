"""Adapter interface — one file per store type.

Every adapter takes the same :class:`PreparedProduct` in and posts it to
its store. Adding a new store type means writing one new adapter, not
rebuilding the tool.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from ..csv_io import UploadResult
from ..models import Product


@dataclass
class PreparedProduct:
    """A Product with its images resolved to local, store-ready files."""

    product: Product
    thumbnail: Path | None = None          # processed local thumbnail
    gallery: list[Path] = field(default_factory=list)
    remote_image_urls: list[str] = field(default_factory=list)  # image_urls column


@dataclass
class UploadContext:
    csv_dir: Path
    cache_dir: Path
    publish: bool | None = None            # None = follow the CSV row's status
    on_duplicate: str = "skip"             # "skip" | "update"
    stagger_seconds: tuple[float, float] = (2.0, 4.0)
    test_mode: bool = False                # only row 1, always as a draft


class SessionExpired(Exception):
    pass


class BaseAdapter:
    """Interface every store adapter implements."""

    #: registry key, e.g. "woocommerce"
    key: str = "base"
    #: human-readable name
    label: str = "Base"
    #: whether the adapter supports interactive login (saved session)
    supports_login: bool = False
    #: whether the adapter can list the store's real categories/brands
    supports_lists: bool = False

    def __init__(self, settings: dict):
        self.settings = settings

    # -- lifecycle ------------------------------------------------------
    def open(self) -> None:
        """Open connections / browser. Called once per run."""

    def close(self) -> None:
        """Release connections / browser. Always called after a run."""

    # -- setup helpers ---------------------------------------------------
    def login(self) -> str:
        """Interactive login / credential check. Returns a status message."""
        raise NotImplementedError(f"{self.label} does not support login")

    def list_categories(self) -> list[str]:
        raise NotImplementedError(f"{self.label} cannot list categories")

    def list_brands(self) -> list[str]:
        raise NotImplementedError(f"{self.label} cannot list brands")

    # -- the core ---------------------------------------------------------
    def find_by_sku(self, sku: str) -> str | None:
        """Return the remote id of the product with this SKU, or None."""
        return None

    def upload_product(self, prepared: PreparedProduct,
                       ctx: UploadContext) -> UploadResult:
        raise NotImplementedError
