# Catalog search and coverage audit

## What changed for users

Both the product list and the authenticated user's favorites rank matches
in PostgreSQL before applying limit and offset. Without a query the original
name and ID order is unchanged.

| Query | First results on the audited copy |
| --- | --- |
| рис | Рис белый длиннозёрный варёный, Рис белый длиннозёрный сухой |
| рис вареный or варёный рис | Рис белый длиннозёрный варёный, Рис белый круглозёрный варёный |
| гречка | Гречка варёная, Гречка сухая |
| отварная гречка | Гречка варёная |
| томатный соус | Томатный соус, Томатный соус без добавления соли |

Use the cooked weight with a cooked entry. To log buckwheat and tomato sauce
separately, enter their individual weights in grams. Prepared dishes remain
available by name or brand.

## Matching and order

- All whitespace-separated terms must match across name and brand in any
  order. Case and the Russian е/ё distinction are ignored. Alphanumeric terms
  match word prefixes. A GIN expression index uses the simple PostgreSQL
  text search configuration so short words are retained.
- A small set of Russian word families covers forms such as яйца/яйцо,
  картошка/картофель and варёная/отварная. Other terms use their original
  prefixes. There is no general spell correction, transliteration or full
  morphological analysis. A prefix can still match a longer word.
- Punctuation in a term is literal, including %, underscore and slash.
  A term like 3,2% must use the punctuation in the label.
- Exact name and then exact brand take priority. Next come matches of the
  entire phrase at word boundaries or a complete query word at the start of
  the name. Within a tier, prefer USDA links, then a leading word, then a
  leading phrase, then unbranded products. Lowercased name and ID break ties.
  For example, рис matches рисовый but skips пористый and Кристалл.

## Audit and rollout

On a disposable copy of 3,784 products, the old substring query for рис
returned 94 rows. The new query returned 77 after import. Рис вареный went
from zero to eight matches and томатный соус from zero to two. Counts depend
on the local catalog.

1. Apply Alembic revision `e5b9a26173cb` during a quiet period. It locks
   product writes while updating labels and building the index. It renames
   five USDA products only when ID, source, original label, null brand and
   nutrients still match. It decodes `&quot;` on OFF-linked names and brands
   (234 affected products on the copy). Identity collisions are skipped.
   Product IDs, recipe links, favorites and recorded diary snapshots stay intact.
2. Preview and apply the [USDA import](generic-food-catalog.md). All 600
   existing IDs and nutrient values were retained. The 28 additions include
   sauces, chicken, dairy and pantry ingredients. All 628 normalized names
   were distinct. The offline verifier matched all 2,512 nutrient values
   against SR Legacy. This checks numeric data, not translation accuracy.
3. Repeat the preview. The copy reached 3,812 products. USDA reported 628
   unchanged codes and OFF reported 3,203 on the same Russian export. Both
   previews had zero conflicts and zero new products. No OFF reload is needed.

Downgrade drops the index and reverses the five renames where safe. It keeps
decoded quotes because the original encoding cannot be inferred. Imported
products are retained. Back up the catalog first if exact text restoration
is required.

## Local timing sample

Run `uv run python -m benchmarks.catalog` with PostgreSQL. Each scenario
uses 50 sequential calls after five warm-ups. These p95 times in milliseconds
are one local sample, excluding HTTP. They are not a capacity guarantee.

| Scenario | Original (3,784) | Migrated copy (3,812) |
| --- | ---: | ---: |
| First page | 0.49 | 0.54 |
| Last page | 6.48 | 6.21 |
| рис | 2.37 | 1.31 |
| Maxler | 2.84 | 1.14 |
| No matches | 4.25 | 5.91 |

The no-match case was slower in this run. Compare plans and repeat measurements
with production-sized data before changing index or ranking strategy.
