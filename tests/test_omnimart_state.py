"""Tests for the OmniMart CSV generator and run state."""

import csv
import tempfile
import unittest
from pathlib import Path

from naijashelf.adapters.omnimart import (
    OMNIMART_COLUMNS, generate_omnimart_csv, product_to_omnimart_row)
from naijashelf.csv_io import read_products
from naijashelf.models import Product
from naijashelf.state import RunState


def _product(**overrides):
    base = {
        "title": "Solar Power Bank",
        "regular_price": "18500",
        "description": "A great power bank.",
        "short_description": "Charges fast.",
        "category": "Accessories > Power Banks",
        "brand": "SunVolt",
        "status": "publish",
        "sku": "SV-001",
        "stock_quantity": "10",
        "tags": "solar,power",
        "discount_type": "percent",
        "discount_value": "10",
    }
    base.update(overrides)
    return Product.from_row(base, row_number=2)


class TestOmniMartRow(unittest.TestCase):
    def test_header_is_35_columns(self):
        self.assertEqual(len(OMNIMART_COLUMNS), 35)
        self.assertEqual(OMNIMART_COLUMNS[6], "name")
        self.assertEqual(OMNIMART_COLUMNS[15], "details")
        self.assertEqual(OMNIMART_COLUMNS[16], "photo")

    def test_row_mapping(self):
        warnings: list[str] = []
        row = product_to_omnimart_row(_product(), warnings)
        self.assertEqual(row["name"], "Solar Power Bank")
        self.assertEqual(row["slug"], "solar-power-bank")
        self.assertEqual(row["sku"], "SV-001")
        self.assertEqual(row["category"], "Accessories")
        self.assertEqual(row["subcategory"], "Power Banks")
        self.assertEqual(row["brand"], "SunVolt")
        self.assertEqual(row["discount_price"], "16650")
        self.assertEqual(row["previous_price"], "18500")
        self.assertEqual(row["stock"], "10")
        self.assertEqual(row["status"], "1")
        self.assertEqual(row["item_type"], "normal")
        self.assertEqual(row["tags"], "solar,power")

    def test_draft_maps_to_status_0_and_photo_blank_without_urls(self):
        warnings: list[str] = []
        row = product_to_omnimart_row(
            _product(status="draft", thumbnail_path="local.jpg"), warnings)
        self.assertEqual(row["status"], "0")
        self.assertEqual(row["photo"], "")
        self.assertTrue(any("photo left blank" in w for w in warnings))

    def test_remote_photo_url_used(self):
        warnings: list[str] = []
        row = product_to_omnimart_row(
            _product(image_urls="https://example.com/a.jpg"), warnings)
        self.assertEqual(row["photo"], "https://example.com/a.jpg")

    def test_sample_csv_generates_valid_omnimart_csv(self):
        csv_path = Path(__file__).parent.parent / "samples" / "sample_products.csv"
        products, _ = read_products(csv_path)
        with tempfile.TemporaryDirectory() as tmp:
            out, warnings = generate_omnimart_csv(
                products, Path(tmp) / "out.csv")
            with open(out, newline="", encoding="utf-8") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(len(rows), 4)
            self.assertEqual(rows[0]["name"], "Solar Power Bank 20000mAh")
            self.assertEqual(rows[3]["status"], "1")  # sample row 4 is publish


class TestRunState(unittest.TestCase):
    def test_save_load_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = str(Path(tmp) / "products.csv")
            state = RunState(csv_path=csv_path, store="test-store")
            state.mark_done(2, "101")
            state.mark_done(3, "102")
            state.save()
            loaded = RunState.load(csv_path, "test-store")
            self.assertTrue(loaded.is_done(2))
            self.assertTrue(loaded.is_done(3))
            self.assertFalse(loaded.is_done(4))
            self.assertEqual(loaded.remote_ids["2"], "101")

    def test_wrong_store_ignores_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = str(Path(tmp) / "products.csv")
            state = RunState(csv_path=csv_path, store="store-a")
            state.mark_done(2, "101")
            state.save()
            loaded = RunState.load(csv_path, "store-b")
            self.assertFalse(loaded.is_done(2))


if __name__ == "__main__":
    unittest.main()
