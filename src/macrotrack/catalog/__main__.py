"""Audit an OFF dump or the bundled USDA catalog by default. Only --apply can change the catalog."""

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from sqlalchemy.exc import SQLAlchemyError

from macrotrack.catalog import usda
from macrotrack.catalog.importer import CatalogSource, import_products
from macrotrack.catalog.open_food_facts import audit


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument(
        "--usda",
        action="store_true",
        help="Bundled Russian-language USDA SR Legacy selection",
    )
    inputs.add_argument(
        "file", nargs="?", type=Path, help="OFF tab-separated .csv or .csv.gz"
    )
    parser.add_argument("--country", help="ru or an OFF tag (en:russia)")
    parser.add_argument("--limit", type=int, help="Maximum eligible codes to compare")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="Preview against the DB")
    mode.add_argument("--apply", action="store_true", help="Commit new rows to the DB")
    args = parser.parse_args(argv)
    if args.limit is not None and (args.limit < 1 or not (args.apply or args.dry_run)):
        parser.error("--limit requires a positive integer and --dry-run or --apply")
    if args.usda and args.country is not None:
        parser.error("--country only applies to OFF dumps")
    try:
        source: CatalogSource = "usda_sr_legacy" if args.usda else "open_food_facts"
        country = args.country if args.country is not None else "ru"
        report = usda.audit() if args.usda else audit(args.file, country)
        output: dict[str, object] = {
            "source": source,
            "counts": report.counts,
            "rejected": report.rejected,
            "mode": "audit",
        }
        if not args.usda:
            output["country"] = country
        if args.apply or args.dry_run:
            from macrotrack.database import engine

            output["mode"] = "apply" if args.apply else "dry-run"
            output["database"] = engine.url.database
            with engine.begin() as connection:
                result = import_products(
                    connection,
                    report.candidates,
                    source=source,
                    apply=args.apply,
                    limit=args.limit,
                )
            output["import"] = asdict(result)
    except (ValueError, OSError, EOFError) as exc:
        print(f"Catalog audit failed: {exc}", file=sys.stderr)
        return 1
    except SQLAlchemyError as exc:
        print(f"Catalog transaction failed: {type(exc).__name__}", file=sys.stderr)
        return 1
    print(json.dumps(output, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
