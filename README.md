# NaijaShelf

Bulk product uploader for e-commerce stores. **CSV in, products published.**

You prepare a spreadsheet of products — titles, prices, descriptions, images — and NaijaShelf posts them to your store for you: one by one, as drafts or published, with a results file for every row. Built for Nigerian store owners who add products in bulk and don't want to click through the admin panel 200 times.

## What it does

- **CSV doctor** — checks the whole CSV *before* anything uploads: missing images, bad prices, duplicate SKUs, unknown categories. Fails fast with row numbers instead of dying mid-batch.
- **Image tools** — accepts local files *and* image URLs; automatically resizes/compresses images over 2 MB and converts to WebP.
- **Resume + dedupe** — if a run stops halfway, `--resume` picks up where it stopped. Products whose SKU already exists are skipped (or updated with `--on-duplicate update`) instead of duplicated.
- **Dry run / test mode** — `--dry-run` shows exactly what would be posted and posts nothing; `--test` uploads only the first row, always as a draft.
- **Stagger** — waits 2–4 seconds between products (configurable) so the upload looks human and doesn't hammer the server.
- **Drafts by default** — nothing goes live unless the CSV row says `publish` or you pass `--publish`.
- **Results + summary** — a per-product results CSV (`title, success, detail, preview_url`) plus a one-page text summary.

## Stores it works with (adapters)

| Store type | How it posts | Login needed |
|---|---|---|
| **WooCommerce** (WordPress) | Official REST API — fast, no browser | Consumer key/secret (+ a WordPress Application Password only if you upload local image files) |
| **OmniMart** (GeniusDevs Laravel CMS) | Generates a CSV in OmniMart's import format — upload it in the admin | None for the CSV route |
| **Obejor-style custom admin** | Playwright browser automation of the Add Product form | Saved session (log in once, interactively) |

New store types are added as one adapter file — the product model and CSV format never change.

## Install

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pip install -e .          # gives you the `naijashelf` command
# Playwright browsers (only needed for the obejor / omnimart-browser adapters):
playwright install chromium
```

Python 3.11+.

## Quick start

```bash
# 1. Copy the examples and fill in your store
cp stores.example.yaml stores.yaml
cp .env.example .env        # put secrets here, never in stores.yaml

# 2. Check your CSV before anything uploads
naijashelf validate --csv products.csv

# 3. See what would happen (posts nothing)
naijashelf upload --store my-woo-store --csv products.csv --dry-run

# 4. Test with one product, always as a draft
naijashelf upload --store my-woo-store --csv products.csv --test

# 5. Run the full batch
naijashelf upload --store my-woo-store --csv products.csv

# 6. If it stopped halfway, resume it
naijashelf upload --store my-woo-store --csv products.csv --resume
```

## The CSV format

One row per product. Header names are case-sensitive. Columns:

| Column | Required | Notes |
|---|---|---|
| `title` | yes | |
| `regular_price` | yes | number above 0 |
| `description` | yes | plain text. `### ` starts a heading, `- ` a bullet point |
| `thumbnail_path` | yes | local file path (relative to the CSV) or image URL |
| `category` | no | must match a name on the store; `Parent > Child` for sub-categories |
| `brand` | no | must match a brand on the store |
| `discount_type` | no | `flat` or `percent` |
| `discount_value` | no | number; required if `discount_type` is set |
| `sale_price` | no | explicit sale price (overrides discount_type/value) |
| `short_description` | no | shown as the highlight block; same `### ` / `- ` convention |
| `learn_more_url` | no | appended as a "Learn More" link at the end of the short description |
| `video_link` | no | YouTube or Vimeo URL |
| `tags` | no | comma-separated |
| `synonyms` | no | comma-separated, max 10 |
| `sku` | no | used for dedupe — two rows with the same SKU is an error |
| `stock_quantity` | no | number |
| `weight` | no | kg |
| `gallery_paths` | no | local paths separated by `|` |
| `image_urls` | no | remote image URLs separated by `|` |
| `external_url` | no | affiliate/"buy on" link (WooCommerce external products) |
| `status` | no | `draft` (default) or `publish` |

