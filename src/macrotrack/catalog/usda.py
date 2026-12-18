"""Validate the curated, unbranded USDA SR Legacy release as a single unit."""

import csv
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path

from macrotrack.catalog.audit import Audit
from macrotrack.schemas.product import ProductCreate

SNAPSHOT = Path(__file__).with_name("usda_sr_legacy.csv")
COLUMNS = ["fdc_id", "name", "calories", "protein", "fat", "carbs"]


def audit(path: Path = SNAPSHOT) -> Audit:
    report = Audit()
    names: set[str] = set()
    with path.open(encoding="utf-8", newline="") as stream:
        rows = csv.reader(stream, strict=True)
        try:
            if next(rows, None) != COLUMNS:
                raise ValueError("Unexpected USDA header")
            for code, name, kcal, protein, fat, carbs in rows:
                if (
                    not re.fullmatch(r"[1-9][0-9]{0,17}", code)
                    or code in report.candidates
                ):
                    raise ValueError("Invalid or duplicate FDC ID")
                item = ProductCreate(
                    name=name,
                    calories=Decimal(kcal),
                    protein=Decimal(protein),
                    fat=Decimal(fat),
                    carbs=Decimal(carbs),
                )
                key = item.name.lower()
                if key in names or not re.search("[а-яё]", key):
                    raise ValueError("Duplicate or missing Russian name")
                macros = item.protein + item.fat + item.carbs
                # The verified salt and baking soda records contain explicit zeros.
                if item.calories == 0 and (code not in {"173468", "175040"} or macros):
                    raise ValueError("Unexpected zero energy")
                if item.calories > 900 or macros > 100:
                    raise ValueError("Nutrients outside the catalog bounds")
                names.add(key)
                report.candidates[code] = item
        except (ValueError, InvalidOperation, csv.Error) as exc:
            raise ValueError(
                f"Invalid USDA snapshot at line {rows.line_num}: {exc}"
            ) from exc
    if not names:
        raise ValueError("Empty USDA snapshot")
    report.counts.update(
        scanned=len(names), eligible_codes=len(names), unique_products=len(names)
    )
    return report
