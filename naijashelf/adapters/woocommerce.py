"""WooCommerce adapter — official REST API, no browser needed.

Auth: consumer key/secret over HTTPS (HTTP Basic). Local image files are
uploaded through the WordPress media endpoint, which needs a SEPARATE
credential — a WordPress Application Password — because WooCommerce keys
do not work on the /wp/v2/media route. Remote image URLs need no extra
credential: WooCommerce imports them itself.

Docs: https://woocommerce.github.io/woocommerce-rest-api-docs/
"""

from __future__ import annotations

import html
import mimetypes
from pathlib import Path

import requests

from ..csv_io import UploadResult
from ..models import Product, slugify
from .base import BaseAdapter, PreparedProduct, UploadContext

WC_API = "/wp-json/wc/v3"
WP_API = "/wp-json/wp/v2"


def md_to_html(text: str) -> str:
    """Convert the CSV description convention (### headings, - bullets,
    blank-line paragraphs) to simple HTML for WooCommerce."""
    out: list[str] = []
    in_list = False
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line:
            if in_list:
                out.append("</ul>")
                in_list = False
            continue
        if line.startswith("### "):
            if in_list:
                out.append("</ul>")
                in_list = False
            out.append(f"<h3>{html.escape(line[4:].strip())}</h3>")
        elif line.startswith("## "):
            if in_list:
                out.append("</ul>")
                in_list = False
            out.append(f"<h2>{html.escape(line[3:].strip())}</h2>")
        elif line.startswith("# "):
            if in_list:
                out.append("</ul>")
                in_list = False
            out.append(f"<h1>{html.escape(line[2:].strip())}</h1>")
        elif line.startswith(("- ", "* ")):
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append(f"<li>{html.escape(line[2:].strip())}</li>")
        else:
            if in_list:
                out.append("</ul>")
                in_list = False
            out.append(f"<p>{html.escape(line)}</p>")
    if in_list:
        out.append("</ul>")
    return "\n".join(out)


