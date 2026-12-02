"""OmniMart adapter (GeniusDevs Laravel eCommerce CMS, CodeCanyon).

Two routes:

1. ``mode: csv`` (PRIMARY, recommended) — OmniMart has a native "CSV Product
   Upload" in its admin, so NaijaShelf GENERATES a CSV in OmniMart's exact
   import format. No login needed, no fragility: the store owner uploads the
   generated file at Admin > Products > CSV Upload. The 35-column format
   comes from OmniMart's own official demo CSV (CodeCanyon listing), so
   column names are verbatim — but the sample is from 2021 and the current
   release is v6.2/v6.3, so ALWAYS download the fresh "Sample CSV" from the
   target store's own CSV upload page and compare before importing.
   Unverified: which columns are required; whether the importer reads the
   *_id columns or the trailing name columns; multi-image format (the
   sample shows a single photo URL); the full is_type / item_type enums.

2. ``mode: browser`` (FALLBACK, UNVERIFIED) — Playwright automation of the
   Add Product form, same pattern as the Obejor adapter. The form sits
   behind the admin login and its field selectors could NOT be confirmed
   from public sources, so every selector here is a best-effort guess.
   Use the CSV route unless a live-browser session maps the real form.
"""

from __future__ import annotations

import csv
import json
import secrets
from pathlib import Path

from ..csv_io import UploadResult
from ..models import Product, slugify
from .base import BaseAdapter, PreparedProduct, UploadContext

# Verbatim header row from OmniMart's official demo CSV (35 columns).
OMNIMART_COLUMNS = [
    "id", "category_id", "subcategory_id", "childcategory_id", "tax_id",
    "brand_id", "name", "slug", "sku", "tags", "video", "sort_details",
    "specification_name", "specification_description", "is_specification",
    "details", "photo", "discount_price", "previous_price", "stock",
    "meta_keywords", "meta_description", "status", "is_type", "date",
    "item_type", "file", "link", "file_type", "created_at", "updated_at",
    "category", "subcategory", "childcategory", "brand",
]


def _split_category_path(path: str) -> tuple[str, str, str]:
    parts = [p.strip() for p in path.split(">") if p.strip()]
    parts += ["", "", ""]
    return parts[0], parts[1], parts[2]


def _money(value: float | str) -> str:
    """Price the way OmniMart's sample writes it: plain, no trailing .00."""
    try:
        return ("%.2f" % float(value)).rstrip("0").rstrip(".")
    except (TypeError, ValueError):
        return str(value)


def product_to_omnimart_row(product: Product, warnings: list[str]) -> dict:
    """Map one canonical Product to an OmniMart CSV row."""
    slug = slugify(product.title)
    sku = product.sku
    if not sku:
        sku = (slug.upper().replace("-", "")[:12] or "SKU") + secrets.token_hex(3).upper()
        warnings.append(f"no SKU in CSV — generated {sku!r} for OmniMart")
    sale = product.computed_sale_price()
    discount_price = _money(sale) if sale else _money(product.regular_price)
    previous_price = _money(product.regular_price) if sale else ""
    photo = ""
    if product.image_urls:
        photo = product.image_urls[0]
    elif product.thumbnail_path or product.gallery_paths:
        warnings.append(
            "photo left blank — OmniMart CSV takes remote image URLs only; "
            "this product has local image files. Host them first or use the "
            "image_urls column, then re-run.")
    category, subcategory, childcategory = _split_category_path(product.category)
    publish = product.status == "publish"
    return {
        "id": "",
        "category_id": "",
        "subcategory_id": "",
        "childcategory_id": "",
        "tax_id": "",
        "brand_id": "",
        "name": product.title,
        "slug": slug,
        "sku": sku,
        "tags": ",".join(product.tags),
        "video": product.video_link,
        "sort_details": product.short_description,
        "specification_name": "",
        "specification_description": "",
        "is_specification": "",
        "details": product.description,
        "photo": photo,
        "discount_price": discount_price,
        "previous_price": previous_price,
        "stock": product.stock_quantity,
        "meta_keywords": ",".join(product.tags),
        "meta_description": (product.short_description or product.description)[:160],
        "status": "1" if publish else "0",
        "is_type": "",
        "date": "",
        "item_type": "normal",
        "file": "",
        "link": product.external_url,
        "file_type": "",
        "created_at": "",
        "updated_at": "",
        "category": category,
        "subcategory": subcategory,
        "childcategory": childcategory,
        "brand": product.brand,
    }


