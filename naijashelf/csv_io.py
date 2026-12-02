"""CSV reading and writing.

Reads the canonical NaijaShelf CSV (see models.CANONICAL_COLUMNS) with
utf-8-sig tolerance, and writes the per-product results file plus the
one-page text summary.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path

from .models import CANONICAL_COLUMNS, OPTIONAL_COLUMNS, Product

RESULT_COLUMNS = ["title", "success", "detail", "preview_url"]


@dataclass
class UploadResult:
    title: str
    success: bool
    detail: str = ""
    preview_url: str = ""
    row_number: int = 0
    remote_id: str = ""
    published: bool = False
    skipped: bool = False          # already on the store (dedupe), not an error


@dataclass
class RunReport:
    results: list[UploadResult] = field(default_factory=list)
    skipped: list[UploadResult] = field(default_factory=list)

    @property
    def published(self) -> int:
        return sum(1 for r in self.results if r.success and r.published)

    @property
    def succeeded(self) -> int:
        return sum(1 for r in self.results if r.success)

    @property
    def failed(self) -> int:
        return sum(1 for r in self.results if not r.success)


def read_products(csv_path: str | Path) -> tuple[list[Product], list[str]]:
    """Read a products CSV. Returns (products, header_warnings).

    Missing optional columns are fine; missing required columns are reported
    as warnings here and as hard errors by the doctor.
    """
    path = Path(csv_path)
    warnings: list[str] = []
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        headers = reader.fieldnames or []
        for col in ("title", "regular_price", "description", "thumbnail_path"):
            if col not in headers:
                warnings.append(f"missing required column: {col}")
        unknown = [h for h in headers
                   if h not in CANONICAL_COLUMNS + OPTIONAL_COLUMNS]
        for h in unknown:
            warnings.append(f"unknown column ignored: {h}")
        products = [
            Product.from_row(row, row_number=i + 2)
            for i, row in enumerate(reader)
        ]
    # Drop fully-empty rows (trailing blank lines in the CSV).
    products = [p for p in products if p.title or p.raw.get("regular_price")]
    return products, warnings


def write_results_csv(csv_path: str | Path, results: list[UploadResult]) -> Path:
    """Write ``<stem>_results.csv`` next to the input CSV (original format)."""
    path = Path(csv_path)
    out = path.with_name(path.stem + "_results.csv")
    with open(out, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(RESULT_COLUMNS)
        for r in results:
            writer.writerow([r.title, r.success, r.detail, r.preview_url])
    return out


def summary_text(store_name: str, csv_path: str | Path, report: RunReport) -> str:
    """One-page plain-text summary of a run."""
    lines = [
        f"NaijaShelf run summary — store: {store_name}",
        f"CSV: {csv_path}",
        "",
        f"Total rows:    {len(report.results) + len(report.skipped)}",
        f"Uploaded OK:   {report.succeeded}",
        f"Published:     {report.published}",
        f"Failed:        {report.failed}",
        f"Skipped:       {len(report.skipped)}",
        "",
    ]
    if report.skipped:
        lines.append("Skipped (already on the store):")
        for r in report.skipped:
            lines.append(f"  - {r.title} ({r.detail})")
        lines.append("")
    failures = [r for r in report.results if not r.success]
    if failures:
        lines.append("Failed rows — fix these and re-run:")
        for r in failures:
            lines.append(f"  - row {r.row_number}: {r.title} — {r.detail}")
        lines.append("")
    successes = [r for r in report.results if r.success and r.preview_url]
    if successes:
        lines.append("Preview links:")
        for r in successes:
            lines.append(f"  - {r.title}: {r.preview_url}")
    return "\n".join(lines) + "\n"


def write_summary(csv_path: str | Path, text: str) -> Path:
    path = Path(csv_path)
    out = path.with_name(path.stem + "_summary.txt")
    out.write_text(text, encoding="utf-8")
    return out