See [`samples/sample_products.csv`](samples/sample_products.csv) — 4 fictional products that pass `validate` cleanly.

## Commands

```
naijashelf validate --csv products.csv [--store NAME]
naijashelf upload --store NAME --csv products.csv [--test] [--dry-run]
                  [--resume] [--publish] [--stagger SECONDS]
                  [--on-duplicate skip|update] [--force]
naijashelf login --store NAME
naijashelf list-categories --store NAME
naijashelf list-brands --store NAME
naijashelf omnimart-csv --csv products.csv [--out FILE]
```

## Setting up each store

### WooCommerce

1. In WP admin: WooCommerce → Settings → Advanced → REST API → Add key (Read/Write). Copy the consumer key + secret into `.env` as `WC_CONSUMER_KEY` / `WC_CONSUMER_SECRET`.
2. Put the store URL in `stores.yaml`.
3. **Local image files only:** also create a WordPress Application Password (Users → Profile → Application Passwords) and set `WP_USER` / `WP_APP_PASSWORD`. Remote image URLs (`image_urls` column) need no extra credential — WooCommerce imports them itself.
4. Check it: `naijashelf login --store my-woo-store`.

### OmniMart (CSV route — recommended)

1. Set the store in `stores.yaml` with `type: omnimart`, `mode: csv`.
2. Run `naijashelf upload --store my-omnimart-store --csv products.csv` — or `naijashelf omnimart-csv --csv products.csv` — to generate `<stem>_omnimart.csv`.
3. In the OmniMart admin: Products → CSV Upload, upload the file.
4. **Important:** always download the fresh "Sample CSV" from that store's own CSV upload page and compare the columns first. The format in this tool comes from OmniMart's official 2021 demo file; v6.2/v6.3 may have changed columns, and the importer may read the `category_id`/`brand_id` columns or the trailing `category`/`brand` name columns — this is not documented publicly. Also note the CSV route only carries **one** photo URL per product; for galleries, upload images in the admin afterwards.

### Obejor-style custom admin

1. Set `base_url` / `frontend_url` in `stores.yaml`.
2. Run `naijashelf login --store obejor` — a real browser opens; log in, then press Enter in the terminal. Only the session is saved (`auth_state.json` — never share or commit it).
3. `naijashelf list-categories --store obejor` / `list-brands` copies the exact names into your CSV.
4. Upload with `--test` first, check the draft in the admin, then run the batch.

## Safety

- Passwords and API keys are never stored in the repo or the config file — they live in `.env` (git-ignored) or environment variables.
- `auth_state.json` (saved browser sessions) is git-ignored and must never be shared.
- Drafts by default. Every run writes a results CSV and a summary so you can see exactly what happened.
- The tool never deletes products.

## Project layout

```
naijashelf/            # the package
  cli.py               # commands
  config.py            # stores.yaml + .env
  models.py            # Product + canonical CSV columns
  csv_io.py            # CSV read / results / summary
  doctor.py            # CSV doctor (validate before upload)
  images.py            # download / resize / convert images
  state.py             # resume state
  uploader.py          # the run flow shared by all adapters
  adapters/
    base.py            # adapter interface
    woocommerce.py     # WooCommerce REST API
    omnimart.py        # OmniMart CSV generation + browser fallback
    obejor.py          # Playwright custom-admin automation
samples/               # fictional sample CSV + images
tests/                 # unit tests (mocked HTTP, no live calls)
reference/obejor-original/   # the original obejor_bot code, for reference only
```

## What this is NOT (Phase 1 scope)

Phase 1 is the CSV-upload tool only. Not built yet: the Jumia/Konga **links** scraper, the AI description rewriter, automatic price/stock sync, and a web UI. Those are Phase 2.

## License

MIT — see [LICENSE](LICENSE).