class WooCommerceAdapter(BaseAdapter):
    key = "woocommerce"
    label = "WooCommerce (REST API)"
    supports_login = True          # credential check, not an interactive login
    supports_lists = True

    def __init__(self, settings: dict):
        super().__init__(settings)
        self.url = settings.get("url", "").rstrip("/")
        self.consumer_key = settings.get("consumer_key", "")
        self.consumer_secret = settings.get("consumer_secret", "")
        self.wp_user = settings.get("wp_user", "")
        self.wp_app_password = settings.get("wp_app_password", "")
        self.auto_create_terms = bool(settings.get("auto_create_terms", True))
        self.session = requests.Session()
        self._term_cache: dict[tuple[str, str], int] = {}
        if not self.url:
            raise ValueError("WooCommerce adapter needs a store `url` in stores.yaml.")
        if not self.consumer_key or not self.consumer_secret:
            raise ValueError(
                "WooCommerce adapter needs consumer_key and consumer_secret "
                "(WooCommerce > Settings > Advanced > REST API). Put them in .env.")

    # -- HTTP helpers ------------------------------------------------------
    def _wc(self, method: str, path: str, **kwargs):
        resp = self.session.request(
            method, self.url + WC_API + path,
            auth=(self.consumer_key, self.consumer_secret),
            timeout=60, **kwargs)
        return self._checked(resp)

    def _wp(self, method: str, path: str, **kwargs):
        if not self.wp_user or not self.wp_app_password:
            raise RuntimeError(
                "Uploading local image files needs a WordPress Application "
                "Password (Users > Profile > Application Passwords). Set "
                "WP_USER and WP_APP_PASSWORD in .env, or use remote image "
                "URLs (image_urls column) instead — WooCommerce imports "
                "those itself.")
        resp = self.session.request(
            method, self.url + WP_API + path,
            auth=(self.wp_user, self.wp_app_password),
            timeout=120, **kwargs)
        return self._checked(resp)

    @staticmethod
    def _checked(resp: requests.Response):
        if resp.status_code >= 400:
            body = resp.text[:300].replace("\n", " ")
            raise RuntimeError(f"Store API error {resp.status_code}: {body}")
        return resp.json()

    # -- setup helpers -------------------------------------------------------
    def login(self) -> str:
        data = self._wc("GET", "/products", params={"per_page": 1})
        total = self.session.request(
            "GET", self.url + WC_API + "/products",
            auth=(self.consumer_key, self.consumer_secret),
            params={"per_page": 1}, timeout=60).headers.get("X-WP-Total", "?")
        return (f"Connected to {self.url} — WooCommerce REST API OK, "
                f"{total} product(s) on the store.")

    def _list_terms(self, kind: str) -> list[dict]:
        out: list[dict] = []
        page = 1
        while True:
            batch = self._wc("GET", f"/products/{kind}",
                             params={"per_page": 100, "page": page})
            if not batch:
                break
            out.extend(batch)
            if len(batch) < 100:
                break
            page += 1
        return out

    def list_categories(self) -> list[str]:
        return [c["name"] for c in self._list_terms("categories")]

    def list_brands(self) -> list[str]:
        """WooCommerce has no native brand field; NaijaShelf stores the brand
        as a 'Brand' product attribute, so list its terms here."""
        try:
            attrs = self._wc("GET", "/products/attributes", params={"search": "Brand"})
        except RuntimeError:
            return []
        for attr in attrs:
            if attr.get("name", "").lower() == "brand":
                terms = self._wc("GET", f"/products/attributes/{attr['id']}/terms",
                                 params={"per_page": 100})
                return [t["name"] for t in terms]
        return []

    def _resolve_term(self, kind: str, name: str, parent: int = 0) -> int:
        key = (kind, f"{parent}:{name.lower()}")
        if key in self._term_cache:
            return self._term_cache[key]
        found = self._wc("GET", f"/products/{kind}",
                         params={"search": name, "per_page": 100})
        for term in found:
            if term["name"].lower() == name.lower() and term.get("parent", 0) == parent:
                self._term_cache[key] = term["id"]
                return term["id"]
        if not self.auto_create_terms:
            raise RuntimeError(
                f"{kind[:-1].title()} '{name}' does not exist on the store "
                f"(auto_create_terms is off).")
        payload: dict = {"name": name}
        if kind == "categories":
            payload["parent"] = parent
        created = self._wc("POST", f"/products/{kind}", json=payload)
        self._term_cache[key] = created["id"]
        return created["id"]

    def _resolve_category_path(self, path: str) -> list[int]:
        """'Parent > Child' -> [child_id] (creating levels as needed)."""
        parent = 0
        last = 0
        for part in [p.strip() for p in path.split(">") if p.strip()]:
            last = self._resolve_term("categories", part, parent)
            parent = last
        return [last] if last else []

    # -- images ---------------------------------------------------------------
    def _upload_media(self, path: Path) -> str:
        mime, _ = mimetypes.guess_type(str(path))
        headers = {
            "Content-Disposition": f'attachment; filename="{path.name}"',
            "Content-Type": mime or "application/octet-stream",
        }
        data = self._wp("POST", "/media", data=path.read_bytes(), headers=headers)
        return data["source_url"]

    def _image_payload(self, prepared: PreparedProduct) -> list[dict]:
        images: list[dict] = []
        position = 0
        for url in prepared.remote_image_urls:
            images.append({"src": url, "position": position})
            position += 1
        local_files: list[Path] = []
        if prepared.thumbnail is not None:
            local_files.append(prepared.thumbnail)
        local_files.extend(prepared.gallery)
        for path in local_files:
            src = self._upload_media(path)
            images.append({"src": src, "position": position})
            position += 1
        return images

    # -- core -------------------------------------------------------------------
    def find_by_sku(self, sku: str) -> str | None:
        if not sku:
            return None
        found = self._wc("GET", "/products", params={"sku": sku, "per_page": 1})
        return str(found[0]["id"]) if found else None

    def _payload(self, prepared: PreparedProduct, publish: bool) -> dict:
        product = prepared.product
        payload: dict = {
            "name": product.title,
            "slug": slugify(product.title),
            "type": "external" if product.external_url else "simple",
            "status": "publish" if publish else "draft",
            "regular_price": f"{product.regular_price:.2f}",
            "description": md_to_html(product.description),
            "short_description": md_to_html(product.short_desc_with_link()),
            "sku": product.sku,
            "weight": product.weight,
            "categories": [{"id": cid} for cid in
                           (self._resolve_category_path(product.category)
                            if product.category else [])],
            "tags": [{"id": self._resolve_term("tags", t)} for t in product.tags],
            "images": self._image_payload(prepared),
        }
        sale = product.computed_sale_price()
        if sale:
            payload["sale_price"] = f"{float(sale):.2f}"
        if product.stock_quantity:
            payload["manage_stock"] = True
            payload["stock_quantity"] = int(float(product.stock_quantity))
        if product.external_url:
            payload["external_url"] = product.external_url
            payload["button_text"] = "Buy Now"
        meta = []
        if product.brand:
            payload.setdefault("attributes", []).append({
                "name": "Brand", "position": 0, "visible": True,
                "variation": False, "options": [product.brand],
            })
        if product.synonyms:
            meta.append({"key": "_naijashelf_synonyms",
                         "value": ", ".join(product.synonyms[:10])})
        if meta:
            payload["meta_data"] = meta
        return payload

    def upload_product(self, prepared: PreparedProduct,
                       ctx: UploadContext) -> UploadResult:
        product = prepared.product
        publish = product.status == "publish"
        if ctx.test_mode:
            publish = False
        if ctx.publish is not None:
            publish = ctx.publish

        existing_id = self.find_by_sku(product.sku) if product.sku else None
        if existing_id:
            if ctx.on_duplicate == "skip":
                return UploadResult(
                    title=product.title, success=True,
                    detail=f"skipped — SKU {product.sku} already exists "
                           f"(product #{existing_id})",
                    row_number=product.row_number, remote_id=existing_id,
                    skipped=True)
            payload = self._payload(prepared, publish)
            data = self._wc("PUT", f"/products/{existing_id}", json=payload)
            return UploadResult(title=product.title, success=True,
                                detail="updated existing product",
                                preview_url=data.get("permalink", ""),
                                row_number=product.row_number,
                                remote_id=str(data["id"]), published=publish)

        payload = self._payload(prepared, publish)
        data = self._wc("POST", "/products", json=payload)
        return UploadResult(title=product.title, success=True,
                            detail="published" if publish else "saved as draft",
                            preview_url=data.get("permalink", ""),
                            row_number=product.row_number,
                            remote_id=str(data["id"]), published=publish)
