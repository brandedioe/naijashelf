"""Tests for the CSV doctor."""

import os
import tempfile
import unittest
from pathlib import Path

from naijashelf.csv_io import read_products
from naijashelf.doctor import validate_products
from naijashelf.models import Product


def _product(**overrides):
    base = {
        "title": "Test Charger",
        "regular_price": "30000",
        "description": "A good charger.",
        "thumbnail_path": "thumb.jpg",
        "category": "Accessories",
        "brand": "TestBrand",
        "status": "draft",
    }
    base.update(overrides)
    return Product.from_row(base, row_number=2)


class TestDoctor(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        (self.dir / "thumb.jpg").write_bytes(b"\xff\xd8\xff\xe0" + b"\x00" * 100)

    def tearDown(self):
        self.tmp.cleanup()

    def test_clean_product_passes(self):
        report = validate_products([_product()], self.dir)
        self.assertTrue(report.ok, report.text())

    def test_missing_title_and_price_are_errors(self):
        report = validate_products(
            [_product(title="", regular_price="abc", description="")], self.dir)
        messages = [i.message for i in report.errors]
        self.assertTrue(any("title" in m for m in messages))
        self.assertTrue(any("regular_price" in m for m in messages))
        self.assertTrue(any("description" in m for m in messages))

    def test_bad_discount(self):
        report = validate_products(
            [_product(discount_type="half", discount_value="")], self.dir)
        self.assertFalse(report.ok)
        report2 = validate_products(
            [_product(discount_type="percent", discount_value="")], self.dir)
        self.assertFalse(report2.ok)

    def test_duplicate_sku(self):
        p1 = _product(sku="SKU-1")
        p2 = _product(sku="SKU-1", row_number=3)
        report = validate_products([p1, p2], self.dir)
        self.assertTrue(any("duplicate SKU" in i.message for i in report.errors))

    def test_missing_image_is_error(self):
        report = validate_products([_product(thumbnail_path="nope.jpg")], self.dir)
        self.assertTrue(any("not found" in i.message for i in report.errors))

    def test_oversized_image_is_warning_not_error(self):
        big = self.dir / "big.jpg"
        big.write_bytes(b"\x00" * (3 * 1024 * 1024))
        report = validate_products([_product(thumbnail_path="big.jpg")], self.dir)
        self.assertTrue(report.ok)
        self.assertTrue(any("over 2.0 MB" in i.message for i in report.warnings))

    def test_unknown_category_is_warning_when_lists_given(self):
        report = validate_products([_product()], self.dir,
                                   known_categories={"Other"},
                                   known_brands={"TestBrand"})
        self.assertTrue(report.ok)
        self.assertTrue(any("category" in i.message for i in report.warnings))

    def test_bad_status(self):
        report = validate_products([_product(status="live")], self.dir)
        self.assertFalse(report.ok)

    def test_sample_csv_passes(self):
        csv_path = Path(__file__).parent.parent / "samples" / "sample_products.csv"
        products, warnings = read_products(csv_path)
        self.assertEqual(len(products), 4)
        report = validate_products(products, csv_path.parent)
        self.assertTrue(report.ok, report.text())


if __name__ == "__main__":
    unittest.main()
