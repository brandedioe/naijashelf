"""The CSV doctor — validate a whole CSV BEFORE anything is uploaded.

Fails fast with a clear, row-numbered report instead of dying mid-batch.
Checks that need a live store (do these category/brand names actually
exist?) are optional and run only when a store is supplied.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .models import Product, is_url

MAX_IMAGE_MB = 2.0          # stores in the original bot reject images over 2 MB
MAX_SYNONYMS = 10


@dataclass
class Issue:
    row: int                 # CSV data-row number (2 = first row after header)
    level: str               # "error" or "warning"
    message: str

    def __str__(self) -> str:
        return f"row {self.row}: [{self.level}] {self.message}"


@dataclass
class DoctorReport:
    issues: list[Issue] = field(default_factory=list)
    checked_rows: int = 0

    @property
    def errors(self) -> list[Issue]:
        return [i for i in self.issues if i.level == "error"]

    @property
    def warnings(self) -> list[Issue]:
        return [i for i in self.issues if i.level == "warning"]

    @property
    def ok(self) -> bool:
        return not self.errors

    def text(self) -> str:
        lines = [f"CSV doctor: checked {self.checked_rows} row(s)."]
        if not self.issues:
            lines.append("No problems found — ready to upload.")
            return "\n".join(lines)
        lines.append(f"{len(self.errors)} error(s), {len(self.warnings)} warning(s):")
        for issue in self.issues:
            lines.append(f"  - {issue}")
        if self.errors:
            lines.append("Fix the errors above and run validate again.")
        return "\n".join(lines)


def _check_image_ref(ref: str, row: int, kind: str, report: DoctorReport,
                     base_dir: Path) -> None:
    if is_url(ref):
        return  # remote URL — downloaded (and size-checked) at upload time
    path = Path(ref)
    if not path.is_absolute():
        path = base_dir / path
    if not path.exists():
        report.issues.append(Issue(row, "error", f"{kind} image not found: {ref}"))
        return
    size_mb = path.stat().st_size / (1024 * 1024)
    if size_mb > MAX_IMAGE_MB:
        report.issues.append(Issue(
            row, "warning",
            f"{kind} image is {size_mb:.1f} MB (over {MAX_IMAGE_MB} MB) — "
            f"it will be resized/compressed automatically"))
    if path.suffix.lower() not in (".jpg", ".jpeg", ".png", ".webp"):
        report.issues.append(Issue(
            row, "warning", f"{kind} image has an unusual extension: {path.suffix}"))


def validate_products(products: list[Product], csv_dir: Path | str = ".",
                      known_categories: set[str] | None = None,
                      known_brands: set[str] | None = None) -> DoctorReport:
    """Validate already-read products. known_categories/brands, when given,
    are the exact names that exist on the target store."""
    report = DoctorReport(checked_rows=len(products))
    base_dir = Path(csv_dir)
    seen_skus: dict[str, int] = {}

    for p in products:
        row = p.row_number
        if not p.title:
            report.issues.append(Issue(row, "error", "title is empty"))
        if p.regular_price <= 0:
            report.issues.append(Issue(
                row, "error",
                f"regular_price must be a number above 0 (got: "
                f"{p.raw.get('regular_price', '')!r})"))
        if not p.description:
            report.issues.append(Issue(row, "error", "description is empty"))
        if p.discount_type and p.discount_type not in ("flat", "percent"):
            report.issues.append(Issue(
                row, "error",
                f"discount_type must be 'flat' or 'percent' (got: {p.discount_type!r})"))
        if p.discount_type and not p.discount_value:
            report.issues.append(Issue(
                row, "error",
                f"discount_value is required when discount_type is {p.discount_type!r}"))
        if p.discount_value:
            try:
                float(p.discount_value)
            except ValueError:
                report.issues.append(Issue(
                    row, "error",
                    f"discount_value must be a number (got: {p.discount_value!r})"))
        if p.status not in ("draft", "publish"):
            report.issues.append(Issue(
                row, "error",
                f"status must be 'draft' or 'publish' (got: {p.status!r})"))
        if len(p.synonyms) > MAX_SYNONYMS:
            report.issues.append(Issue(
                row, "warning",
                f"{len(p.synonyms)} synonyms — only the first {MAX_SYNONYMS} will be kept"))
        if p.sku:
            if p.sku in seen_skus:
                report.issues.append(Issue(
                    row, "error",
                    f"duplicate SKU {p.sku!r} (also on row {seen_skus[p.sku]})"))
            else:
                seen_skus[p.sku] = row
        if not p.thumbnail_path and not p.image_urls:
            report.issues.append(Issue(
                row, "error", "no thumbnail: thumbnail_path (or image_urls) is required"))
        if p.thumbnail_path:
            _check_image_ref(p.thumbnail_path, row, "thumbnail", report, base_dir)
        for ref in p.gallery_paths:
            _check_image_ref(ref, row, "gallery", report, base_dir)
        if known_categories is not None and p.category:
            if p.category not in known_categories:
                report.issues.append(Issue(
                    row, "warning",
                    f"category {p.category!r} was not found on the store — "
                    f"the product will upload without it"))
        if known_brands is not None and p.brand:
            if p.brand not in known_brands:
                report.issues.append(Issue(
                    row, "warning",
                    f"brand {p.brand!r} was not found on the store — "
                    f"the product will upload without it"))
        if p.learn_more_url and not is_url(p.learn_more_url):
            report.issues.append(Issue(
                row, "warning",
                f"learn_more_url doesn't look like a URL: {p.learn_more_url!r}"))
        if p.video_link and "youtu" not in p.video_link and "vimeo" not in p.video_link:
            report.issues.append(Issue(
                row, "warning",
                f"video_link isn't a YouTube/Vimeo URL: {p.video_link!r}"))
    return report
