"""Upload orchestration — the run flow shared by every adapter.

1. Read the CSV.
2. Run the CSV doctor (fail fast on errors unless --force).
3. Resolve + process images (local paths and URLs).
4. Open the adapter; upload row by row with a human-like delay.
5. Write the results CSV + one-page summary; save resume state.
"""

from __future__ import annotations

import random
import time
from dataclasses import dataclass
from pathlib import Path

from .adapters.base import PreparedProduct, UploadContext
from .csv_io import (RunReport, UploadResult, read_products, summary_text,
                     write_results_csv, write_summary)
from .doctor import validate_products
from .images import cache_dir, resolve_image
from .state import RunState


@dataclass
class UploadOptions:
    test_mode: bool = False
    dry_run: bool = False
    resume: bool = False
    publish: bool | None = None
    stagger: float | None = None          # fixed seconds between products
    on_duplicate: str = "skip"            # "skip" | "update"
    force: bool = False                   # skip the doctor's hard stop


def _log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def _prepare_images(product, csv_dir: Path, cache: Path) -> PreparedProduct:
    """Resolve thumbnail/gallery/URLs to store-ready local files."""
    thumb = None
    gallery: list[Path] = []
    remote_urls: list[str] = list(product.image_urls)
    if product.thumbnail_path:
        thumb, _note = resolve_image(product.thumbnail_path, csv_dir, cache)
    for ref in product.gallery_paths:
        path, _note = resolve_image(ref, csv_dir, cache)
        gallery.append(path)
    return PreparedProduct(product=product, thumbnail=thumb, gallery=gallery,
                           remote_image_urls=remote_urls)


def _print_dry_run_table(products, csv_path: Path) -> None:
    print(f"\nDry run — nothing will be posted. {len(products)} row(s) from {csv_path}:\n")
    print(f"{'row':>4}  {'title':<42} {'price':>10}  {'status':<8}  images")
    print("-" * 90)
    for p in products:
        n_images = len(p.all_image_refs())
        print(f"{p.row_number:>4}  {p.title[:42]:<42} {p.regular_price:>10,.0f}  "
              f"{p.status:<8}  {n_images}")
    print("\nRun without --dry-run to upload (first row as a draft with --test).")


def run_upload(adapter, store_name: str, csv_path: str | Path,
               options: UploadOptions) -> tuple[RunReport, int]:
    """Run a full upload. Returns (report, exit_code)."""
    csv_path = Path(csv_path)
    csv_dir = csv_path.parent
    cache = cache_dir(csv_dir)

    products, header_warnings = read_products(csv_path)
    for w in header_warnings:
        print(f"  ! CSV warning: {w}")
    if not products:
        print("No products found in the CSV.")
        return RunReport(), 1

    # 1. Doctor — fail fast unless --force.
    known_categories = known_brands = None
    if getattr(adapter, "supports_lists", False):
        try:
            known_categories = set(adapter.list_categories())
            try:
                known_brands = set(adapter.list_brands())
            except NotImplementedError:
                known_brands = None
        except Exception as exc:  # store unreachable — continue without name checks
            print(f"  ! could not fetch category/brand lists ({exc}); "
                  f"continuing without name checks.")
    report = validate_products(products, csv_dir,
                               known_categories, known_brands)
    print(report.text())
    if not report.ok and not options.force:
        return RunReport(), 1

    if options.test_mode:
        products = products[:1]
        print("TEST MODE: only row 1 will run, and it will be saved as a DRAFT.")

    if options.dry_run:
        _print_dry_run_table(products, csv_path)
        return RunReport(), 0

    state = RunState.load(csv_path, store_name) if options.resume else \
        RunState(csv_path=str(csv_path), store=store_name)

    ctx = UploadContext(csv_dir=csv_dir, cache_dir=cache,
                        publish=options.publish,
                        on_duplicate=options.on_duplicate,
                        test_mode=options.test_mode)
    run_report = RunReport()
    adapter.open()
    try:
        for i, product in enumerate(products):
            if options.resume and state.is_done(product.row_number):
                _log(f"[{i + 1}/{len(products)}] {product.title} — already done, skipping")
                continue
            _log(f"[{i + 1}/{len(products)}] {product.title}")
            try:
                prepared = _prepare_images(product, csv_dir, cache)
            except Exception as exc:
                result = UploadResult(title=product.title, success=False,
                                      detail=f"image error: {exc}",
                                      row_number=product.row_number)
                run_report.results.append(result)
                _log(f"  -> FAILED: {result.detail}")
                continue
            try:
                result = adapter.upload_product(prepared, ctx)
            except Exception as exc:
                from .adapters.base import SessionExpired
                if isinstance(exc, SessionExpired):
                    run_report.results.append(UploadResult(
                        title=product.title, success=False, detail=str(exc),
                        row_number=product.row_number))
                    _log(f"  -> STOPPING BATCH: {exc}")
                    break
                result = UploadResult(title=product.title, success=False,
                                      detail=str(exc),
                                      row_number=product.row_number)
            if result.skipped:
                run_report.skipped.append(result)
            else:
                run_report.results.append(result)
            if result.success and not result.skipped:
                state.mark_done(product.row_number, result.remote_id)
                state.save()
            _log(f"  -> {'OK — ' + result.preview_url if result.success and result.preview_url else result.detail}")
            if i + 1 < len(products):
                delay = options.stagger if options.stagger is not None else \
                    random.uniform(*ctx.stagger_seconds)
                time.sleep(delay)
    finally:
        # OmniMart CSV mode writes its file on close.
        if hasattr(adapter, "write_csv") and getattr(adapter, "mode", "") == "csv":
            out_path = csv_path.with_name(csv_path.stem + "_omnimart.csv")
            out, warnings = adapter.write_csv(out_path)
            print(f"\nOmniMart CSV written to {out} "
                  f"({len(adapter._pending)} product(s)).")
            for w in warnings:
                print(f"  ! {w}")
            print("Upload this file in the OmniMart admin: Products > CSV Upload.")
        adapter.close()

    results_path = write_results_csv(csv_path, run_report.results + run_report.skipped)
    text = summary_text(store_name, csv_path, run_report)
    summary_path = write_summary(csv_path, text)
    print("\n" + text)
    print(f"Results: {results_path}\nSummary: {summary_path}")
    return run_report, 0 if run_report.failed == 0 else 1
