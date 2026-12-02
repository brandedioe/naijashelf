"""Obejor-style custom admin adapter — Playwright browser automation.

A faithful, generalised port of the original obejor_bot (upload_products.py):
the same proven flow — login via a saved session file, fill the Add Product
form exactly as a person would (typing descriptions character by character
so CKEditor's Autoformat triggers), upload gallery then thumbnail, select
category/brand, save as draft or publish, and read the product id/slug
before the post-save redirect. Only the store-specific addresses and the
session file now come from config instead of being hard-coded.

No password is ever stored: login happens once, interactively, in a real
browser window, and only the session is saved (auth_state.json — never
commit that file).
"""

from __future__ import annotations

import re
import time
from pathlib import Path

from ..csv_io import UploadResult
from ..models import Product
from .base import BaseAdapter, PreparedProduct, SessionExpired, UploadContext

NAV_TIMEOUT = 30_000
SHORT_WAIT = 600
SEARCH_DEBOUNCE = 700
UPLOAD_TIMEOUT = 20_000
PUBLISH_TIMEOUT = 20_000


def _log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


class ObejorAdapter(BaseAdapter):
    key = "obejor"
    label = "Obejor-style custom admin (Playwright)"
    supports_login = True
    supports_lists = True

    def __init__(self, settings: dict):
        super().__init__(settings)
        self.base_url = settings.get("base_url", "https://app.obejorcomputers.com").rstrip("/")
        self.frontend_url = settings.get("frontend_url", "").rstrip("/") or self.base_url
        self.auth_file = settings.get("auth_file", "auth_state.json")
        self.headless = bool(settings.get("headless", False))
        self._playwright = None
        self._browser = None
        self._context = None
        self.page = None

    # -- URLs ------------------------------------------------------------
    @property
    def add_url(self) -> str:
        return f"{self.base_url}/admin/products/add"

    @property
    def list_url(self) -> str:
        return f"{self.base_url}/admin/products"

    @property
    def cats_url(self) -> str:
        return f"{self.base_url}/admin/products/tree"

    @property
    def brands_url(self) -> str:
        return f"{self.base_url}/admin/products/brands"

    # -- lifecycle ---------------------------------------------------------
    def open(self) -> None:
        from playwright.sync_api import sync_playwright
        self._playwright = sync_playwright().start()
        self._browser = self._playwright.chromium.launch(headless=self.headless)
        storage = self.auth_file if Path(self.auth_file).exists() else None
        self._context = self._browser.new_context(storage_state=storage)
        self.page = self._context.new_page()

    def close(self) -> None:
        try:
            if self._browser:
                self._browser.close()
        finally:
            if self._playwright:
                self._playwright.stop()
            self._playwright = self._browser = self._context = None
            self.page = None

    # -- login / lists -------------------------------------------------------
    def login(self) -> str:
        """One-time interactive login. A real browser opens; log in normally.
        Once the Add Product page is visible, press Enter here and the
        session is saved to the auth file."""
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=False)
            context = browser.new_context()
            page = context.new_page()
            page.goto(self.add_url, timeout=NAV_TIMEOUT)
            _log("Log in through the browser window. Once you can see the "
                 "'Add New Product' page, come back here and press Enter.")
            input()
            context.storage_state(path=self.auth_file)
            browser.close()
        return f"Session saved to {self.auth_file}."

    def list_categories(self) -> list[str]:
        from playwright.sync_api import sync_playwright
        names: list[str] = []
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(storage_state=self.auth_file)
            skip, take = 0, 100
            while True:
                resp = context.request.get(f"{self.cats_url}?search=&skip={skip}&take={take}")
                data = resp.json()
                if not data.get("success"):
                    break
                items = data.get("data") or []
                for c in items:
                    names.append(c["name"])
                    for sub in (c.get("children") or []):
                        names.append(f"{c['name']} > {sub['name']}")
                skip += len(items)
                if not items or not data.get("hasMore"):
                    break
            browser.close()
        return names

    def list_brands(self) -> list[str]:
        from playwright.sync_api import sync_playwright
        names: list[str] = []
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(storage_state=self.auth_file)
            skip, take = 0, 100
            while True:
                resp = context.request.get(f"{self.brands_url}?search=&skip={skip}&take={take}")
                data = resp.json()
                if not data.get("success"):
                    break
                items = data.get("data") or []
                names.extend(b["name"] for b in items)
                skip += len(items)
                if not items or not data.get("hasMore"):
                    break
            browser.close()
        return names

    # -- form helpers (ported from the original bot) -------------------------
    def _wait_form_ready(self) -> None:
        from playwright.sync_api import TimeoutError as PWTimeout  # noqa: F401
        if "login" in self.page.url.lower():
            raise SessionExpired("Redirected to login — session expired.")
        self.page.wait_for_selector("#realFormContent", state="visible", timeout=NAV_TIMEOUT)
        self.page.wait_for_selector("#productTitle", state="visible", timeout=NAV_TIMEOUT)

    def _click_tab(self, target: str) -> None:
        self.page.click(f"#nav-tab button[data-bs-target='{target}']")
        self.page.wait_for_timeout(200)

    @staticmethod
    def _product_id_from_url(url: str) -> str | None:
        m = re.search(r"/admin/products/(\d+)/edit", url)
        return m.group(1) if m else None

    def _get_slug(self, timeout: int = 5000) -> str:
        from playwright.sync_api import TimeoutError as PWTimeout
        try:
            self.page.wait_for_function(
                "document.querySelector('#slugText') "
                "&& document.querySelector('#slugText').value.trim().length > 0",
                timeout=timeout,
            )
        except PWTimeout:
            pass
        return (self.page.input_value("#slugText") or "").strip()

    def _expand_panel(self, panel_id: str) -> None:
        panel = self.page.locator(f"#{panel_id}")
        cls = panel.get_attribute("class") or ""
        if "show" not in cls:
            self.page.click(f"button.panel-collapse-btn[data-bs-target='#{panel_id}']")
            self.page.wait_for_timeout(SHORT_WAIT)

    def _clear_editor(self, editable) -> None:
        editable.click()
        self.page.keyboard.press("Control+A")
        self.page.keyboard.press("Delete")

    def _type_markdown_ish(self, text: str) -> None:
        """Type plain text into a focused, empty CKEditor field, relying on
        CKEditor5 Autoformat to convert Markdown-style prefixes as typed.
        Enter is a separator BETWEEN lines, never after the last one."""
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        in_list = False
        for i, line in enumerate(lines):
            is_bullet = line.startswith(("- ", "* "))
            content = line[2:].strip() if is_bullet else line
            if i > 0:
                self.page.keyboard.press("Enter")
                if in_list and not is_bullet:
                    self.page.keyboard.press("Enter")
            if is_bullet and not in_list:
                self.page.keyboard.type("- ", delay=2)
                in_list = True
            self.page.keyboard.type(content, delay=2)
            if not is_bullet:
                in_list = False

    def _fill_editor(self, scope_selector: str, body_text: str,
                     link_url: str = "") -> None:
        if not body_text and not link_url:
            return
        editable = self.page.locator(
            f"{scope_selector} .ck-editor__editable[contenteditable='true']")
        editable.wait_for(state="visible", timeout=UPLOAD_TIMEOUT)
        self._clear_editor(editable)
        self.page.wait_for_timeout(500)
        if body_text:
            self._type_markdown_ish(body_text)
        if link_url:
            self.page.keyboard.press("Enter")
            self.page.keyboard.press("Enter")
            html_link = f'<p><a href="{link_url}">Learn More</a></p>'
            self.page.evaluate(
                "([sel, html]) => { const ed = document.querySelector(sel).ckeditorInstance; "
                "if (ed) { const viewFragment = ed.data.processor.toView(html); "
                "const modelFragment = ed.data.toModel(viewFragment); "
                "ed.model.insertContent(modelFragment, ed.model.document.selection); } }",
                [f"{scope_selector} .ck-editor__editable[contenteditable='true']", html_link],
            )
        self.page.wait_for_timeout(300)
        if link_url:
            saved_html = self.page.evaluate(
                "sel => { const el = document.querySelector(sel); return el ? el.innerHTML : ''; }",
                f"{scope_selector} .ck-editor__editable[contenteditable='true']",
            )
            if "<a " not in saved_html:
                _log(f"  ! WARNING: {scope_selector} — link never became clickable. "
                     f"Check this product manually.")

    def _click_first_match(self, locator, name: str, timeout: int = 2500) -> bool:
        from playwright.sync_api import TimeoutError as PWTimeout
        match = locator.filter(has_text=name).first
        try:
            match.wait_for(state="visible", timeout=timeout)
        except PWTimeout:
            return False
        match.click()
        return True

    def _select_category(self, name: str) -> None:
        if not name:
            return
        self._expand_panel("panelCat")
        if " > " in name:
            parent, child = [p.strip() for p in name.split(" > ", 1)]
            self.page.fill("#catSearch", parent)
            self.page.wait_for_timeout(1500)
            self.page.evaluate(
                """() => {
                    const labels = Array.from(document.querySelectorAll('.root-label, #panelCat label'));
                    const parentLabel = labels.find(l => l.innerText.trim().includes("%s"));
                    if (parentLabel) {
                        const container = parentLabel.closest('li') || parentLabel.parentElement;
                        if (container) { const icon = container.querySelector('i'); if (icon) icon.click(); }
                    }
                }""" % parent.replace('"', '\\"'))
            self.page.wait_for_timeout(1000)
            clicked = self.page.evaluate(
                """() => {
                    const labels = Array.from(document.querySelectorAll('.cat-label, #panelCat label'));
                    const childLabel = labels.find(l => l.innerText.trim() === "%s" || l.innerText.trim().includes("%s"));
                    if (childLabel) {
                        const container = childLabel.closest('li') || childLabel.parentElement;
                        const cb = container.querySelector('input[type="checkbox"]');
                        if (cb && !cb.checked) { cb.click(); return true; }
                        childLabel.click(); return true;
                    }
                    return false;
                }""" % (child.replace('"', '\\"'), child.replace('"', '\\"')))
            if not clicked:
                _log(f"  ! category '{name}' not found — left unset")
        else:
            self.page.fill("#catSearch", name)
            self.page.wait_for_timeout(1500)
            clicked = self.page.evaluate(
                """() => {
                    const labels = Array.from(document.querySelectorAll('.root-label, #panelCat label'));
                    const targetLabel = labels.find(l => l.innerText.trim() === "%s" || l.innerText.trim().includes("%s"));
                    if (targetLabel) {
                        const container = targetLabel.closest('li') || targetLabel.parentElement;
                        const cb = container.querySelector('input[type="checkbox"]');
                        if (cb && !cb.checked) { cb.click(); return true; }
                        targetLabel.click(); return true;
                    }
                    return false;
                }""" % (name.replace('"', '\\"'), name.replace('"', '\\"')))
            if not clicked:
                _log(f"  ! category '{name}' not found — left unset")
        self.page.wait_for_timeout(500)

    def _select_brand(self, name: str) -> None:
        if not name:
            return
        self._expand_panel("panelBrand")
        self.page.fill("#brandSearch", name)
        self.page.wait_for_timeout(SEARCH_DEBOUNCE)
        found = self._click_first_match(self.page.locator(".brand-label"), name)
        if not found:
            _log(f"  ! brand '{name}' not found in the list — left unset")
        self.page.wait_for_timeout(250)

    def _add_tags(self, raw: list[str]) -> None:
        if not raw:
            return
        self._expand_panel("panelTags")
        self.page.fill("#productTags", ",".join(raw))
        self.page.click("#addTags")

    def _add_synonyms(self, raw: list[str]) -> None:
        if not raw:
            return
        self._expand_panel("panelSynonyms")
        self.page.fill("#productSynonyms", ",".join(raw[:10]))
        self.page.click("#addSynonyms")

    def _upload_thumbnail(self, path: Path) -> None:
        if not path.exists():
            raise FileNotFoundError(f"thumbnail not found: {path}")
        self.page.wait_for_selector("#_thumbFileInput", state="attached", timeout=UPLOAD_TIMEOUT)
        self.page.set_input_files("#_thumbFileInput", str(path))
        self.page.wait_for_selector("#dzThumbPreview", state="visible", timeout=UPLOAD_TIMEOUT)

    def _upload_gallery(self, paths: list[Path]) -> None:
        if not paths:
            return
        missing = [str(p) for p in paths if not p.exists()]
        if missing:
            raise FileNotFoundError(f"gallery image(s) not found: {missing}")
        before = self.page.locator("#galleryGrid .gallery-thumb").count()
        self.page.set_input_files("#galleryFileInput", [str(p) for p in paths])
        expected = before + len(paths)
        self.page.wait_for_function(
            "expected => document.querySelectorAll('#galleryGrid .gallery-thumb').length >= expected",
            arg=expected, timeout=UPLOAD_TIMEOUT)

    def _fill_price(self, product: Product) -> None:
        self._click_tab("#tab-price")
        self.page.fill("#regularPrice", str(product.regular_price))
        if product.discount_type and product.discount_value:
            self.page.select_option("#discountType", "2" if product.discount_type == "percent" else "1")
            self.page.fill("#discountValue", product.discount_value)

    def _fill_inventory(self, product: Product) -> None:
        if not product.sku and not product.stock_quantity:
            return
        self._click_tab("#tab-inventory")
        if product.sku:
            self.page.fill("#SKU", product.sku)
        if product.stock_quantity:
            if not self.page.is_checked("#manageStock"):
                self.page.check("#manageStock")
            self.page.fill("#stockQuantity", product.stock_quantity)

    def _fill_shipping(self, product: Product) -> None:
        if not product.weight:
            return
        self._click_tab("#tab-shipping-info")
        self.page.fill("#weight", product.weight)

    def _fill_video(self, product: Product) -> None:
        link = product.video_link
        if not link:
            return
        self._click_tab("#tab-video")
        if "youtu" in link:
            provider = "1"
        elif "vimeo" in link:
            provider = "2"
        else:
            provider = "0"
            _log(f"  ! video link '{link}' isn't a YouTube/Vimeo URL — provider left unset")
        if provider != "0":
            self.page.select_option("#videoProvider", provider)
        self.page.fill("#videoLink", link)

    # -- core ---------------------------------------------------------------
    def upload_product(self, prepared: PreparedProduct,
                       ctx: UploadContext) -> UploadResult:
        from playwright.sync_api import TimeoutError as PWTimeout
        product = prepared.product
        if self.page is None:
            raise RuntimeError("Adapter is not open — call open() first.")
        self.page.goto(self.add_url, timeout=NAV_TIMEOUT)
        self._wait_form_ready()

        self.page.fill("#productTitle", product.title)
        self._fill_price(product)
        self._fill_inventory(product)
        self._fill_shipping(product)
        self._fill_video(product)

        if prepared.gallery:
            self._upload_gallery(prepared.gallery)
        if prepared.thumbnail is None:
            raise FileNotFoundError(f"thumbnail not found for {product.title!r}")
        self._upload_thumbnail(prepared.thumbnail)

        self._expand_panel("panelShortDesc")
        self._fill_editor("#panelShortDesc", product.short_description,
                          link_url=product.learn_more_url)
        # panelDesc is OPEN by default — do NOT toggle it.
        self._fill_editor("#panelDesc", product.description)

        self._select_category(product.category)
        self._select_brand(product.brand)
        self._add_tags(product.tags)
        self._add_synonyms(product.synonyms)

        product_id = self._product_id_from_url(self.page.url)
        slug = self._get_slug()

        publish = product.status == "publish"
        if ctx.test_mode:
            publish = False
        if ctx.publish is not None:
            publish = ctx.publish
        btn_id = "#sbPublishBtn" if publish else "#sbSaveDraftBtn"
        self.page.click(btn_id)

        try:
            self.page.wait_for_url(
                lambda u: u.rstrip("/") == self.list_url.rstrip("/"),
                timeout=PUBLISH_TIMEOUT)
        except PWTimeout:
            toast = self.page.locator("#toast-container .toast-message").last
            reason = (toast.inner_text() if toast.count()
                      else "validation error (no redirect, no toast found)")
            return UploadResult(title=product.title, success=False, detail=reason,
                                row_number=product.row_number)

        if publish and slug:
            link = f"{self.frontend_url}/product/{slug}"
        elif product_id:
            link = f"{self.frontend_url}/product/preview/{product_id}"
        else:
            link = ""
        return UploadResult(title=product.title, success=True,
                            detail="published" if publish else "saved as draft",
                            preview_url=link, row_number=product.row_number,
                            remote_id=product_id or "", published=publish)
