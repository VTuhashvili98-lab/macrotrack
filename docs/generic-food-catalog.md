# Generic foods

MacroTrack includes [628 curated products](../src/macrotrack/catalog/usda_sr_legacy.csv)
from the April 2018 [USDA FoodData Central SR Legacy release](https://fdc.nal.usda.gov/download-datasets/).
This fixed reference covers 17 USDA categories. It is a selection of common foods
and ingredients with Russian display names. Values are averages for the specified
food and preparation. Use a branded label when the actual recipe differs.

## Operator commands

Apply Alembic revision `e5b9a26173cb` before importing. It updates existing
labels and adds a [search index](catalog-search.md). Operators upgrading from
600 foods should run the import again to add the 28 new foods. The bundled
snapshot works offline.

```bash
uv run python -m macrotrack.catalog --usda
uv run python -m macrotrack.catalog --usda --dry-run
uv run python -m macrotrack.catalog --usda --apply
uv run python -m macrotrack.catalog --usda --dry-run
```

The first command validates the entire bundled CSV without connecting to the DB.
Review the target database and planned counts from the preview before applying.
Use `--limit 100` with either database mode for a pilot. A later full import
recognizes previously linked IDs. On an unchanged database the final preview
reports 628 unchanged codes, zero conflicts, zero new links and zero new products.
The positional OFF file and `--country` apply only to the [OFF workflow](open-food-facts.md).

## Data and identity

- Each FDC ID identifies a specific entry under `usda_sr_legacy`. It is not a
  barcode. Brand is null. Distinct preparation states have distinct names.
- All values describe 100 g of edible food in the listed state. Weigh cooked
  rice against the cooked entry. Do not convert a dry weight to a cooked one
  using a fixed factor. For example, FDC 169756 and 169757 give 365 and
  130 kcal respectively for dry and cooked white long-grain rice.
- Гречка сухая and Гречка варёная refer to roasted buckwheat groats before
  and after cooking (170685 and 170686). Enter sauce separately when weighing
  ingredients separately. Cream and sour cream labels round fat percentages
  for display. Calculations use the full stored values.
- Only salt and baking soda (173468 and 175040) may have all four nutrients
  explicitly set to zero. Missing values are invalid.
- The source fields are energy (1008, kcal), protein (1003, g), total lipid
  (1004, g) and carbohydrate by difference (1005, g, including fiber).
  Preserve USDA energy and round half up to two decimals. A simple 4/9/4
  estimate can differ, especially for high-fiber foods.
- An invalid row, duplicate identifier or repeated normalized name stops the
  entire import before a DB connection. Valid rows use the shared transactional
  importer. An exact product match reuses the existing card. Changed identity
  for a known ID is counted as a conflict and skipped. No existing fields are
  overwritten. Removing a row from the CSV does not delete a local product.
- A new source link is independent of any Open Food Facts link. Importing USDA
  does not change the license obligations for the separate OFF data.

## Reproducing the nutrient check

Source credit — U.S. Department of Agriculture, Agricultural Research Service,
FoodData Central, SR Legacy, April 2018. [USDA data terms](https://fdc.nal.usda.gov/api-guide/)
are CC0. The Russian labels are project translations. Review the USDA description
in `food.csv` for each selected `fdc_id` when changing a label. The verifier
checks all four numeric values per ID against the original nutrient table.

```bash
mkdir -p catalog-data
curl -fL https://fdc.nal.usda.gov/fdc-datasets/FoodData_Central_sr_legacy_food_csv_2018-04.zip -o catalog-data/usda.zip
uv run python -m macrotrack.catalog.verify_usda catalog-data/usda.zip
```

The reviewed ZIP has SHA-256
`b80817294b8850530aaedf2e515c02593b1824f763a0ff356e5c2081643e6fd0`.
The archive stays outside Git. CI exercises the snapshot offline.

## Search measurements

Run `uv run python -m benchmarks.catalog` on a populated database. It calls
the product service sequentially with 20 rows per page, discards five warm-up
calls and reports the median and p95 of 50 calls per scenario. Results include
SQL and Python model construction. They exclude HTTP, authentication and
concurrent traffic. Compare on the same machine with similar background load.
