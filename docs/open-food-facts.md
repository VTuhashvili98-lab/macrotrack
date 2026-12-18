# Open Food Facts catalog

The CLI reads the [Open Food Facts bulk export](https://world.openfoodfacts.org/data)
as UTF-8 tab-separated text, optionally gzip-compressed. This avoids a Parquet
dependency and per-product HTTP calls. Download the food file once per snapshot
(about 1.6 GB compressed in December 2026). Keep it in the ignored
`catalog-data/` folder. The application does not download data on startup.

The importer decodes `&quot;` in product names and brands. See the
[search migration](catalog-search.md) for existing records and rollback limits.

## Local operation

Run from the repository root. Use the same file for preview and apply.
The download uses a temporary name so a failed transfer cannot replace a good file.

```bash
mkdir -p catalog-data
curl -fL --retry 3 https://world.openfoodfacts.org/data/en.openfoodfacts.org.products.csv.gz -o catalog-data/products.csv.gz.part && mv catalog-data/products.csv.gz.part catalog-data/products.csv.gz
uv run python -m macrotrack.catalog catalog-data/products.csv.gz --country ru
```

The default JSON audit does not load database settings. It reads the entire file
line by line and retains eligible codes for one market in memory. Use `ru`
(default) or a canonical country tag such as `en:russia`. This selects countries
of sale. The Cyrillic name filter still applies for other markets.

For a database comparison, configure the usual PostgreSQL settings, migrate
the target and confirm the database name in the preview. Make a backup before
applying to a populated installation.

```bash
uv run alembic upgrade head
uv run python -m macrotrack.catalog catalog-data/products.csv.gz --dry-run --limit 1000
uv run python -m macrotrack.catalog catalog-data/products.csv.gz --apply --limit 1000
uv run python -m macrotrack.catalog catalog-data/products.csv.gz --dry-run
uv run python -m macrotrack.catalog catalog-data/products.csv.gz --apply
```

Only `--apply` writes catalog rows. `--dry-run` uses a session-local temporary
table and requires TEMP permission. Both modes support `--limit` on eligible
external codes in file order. Scanning still finishes first to detect conflicting
rows later in the file. Multiple codes can describe one product.

## Interpreting the audit

- `scanned` counts data lines. `market` requires an exact country tag.
  Malformed lines containing the tag are counted separately.
- Coverage counters overlap. `cyrillic_name` is a script heuristic, not language
  verification. `complete_nutrition` measures the presence of all four fields
  before numeric checks. `valid_gtin` checks length and checksum only.
- `rejected` records one exclusion reason per rejected market row. Require
  a Cyrillic name, a nonzero GTIN-8/12/13/14 and no OFF quality errors.
  Never substitute zero for missing kcal, protein, fat or carbohydrate.
- OFF [uses the same suffix](https://world.openfoodfacts.org/data/data-fields.txt)
  for values per 100 g and 100 ml. A simple positive mass on the pack (g/kg or
  Russian equivalents) is a proxy for weight-based nutrition. Exclude volume
  servings, liquids labelled by volume, missing quantities and multipacks.
  Inspect borderline products against their labels before publishing. Package
  weight alone cannot establish the nutritional basis with certainty.
- Use kcal directly. Round decimals half up to two places. Exclude non-finite,
  negative, all-zero and out-of-range values, totals above 100 g or 900 kcal,
  and energy deviations above the greater of 30 kcal and 25% of stated energy
  using 4/9/4 kcal per gram of protein/fat/carbohydrate. These conservative
  heuristics can exclude legitimate products. Validate with ProductCreate.
- Conflicting eligible rows for one code quarantine that code. `eligible_codes`
  counts remaining codes. `unique_products` estimates distinct identities in
  Python. PostgreSQL collation and the existing catalog determine actual inserts.

## Storage and recovery

Migration `d17b3ce49102` adds a unique (source, external_id) pair, a product
foreign key and first import time. Codes remain strings with leading zeros.
Deleting a product cascades its links. Reimport can recreate a deleted product.
Downgrading drops provenance only, so back it up if you need to retain links.

The importer stages batches of 500 in one transaction. During apply it locks
catalog writes while matching and inserting. Reads can continue. Run during
low traffic. A failure rolls back both products and links. The importer never
updates existing cards, diary entries or recipes. A matching manual product
can receive a source link without changing its fields. Known codes with a
changed identity are counted as conflicts and skipped. Investigate changes
manually. Replaying the same snapshot should yield zero new products and links.

## Attribution and reuse

Contains information from [Open Food Facts](https://world.openfoodfacts.org/),
available under the [Open Database License 1.0](https://opendatacommons.org/licenses/odbl/1-0/).
Keep attribution visible beside public catalog data. Before public use, provide
the derivative catalog under compatible share-alike terms and offer a machine-
readable copy or the changes required by ODbL sections 4.3–4.6. Keep private
user data out of catalog exports. Images are outside this import.
