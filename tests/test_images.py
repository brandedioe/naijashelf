"""Tests for image tools (resize/convert/download)."""

import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from naijashelf import images


def _make_image(path: Path, size=(800, 800), color=(10, 20, 30), fmt="JPEG"):
    img = Image.new("RGB", size, color)
    img.save(path, fmt)


class TestImages(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.cache = self.dir / "cache"
        self.cache.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def test_small_image_returned_unchanged(self):
        src = self.dir / "small.jpg"
        _make_image(src)
        out, note = images.process_image(src, self.cache)
        self.assertEqual(out, src)
        self.assertEqual(note, "ok")

    def test_large_image_is_resized_and_converted(self):
        src = self.dir / "big.png"
        # Random noise does not compress — the file is genuinely large.
        import os
        img = Image.frombytes("RGB", (3000, 2000), os.urandom(3000 * 2000 * 3))
        img.save(src, "PNG")
        self.assertGreater(src.stat().st_size / (1024 * 1024), 2.0)
        out, note = images.process_image(src, self.cache)
        self.assertNotEqual(out, src)
        with Image.open(out) as done:
            self.assertLessEqual(max(done.size), 1600)
        self.assertLessEqual(out.stat().st_size / (1024 * 1024), 2.0)

    def test_download_image_uses_cache(self):
        buf = io.BytesIO()
        Image.new("RGB", (100, 100), (1, 2, 3)).save(buf, "JPEG")
        data = buf.getvalue()

        class FakeResp:
            status_code = 200

            def raise_for_status(self):
                pass

            def iter_content(self, n):
                yield data

        with patch("naijashelf.images.requests.get", return_value=FakeResp()):
            p1 = images.download_image("https://example.com/a.jpg", self.cache)
            p2 = images.download_image("https://example.com/a.jpg", self.cache)
        self.assertEqual(p1, p2)
        self.assertTrue(p1.exists())

    def test_resolve_local_relative_to_csv_dir(self):
        src = self.dir / "thumb.jpg"
        _make_image(src)
        out, _ = images.resolve_image("thumb.jpg", self.dir, self.cache)
        self.assertEqual(out, src)

    def test_resolve_missing_local_raises(self):
        with self.assertRaises(FileNotFoundError):
            images.resolve_image("missing.jpg", self.dir, self.cache)


if __name__ == "__main__":
    unittest.main()
