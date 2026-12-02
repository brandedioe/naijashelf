"""NaijaShelf command line.

    naijashelf validate --csv products.csv [--store NAME]
    naijashelf upload --store NAME --csv products.csv [--test] [--dry-run]
                      [--resume] [--publish] [--stagger SECONDS]
                      [--on-duplicate skip|update] [--force]
    naijashelf login --store NAME
    naijashelf list-categories --store NAME
    naijashelf list-brands --store NAME
    naijashelf omnimart-csv --csv products.csv [--out FILE]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .adapters import get_adapter, known_adapters
from .adapters.omnimart import generate_omnimart_csv
from .config import get_store, load_stores
from .csv_io import read_products
from .doctor import validate_products
from .uploader import UploadOptions, run_upload


def _load_store(name: str, config_path: str):
    stores = load_stores(config_path)
    store = get_store(stores, name)
    return store


def cmd_validate(args) -> int:
    products, header_warnings = read_products(args.csv)
    for w in header_warnings:
        print(f"  ! CSV warning: {w}")
    known_categories = known_brands = None
    if args.store:
        store = _load_store(args.store, args.config)
        adapter = get_adapter(store.type, store.settings)
        if adapter.supports_lists:
            try:
                known_categories = set(adapter.list_categories())
                try:
                    known_brands = set(adapter.list_brands())
                except NotImplementedError:
                    pass
            except Exception as exc:
                print(f"  ! could not fetch lists from {args.store} ({exc}); "
                      f"checking format only.")
    report = validate_products(products, Path(args.csv).parent,
                               known_categories, known_brands)
    print(report.text())
    return 0 if report.ok else 1


def cmd_upload(args) -> int:
    store = _load_store(args.store, args.config)
    adapter = get_adapter(store.type, store.settings)
    options = UploadOptions(
        test_mode=args.test,
        dry_run=args.dry_run,
        resume=args.resume,
        publish=True if args.publish else None,
        stagger=args.stagger,
        on_duplicate=args.on_duplicate,
        force=args.force,
    )
    _report, code = run_upload(adapter, args.store, args.csv, options)
    return code


def cmd_login(args) -> int:
    store = _load_store(args.store, args.config)
    adapter = get_adapter(store.type, store.settings)
    print(adapter.login())
    return 0


def _cmd_list(args, kind: str) -> int:
    store = _load_store(args.store, args.config)
    adapter = get_adapter(store.type, store.settings)
    names = (adapter.list_categories() if kind == "categories"
             else adapter.list_brands())
    print(f"{kind} on {args.store} ({len(names)}):")
    for n in names:
        print(f"  - {n}")
    return 0


def cmd_omnimart_csv(args) -> int:
    products, warnings = read_products(args.csv)
    for w in warnings:
        print(f"  ! CSV warning: {w}")
    out = args.out or str(Path(args.csv).with_name(Path(args.csv).stem + "_omnimart.csv"))
    path, gen_warnings = generate_omnimart_csv(products, out)
    print(f"OmniMart CSV written to {path} ({len(products)} product(s)).")
    for w in gen_warnings:
        print(f"  ! {w}")
    print("Upload this file in the OmniMart admin: Products > CSV Upload.")
    print("NOTE: always compare with the fresh Sample CSV from the target "
          "store's own CSV upload page — the format was taken from "
          "OmniMart's 2021 demo file and may have changed in v6.2/v6.3.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="naijashelf",
        description="NaijaShelf — bulk product uploader for e-commerce stores.")
    p.add_argument("--version", action="version", version=f"naijashelf {__version__}")
    # --config works both before and after the subcommand.
    config_parent = argparse.ArgumentParser(add_help=False)
    config_parent.add_argument("--config", default="stores.yaml",
                               help="path to stores.yaml (default: stores.yaml)")
    p.add_argument("--config", default="stores.yaml",
                   help="path to stores.yaml (default: stores.yaml)")
    sub = p.add_subparsers(dest="command", required=True)

    v = sub.add_parser("validate", help="check a CSV before uploading",
                       parents=[config_parent])
    v.add_argument("--csv", required=True)
    v.add_argument("--store", help="also check category/brand names against this store")
    v.set_defaults(func=cmd_validate)

    u = sub.add_parser("upload", help="upload a CSV of products to a store",
                       parents=[config_parent])
    u.add_argument("--store", required=True)
    u.add_argument("--csv", required=True)
    u.add_argument("--test", action="store_true",
                   help="only row 1, always saved as a draft")
    u.add_argument("--dry-run", action="store_true",
                   help="show what would be posted; post nothing")
    u.add_argument("--resume", action="store_true",
                   help="skip rows already completed in a previous run")
    u.add_argument("--publish", action="store_true",
                   help="publish every row (overrides the CSV status column)")
    u.add_argument("--stagger", type=float,
                   help="fixed seconds between products (default: random 2-4s)")
    u.add_argument("--on-duplicate", choices=["skip", "update"], default="skip",
                   help="what to do when a SKU already exists (default: skip)")
    u.add_argument("--force", action="store_true",
                   help="upload even if the CSV doctor found errors")
    u.set_defaults(func=cmd_upload)

    login = sub.add_parser("login", help="log in / check credentials for a store",
                           parents=[config_parent])
    login.add_argument("--store", required=True)
    login.set_defaults(func=cmd_login)

    lc = sub.add_parser("list-categories", help="list the store's real category names",
                        parents=[config_parent])
    lc.add_argument("--store", required=True)
    lc.set_defaults(func=lambda a: _cmd_list(a, "categories"))

    lb = sub.add_parser("list-brands", help="list the store's real brand names",
                        parents=[config_parent])
    lb.add_argument("--store", required=True)
    lb.set_defaults(func=lambda a: _cmd_list(a, "brands"))

    oc = sub.add_parser("omnimart-csv",
                        help="convert a NaijaShelf CSV to OmniMart's import format",
                        parents=[config_parent])
    oc.add_argument("--csv", required=True)
    oc.add_argument("--out", help="output path (default: <stem>_omnimart.csv)")
    oc.set_defaults(func=cmd_omnimart_csv)

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (FileNotFoundError, KeyError, ValueError, RuntimeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
