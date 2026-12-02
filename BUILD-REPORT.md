# NaijaShelf Phase 1 — Build Report

**Date:** 2 December 2026
**Scope:** CSV bulk product uploader only. No links scraper, no AI rewriter, no price sync, no web UI (Phase 2).

## What was built

Project at `~/workspace/naijashelf/` (308 KB, source only — no venv, no run artifacts).

```
pyproject.toml / requirements.txt   # install: pip install -r requirements.txt; pip install -e .
README.md  LICENSE (MIT)  .gitignore  .env.example  stores.example.yaml
naijashelf/
  __init__.py  __main__.py  cli.py          # commands
  config.py    # stores.yaml + .env, ${VAR} secrets
  models.py    # Product + canonical CSV columns (unchanged from obejor_bot)
  csv_io.py    # CSV read / results CSV / one-page summary
  doctor.py    # CSV doctor — validate before upload
  images.py    # download / resize / WebP-convert images
  state.py     # resume state (<stem>.state.json)
  uploader.py  # the run flow shared by all adapters
  adapters/
    base.py         # adapter interface
    woocommerce.py  # WooCommerce REST API
    omnimart.py     # OmniMart CSV generation + browser fallback
    obejor.py       # Playwright custom-admin automation (ported from original)
samples/
  sample_products.csv               # 4 fictional products — passes validate cleanly
  images/ (5 small generated JPGs)
tests/  test_doctor.py  test_images.py  test_woocommerce.py  test_omnimart_state.py
reference/obejor-original/          # original obejor_bot .py files + template CSV only
```

Reference material was copied from `/tmp/obejor/obejor_bot/` — **only** the three `.py` files and `products_template.csv`. `auth_state.json` (live admin session), the `images/` product photos and all results CSVs were deliberately **not** copied.

## The "smarter" upgrades over the original bot

| Upgrade | How it works |
|---|---|
| CSV doctor | Validates the whole file first: missing images, non-numeric prices, bad discount types/values, bad status, duplicate SKUs, >10 synonyms, unknown categories/brands (when a store is given). Fails fast with row numbers. |
| Image tools | Accepts local paths **and** URLs (downloads first); auto-resizes to max 1600 px and converts to WebP when a file is over 2 MB. |
| Resume + dedupe | `<stem>.state.json` records finished rows; `--resume` skips them. WooCommerce looks products up by SKU and skips (or updates with `--on-duplicate update`) instead of duplicating. |
| Dry run / test | `--dry-run` prints a table and posts nothing. `--test` uploads row 1 only, always as a draft (same as the original). |
| Stagger | Random 2–4 s between products by default; `--stagger N` sets a fixed delay. |
| Drafts by default | Nothing goes live unless the CSV row says `publish` or `--publish` is passed. |
| Results + summary | Per-product results CSV (`title, success, detail, preview_url`) plus a one-page text summary with published/failed/skipped counts. |

## Adapters — how each works, and what was verified

### WooCommerce (`adapters/woocommerce.py`) — VERIFIED BY MOCKED TESTS ONLY
- Official REST API `wp-json/wc/v3`, HTTP Basic auth with consumer key/secret over HTTPS.
- Create (`POST /products`) / update (`PUT /products/{id}`); lookup by SKU (`GET /products?sku=`); categories/tags resolved by name and auto-created (configurable); brand stored as a visible `Brand` attribute (WooCommerce has no native brand field); synonyms stored as `_naijashelf_synonyms` meta.
- Prices are strings (`"18500.00"`); sale price comes from `sale_price` or `discount_type`/`discount_value`; `### ` / `- ` descriptions are converted to HTML.
- Images: remote URLs are passed as `src` (WooCommerce imports them). **Local files need a second credential — a WordPress Application Password** (`WP_USER` / `WP_APP_PASSWORD`) for `POST /wp-json/wp/v2/media`, because WooCommerce keys do not work on that route. Without it, local-image uploads fail with a clear message telling the user exactly what to set.
- **Not verified against a live store** — no WooCommerce credentials exist for this task. First real run needs: store URL, consumer key/secret, and (for local images) a WP Application Password.