def generate_omnimart_csv(products: list[Product], out_path: str | Path) -> tuple[Path, list[str]]:
    """Write products in OmniMart's CSV import format.

    Returns (path, warnings). Warnings are per-product notes the owner
    should read before importing (generated SKUs, blank photos)."""
    out = Path(out_path)
    warnings: list[str] = []
    with open(out, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=OMNIMART_COLUMNS)
        writer.writeheader()
        for p in products:
            row_warnings: list[str] = []
            row = product_to_omnimart_row(p, row_warnings)
            for w in row_warnings:
                warnings.append(f"row {p.row_number} ({p.title}): {w}")
            writer.writerow(row)
    return out, warnings


class OmniMartAdapter(BaseAdapter):
    key = "omnimart"
    label = "OmniMart (CSV import + browser fallback)"
    supports_login = True
    supports_lists = False

    def __init__(self, settings: dict):
        super().__init__(settings)
        self.mode = settings.get("mode", "csv")
        if self.mode not in ("csv", "browser"):
            raise ValueError("OmniMart adapter mode must be 'csv' or 'browser'.")
        self.base_url = settings.get("base_url", "").rstrip("/")
        self.auth_file = settings.get("auth_file", ".omnimart_auth.json")
        self.headless = bool(settings.get("headless", False))
        self._pending: list[dict] = []
        self._pending_warnings: list[str] = []
        self._playwright = None
        self._browser = None
        self.page = None

    # -- CSV route ------------------------------------------------------------
    def queue_product(self, prepared: PreparedProduct) -> UploadResult:
        product = prepared.product
        row = product_to_omnimart_row(product, self._pending_warnings)
        self._pending.append(row)
        detail = "queued for OmniMart CSV"
        if product.status == "publish":
            detail += " (status 1 = active)"
        else:
            detail += " (status 0 = inactive/draft)"
        return UploadResult(title=product.title, success=True, detail=detail,
                            row_number=product.row_number, published=False)

    def write_csv(self, out_path: str | Path) -> tuple[Path, list[str]]:
        out = Path(out_path)
        with open(out, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=OMNIMART_COLUMNS)
            writer.writeheader()
            for row in self._pending:
                writer.writerow(row)
        return out, self._pending_warnings

    # -- adapter interface ------------------------------------------------------
    def login(self) -> str:
        if self.mode == "csv":
            return ("OmniMart CSV mode needs no login. Generate the CSV, then "
                    "upload it in the OmniMart admin at Products > CSV Upload.")
        from playwright.sync_api import sync_playwright
        if not self.base_url:
            raise ValueError("OmniMart browser mode needs base_url in stores.yaml.")
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=False)
            context = browser.new_context()
            page = context.new_page()
            page.goto(f"{self.base_url}/admin/login", timeout=30_000)
            print("Log in through the browser window. Once you can see the "
                  "admin dashboard, come back here and press Enter.")
            input()
            context.storage_state(path=self.auth_file)
            browser.close()
        return f"Session saved to {self.auth_file}."

    def upload_product(self, prepared: PreparedProduct,
                       ctx: UploadContext) -> UploadResult:
        if self.mode == "csv":
            return self.queue_product(prepared)
        return self._browser_upload(prepared, ctx)

    # -- browser fallback (UNVERIFIED selectors — see module docstring) ----------
    def open(self) -> None:
        if self.mode != "browser":
            return
        print("WARNING: OmniMart browser adapter selectors are UNVERIFIED — "
              "they were not confirmed against a live admin. Prefer mode: csv. "
              "If a step fails, map the real form in a live browser session first.")
        from playwright.sync_api import sync_playwright
        self._playwright = sync_playwright().start()
        self._browser = self._playwright.chromium.launch(headless=self.headless)
        storage = self.auth_file if Path(self.auth_file).exists() else None
        context = self._browser.new_context(storage_state=storage)
        self.page = context.new_page()

    def close(self) -> None:
        try:
            if self._browser:
                self._browser.close()
        finally:
            if self._playwright:
                self._playwright.stop()
            self._playwright = self._browser = None
            self.page = None

    def _browser_upload(self, prepared: PreparedProduct,
                        ctx: UploadContext) -> UploadResult:
        """Best-effort automation of OmniMart's Add Product form.

        Selectors are inferred from the CSV columns and standard Laravel
        admin markup — NOT confirmed. Expected fields: product name, category
        / subcategory / childcategory selects, brand select, price + previous
        price, stock, SKU, tags, short details, description editor, photo and
        gallery uploads, video URL, status toggle.
        """
        product = prepared.product
        if self.page is None:
            raise RuntimeError("Adapter is not open — call open() first.")
        if not self.base_url:
            raise ValueError("OmniMart browser mode needs base_url in stores.yaml.")
        page = self.page
        page.goto(f"{self.base_url}/admin/products/create", timeout=30_000)
        if "login" in page.url.lower():
            from .base import SessionExpired
            raise SessionExpired("Redirected to login — session expired. "
                                 "Run `naijashelf login` first.")
        # NOTE: the selectors below are best-effort and UNVERIFIED.
        page.fill('input[name="name"]', product.title)
        if product.category:
            category, subcategory, childcategory = _split_category_path(product.category)
            for field_name, value in (("category_id", category),
                                      ("subcategory_id", subcategory),
                                      ("childcategory_id", childcategory)):
                if value:
                    try:
                        page.select_option(f'select[name="{field_name}"]',
                                           label=value, timeout=5000)
                    except Exception:
                        print(f"  ! could not select {field_name}={value!r} — left unset")
        if product.brand:
            try:
                page.select_option('select[name="brand_id"]', label=product.brand, timeout=5000)
            except Exception:
                print(f"  ! could not select brand {product.brand!r} — left unset")
        sale = product.computed_sale_price()
        page.fill('input[name="price"]', sale or f"{product.regular_price:.2f}")
        if sale:
            page.fill('input[name="previous_price"]', f"{product.regular_price:.2f}")
        if product.sku:
            page.fill('input[name="sku"]', product.sku)
        if product.stock_quantity:
            page.fill('input[name="stock"]', product.stock_quantity)
        if product.tags:
            page.fill('input[name="tags"]', ",".join(product.tags))
        if product.short_description:
            page.fill('textarea[name="sort_details"]', product.short_description)
        if product.description:
            page.fill('textarea[name="details"]', product.description)
        if product.video_link:
            page.fill('input[name="video"]', product.video_link)
        if prepared.thumbnail is not None:
            page.set_input_files('input[name="photo"]', str(prepared.thumbnail))
        if prepared.gallery:
            page.set_input_files('input[name="gallery[]"]',
                                 [str(p) for p in prepared.gallery])
        publish = product.status == "publish"
        if ctx.test_mode:
            publish = False
        if ctx.publish is not None:
            publish = ctx.publish
        try:
            if publish:
                page.check('input[name="status"]')
            else:
                page.uncheck('input[name="status"]')
        except Exception:
            pass
        page.click('button[type="submit"]')
        page.wait_for_timeout(3000)
        return UploadResult(title=product.title, success=True,
                            detail="submitted via browser (UNVERIFIED — check in admin)",
                            row_number=product.row_number, published=publish)
