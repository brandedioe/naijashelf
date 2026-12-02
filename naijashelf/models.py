"""Product model and the canonical CSV format.

The canonical columns are the ones from the original obejor_bot
``products_template.csv`` — kept unchanged so existing CSVs keep working.
New columns are optional and documented in README.md.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# Canonical columns (header names are case-sensitive, as in the original).
REQUIRED_COLUMNS = ["title", "regular_price", "description", "thumbnail_path"]

CANONICAL_COLUMNS = [
    "title",
    "category",
    "brand",
    "regular_price",
    "discount_type",
    "discount_value",
    "short_description",
    "description",
    "learn_more_url",
    "video_link",
    "tags",
    "synonyms",
    "sku",
    "stock_quantity",
    "weight",
    "thumbnail_path",
    "gallery_paths",
    "status",
]

# Optional extra columns NaijaShelf understands (all optional, documented).
OPTIONAL_COLUMNS = [
    "sale_price",        # explicit sale price; overrides discount_type/value
    "image_urls",        # remote image URLs, separated by "|" (alternative to local paths)
    "external_url",      # affiliate / "buy on" link (WooCommerce external products)
]


@dataclass
class Product:
    """One product row, normalised from a CSV row."""

    title: str
    regular_price: float
    description: str
    thumbnail_path: str = ""
    category: str = ""
    brand: str = ""
    discount_type: str = ""          # "" | "flat" | "percent"
    discount_value: str = ""
    sale_price: str = ""             # explicit sale price (overrides discount)
    short_description: str = ""
    learn_more_url: str = ""
    video_link: str = ""
    tags: list[str] = field(default_factory=list)
    synonyms: list[str] = field(default_factory=list)
    sku: str = ""
    stock_quantity: str = ""
    weight: str = ""
    gallery_paths: list[str] = field(default_factory=list)
    image_urls: list[str] = field(default_factory=list)
    external_url: str = ""
    status: str = "draft"            # "draft" | "publish"
    row_number: int = 0              # CSV data-row number (2 = first row after header)
    raw: dict = field(default_factory=dict)

    @classmethod
    def from_row(cls, row: dict, row_number: int = 0) -> "Product":
        def s(key: str) -> str:
            return (row.get(key) or "").strip()

        def split_list(value: str, sep: str = ",") -> list[str]:
            return [p.strip() for p in value.split(sep) if p.strip()]

        try:
            price = float(s("regular_price")) if s("regular_price") else 0.0
        except ValueError:
            price = 0.0

        return cls(
            title=s("title"),
            regular_price=price,
            description=s("description"),
            thumbnail_path=s("thumbnail_path"),
            category=s("category"),
            brand=s("brand"),
            discount_type=s("discount_type").lower(),
            discount_value=s("discount_value"),
            sale_price=s("sale_price"),
            short_description=s("short_description"),
            learn_more_url=s("learn_more_url"),
            video_link=s("video_link"),
            tags=split_list(s("tags")),
            synonyms=split_list(s("synonyms")),
            sku=s("sku"),
            stock_quantity=s("stock_quantity"),
            weight=s("weight"),
            gallery_paths=split_list(s("gallery_paths"), "|"),
            image_urls=split_list(s("image_urls"), "|"),
            external_url=s("external_url"),
            status=(s("status") or "draft").lower(),
            row_number=row_number,
            raw=dict(row),
        )

    def computed_sale_price(self) -> str:
        """Sale price as a string, or '' when there is no discount.

        An explicit ``sale_price`` column wins; otherwise it is derived
        from ``discount_type`` + ``discount_value``.
        """
        if self.sale_price:
            return self.sale_price
        if not self.discount_type or not self.discount_value:
            return ""
        try:
            value = float(self.discount_value)
        except ValueError:
            return ""
        if self.discount_type == "flat":
            sale = self.regular_price - value
        elif self.discount_type == "percent":
            sale = self.regular_price * (1 - value / 100)
        else:
            return ""
        if sale < 0:
            sale = 0
        # Drop trailing .0 so "24000.0" becomes "24000".
        return ("%.2f" % sale).rstrip("0").rstrip(".")

    def short_desc_with_link(self) -> str:
        """Short description with the Learn More link appended (plain text)."""
        text = self.short_description
        if self.learn_more_url:
            text = (text + "\n\nLearn More: " + self.learn_more_url).strip()
        return text

    def all_image_refs(self) -> list[str]:
        """Thumbnail + gallery, local paths and remote URLs together."""
        refs = []
        if self.thumbnail_path:
            refs.append(self.thumbnail_path)
        refs.extend(self.gallery_paths)
        refs.extend(self.image_urls)
        return refs


def is_url(value: str) -> bool:
    return value.startswith(("http://", "https://"))


def slugify(value: str) -> str:
    value = value.lower().strip()
    value = re.sub(r"[^a-z0-9]+", "-", value)
    return value.strip("-") or "product"