### OmniMart (`adapters/omnimart.py`) — CSV FORMAT VERIFIED FROM PUBLIC SOURCES
- **Primary route: CSV generation.** OmniMart has a native CSV Product Upload in its admin, so the adapter generates a file in OmniMart's exact import format (verbatim 35-column header, taken from OmniMart's official demo CSV linked from its CodeCanyon listing, corroborated by GeniusDevs' own tutorial video). Mapping: `name`, `slug`, `sku` (generated if missing), `tags`, `video`, `sort_details`, `details`, `photo` (first remote image URL only), `discount_price` / `previous_price`, `stock`, `status` 1/0, `item_type: normal`, `category`/`subcategory`/`childcategory`/`brand` as names.
- **Verified:** header + mapping logic by unit test against the sample CSV (4 rows generated correctly).
- **UNVERIFIED — must be checked against the target store before first use:**
  - Which columns are required (not documented publicly).
  - Whether the importer reads the `category_id`/`brand_id` columns or the trailing `category`/`brand` name columns (the demo file has both; IDs blank).
  - Multi-image format — the sample shows exactly one `photo` URL; no gallery separator documented. Local image files cannot be referenced in the CSV (the tool warns per row).
  - The `is_type` / `item_type` value enums (only `best` / `normal` seen).
  - Whether the 2021 demo file still matches v6.2/v6.3 — **always download the fresh Sample CSV from the target store's own CSV upload page and compare first** (the tool and README both say this).
- **Browser fallback: UNVERIFIED.** Playwright automation of the Add Product form is implemented with best-effort selectors inferred from the CSV columns and standard Laravel admin markup, clearly flagged in code. The demo admin is login-gated, so the real form fields could not be confirmed. Use `mode: csv` unless a live-browser session maps the real form first.

### Obejor (`adapters/obejor.py`) — PORTED FROM PROVEN CODE, NOT LIVE-TESTED
- Faithful port of the original `upload_products.py`: saved-session login (`--login`), `--list-categories` / `--list-brands` via the admin's JSON endpoints, char-by-char CKEditor typing so Autoformat triggers, gallery-then-thumbnail upload, category/brand/tag/synonym selection, product id/slug read before the post-save redirect, draft/publish by CSV status.
- **Not run against a live store** — no credentials exist and none were sought. First real run needs: the store's `base_url` and a one-time interactive `naijashelf login --store <name>` on the owner's computer (creates `auth_state.json` — never share or commit it).

## Test results (all without any live store)

- **Unit tests: 27/27 pass** (`python -m unittest discover -s tests`) — doctor, image tools, WooCommerce adapter (mocked HTTP), OmniMart CSV mapping, run state. They also pass on the system Python (3.12) without Playwright installed, because browser adapters import Playwright lazily.
- **`validate` on `samples/sample_products.csv`: clean, exit 0.**
- **Dry run end-to-end: works** — table of 4 rows printed, nothing posted (also verified the unreachable-store path degrades gracefully to a warning).
- **Full OmniMart CSV-mode run: works** — 4/4 queued, `_omnimart.csv` written, results CSV + summary written, exit 0.
- **Bad CSV fails fast:** 3 clear row-numbered errors, exit 1.
- **`pip install -e .` works** (console script `naijashelf` installed); all modules compile.

## What is still needed before a first real run

1. **A real store + access, per adapter** (see above). Nothing here was posted to any live store — obejorcomputers.com, carteria.shop and any WooCommerce store were never touched.
2. **OmniMart:** download the fresh Sample CSV from the target store's CSV upload page and diff it against the 35-column format in `adapters/omnimart.py` (columns, required fields, ID-vs-name handling). If it differs, update the mapping before importing.
3. **OmniMart browser fallback:** needs a live-browser mapping session before it can be trusted.
4. **Name:** `NaijaShelf` is used throughout as the working name (appears free on GitHub/PyPI; ShopLoader and StorePilot are taken by existing products). If the user picks another name, it is a rename of the package, repo and README — no logic changes.
5. **GitHub:** not pushed (per instructions). When ready: create the repo, push, and confirm no secrets are in it (`.gitignore` already excludes `auth_state.json`, `.env`, `stores.yaml`, `*_results.csv`, `*.state.json`, `.naijashelf-cache/`).

## Known limitations (honest)

- The Obejor adapter's selectors are tied to that admin's form; a different custom admin needs its own adapter (by design).
- The WooCommerce adapter uploads local images only with a WP Application Password; without it, use remote image URLs.
- The OmniMart CSV route carries one photo per product and cannot reference local files.
- Playwright browsers (`playwright install chromium`) are only needed for the browser adapters; `validate`, `omnimart-csv` and the WooCommerce adapter run without them.
