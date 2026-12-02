"""Tests for the WooCommerce adapter — mocked HTTP, no live calls."""

import json
import unittest
from unittest.mock import MagicMock

from naijashelf.adapters.base import PreparedProduct, UploadContext
from naijashelf.adapters.woocommerce import WooCommerceAdapter, md_to_html
from naijashelf.models import Product


def _product(**overrides):
    base = {
        "title": "Solar Power Bank",
        "regular_price": "18500",
        "description": "### Overview\nA great power bank.\n- Big battery",
        "short_description": "Charges fast.",
        "thumbnail_path": "",
        "category": "Accessories",
        "brand": "SunVolt",
        "status": "draft",
        "sku": "SV-001",
        "stock_quantity": "10",
    }
    base.update(overrides)
    return Product.from_row(base, row_number=2)


def _adapter():
    return WooCommerceAdapter({
        "url": "https://shop.example.com",
        "consumer_key": "ck_test",
        "consumer_secret": "cs_test",
    })


def _resp(payload, status=200, headers=None):
    m = MagicMock()
    m.status_code = status
    m.text = json.dumps(payload)
    m.json.return_value = payload
    m.headers = headers or {}
    return m


class TestMdToHtml(unittest.TestCase):
    def test_headings_bullets_paragraphs(self):
        out = md_to_html("### Title\n- one\n- two\n\nPlain line.")
        self.assertIn("<h3>Title</h3>", out)
        self.assertIn("<ul>", out)
        self.assertIn("<li>one</li>", out)
        self.assertIn("<p>Plain line.</p>", out)


class TestWooCommerce(unittest.TestCase):
    def setUp(self):
        self.adapter = _adapter()
        self.ctx = UploadContext(csv_dir=".", cache_dir=".")

    def test_find_by_sku_found_and_missing(self):
        self.adapter.session.request = MagicMock(
            return_value=_resp([{"id": 42}]))
        self.assertEqual(self.adapter.find_by_sku("SV-001"), "42")
        self.adapter.session.request = MagicMock(return_value=_resp([]))
        self.assertIsNone(self.adapter.find_by_sku("NOPE"))

    def test_duplicate_sku_is_skipped(self):
        self.adapter.session.request = MagicMock(
            return_value=_resp([{"id": 42}]))
        result = self.adapter.upload_product(
            PreparedProduct(product=_product()), self.ctx)
        self.assertTrue(result.success)
        self.assertTrue(result.skipped)
        self.assertIn("already exists", result.detail)

    def test_create_product_payload(self):
        calls = []

        def fake_request(method, url, **kwargs):
            calls.append((method, url, kwargs))
            params = kwargs.get("params", {}) or {}
            if method == "GET" and params.get("sku"):
                return _resp([])
            if method == "GET" and "/products/categories" in url:
                return _resp([])
            if method == "POST" and "/products/categories" in url:
                return _resp({"id": 9, "name": "Accessories"})
            if method == "GET" and "/products/tags" in url:
                return _resp([])
            if method == "POST" and "/products/tags" in url:
                return _resp({"id": 21, "name": "solar"})
            if method == "POST" and url.endswith("/products"):
                return _resp({"id": 101,
                              "permalink": "https://shop.example.com/product/solar-power-bank/"})
            raise AssertionError(f"unexpected call {method} {url} {params}")

        self.adapter.session.request = MagicMock(side_effect=fake_request)
        product = _product(tags="solar")
        result = self.adapter.upload_product(
            PreparedProduct(product=product), self.ctx)
        self.assertTrue(result.success)
        self.assertEqual(result.remote_id, "101")
        self.assertIn("solar-power-bank", result.preview_url)
        create = [c for c in calls if c[0] == "POST" and c[1].endswith("/products")][0]
        body = create[2]["json"]
        self.assertEqual(body["name"], "Solar Power Bank")
        self.assertEqual(body["status"], "draft")
        self.assertEqual(body["regular_price"], "18500.00")
        self.assertEqual(body["sku"], "SV-001")
        self.assertEqual(body["categories"], [{"id": 9}])
        brand_attrs = [a for a in body["attributes"] if a["name"] == "Brand"]
        self.assertEqual(len(brand_attrs), 1)
        self.assertEqual(brand_attrs[0]["options"], ["SunVolt"])
        self.assertTrue(brand_attrs[0]["visible"])

    def test_sale_price_from_percent_discount(self):
        posted = {}

        def fake_request(method, url, **kwargs):
            params = kwargs.get("params", {}) or {}
            if method == "GET" and params.get("sku"):
                return _resp([])
            if method == "POST" and url.endswith("/products"):
                posted.update(kwargs.get("json", {}))
                return _resp({"id": 101, "permalink": "https://x/p/"})
            return _resp([])

        self.adapter.session.request = MagicMock(side_effect=fake_request)
        product = _product(discount_type="percent", discount_value="10")
        # categories/tags resolve to fixed ids in this mock path
        self.adapter._resolve_term = lambda kind, name, parent=0: 7
        self.adapter._resolve_category_path = lambda path: [9]
        result = self.adapter.upload_product(
            PreparedProduct(product=product), self.ctx)
        self.assertTrue(result.success)
        self.assertEqual(posted.get("sale_price"), "16650.00")
        self.assertEqual(posted.get("regular_price"), "18500.00")

    def test_api_error_raises_with_status(self):
        self.adapter.session.request = MagicMock(
            return_value=_resp({"message": "nope"}, status=401))
        with self.assertRaises(RuntimeError) as ctx:
            self.adapter._wc("GET", "/products")
        self.assertIn("401", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
