"""Check the bundled values against a local copy of the USDA SR Legacy CSV ZIP."""

import argparse
import csv
from decimal import ROUND_HALF_UP, Decimal
from io import TextIOWrapper
from pathlib import Path
from zipfile import ZipFile

from macrotrack.catalog.usda import audit

TABLE = "FoodData_Central_sr_legacy_food_csv_2018-04/food_nutrient.csv"


def verify(archive: Path) -> int:
    foods = audit().candidates
    pending = {
        (code, nutrient): value
        for code, item in foods.items()
        for nutrient, value in (
            ("1008", item.calories),
            ("1003", item.protein),
            ("1004", item.fat),
            ("1005", item.carbs),
        )
    }
    with (
        ZipFile(archive) as data,
        data.open(TABLE) as raw,
        TextIOWrapper(raw, encoding="utf-8-sig") as stream,
    ):
        for row in csv.DictReader(stream):
            key = row["fdc_id"], row["nutrient_id"]
            if key not in pending:
                continue
            amount = Decimal(row["amount"]).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            if amount != pending.pop(key):
                raise ValueError(f"USDA nutrient mismatch for {key}")
    if pending:
        raise ValueError(f"Missing USDA value for {next(iter(pending))}")
    return len(foods)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    print(
        f"Verified all four nutrients for {verify(parser.parse_args().archive)} products"
    )
