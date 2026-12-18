"""Read the official tab-separated Open Food Facts bulk export."""

import gzip
import re
from collections import Counter
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path

from pydantic import ValidationError

from macrotrack.schemas.product import ProductCreate

NUTRIENTS = ("energy-kcal_100g", "proteins_100g", "fat_100g", "carbohydrates_100g")
REQUIRED = {
    "code",
    "product_name",
    "brands",
    "countries_tags",
    "quantity",
    "data_quality_errors_tags",
    *NUTRIENTS,
}
MASS = re.compile(r"\d+(?:[.,]\d+)?\s*(?:kg|g|кг|гр?\.?)", re.I)
VOLUME = re.compile(r"\d\s*(?:ml|cl|l|мл|л)\b", re.I)
CYRILLIC = re.compile("[А-Яа-яЁё]")
GTIN = re.compile(r"(?:[0-9]{8}|[0-9]{12,14})")


@dataclass
class Audit:
    counts: Counter[str] = field(default_factory=Counter)
    rejected: Counter[str] = field(default_factory=Counter)
    candidates: dict[str, ProductCreate] = field(default_factory=dict)


def valid_gtin(code: str) -> bool:
    if not GTIN.fullmatch(code) or not code.strip("0"):
        return False
    total = sum(int(c) * (3 if i % 2 else 1) for i, c in enumerate(reversed(code)))
    return total % 10 == 0


type Identity = tuple[str, str | None, Decimal, Decimal, Decimal, Decimal]


def identity(product: ProductCreate) -> Identity:
    return (
        product.name.lower(),
        product.brand.lower() if product.brand else None,
        product.calories,
        product.protein,
        product.fat,
        product.carbs,
    )


def _product(row: dict[str, str], counts: Counter[str]) -> ProductCreate | str:
    name = row.get("product_name_ru") or row["product_name"]
    code = row["code"]
    values = [row[key] for key in NUTRIENTS]
    russian = bool(CYRILLIC.search(name))
    barcode = valid_gtin(code)
    counts["cyrillic_name"] += russian
    counts["brand"] += bool(row["brands"])
    counts["code"] += bool(code)
    counts["valid_gtin"] += barcode
    counts["complete_nutrition"] += all(values)
    counts["off_errors"] += bool(row["data_quality_errors_tags"])

    if not russian:
        return "missing_cyrillic_name"
    if not barcode:
        return "invalid_gtin"
    if not all(values):
        return "missing_nutrition"
    if row["data_quality_errors_tags"]:
        return "off_errors"
    # OFF calls both 100 g and 100 ml fields "_100g". Only take simple
    # mass-labelled packs and exclude conflicting volume-based servings.
    if VOLUME.search(row["quantity"]) or VOLUME.search(row.get("serving_size", "")):
        return "volume"
    quantity = row["quantity"]
    if not MASS.fullmatch(quantity) or not re.search(r"[1-9]", quantity):
        return "ambiguous_quantity"
    try:
        numbers = [Decimal(v) for v in values]
        if not all(n.is_finite() and 0 <= n <= 900 for n in numbers):
            return "invalid_nutrition"
        kcal, protein, fat, carbs = [
            n.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) for n in numbers
        ]
        if protein + fat + carbs > 100 or not (kcal or protein or fat or carbs):
            return "invalid_nutrition"
        estimate = 4 * (protein + carbs) + 9 * fat
        if abs(estimate - kcal) > max(Decimal(30), kcal * Decimal("0.25")):
            return "energy_mismatch"
        return ProductCreate(
            name=name,
            brand=row["brands"] or None,
            calories=kcal,
            protein=protein,
            fat=fat,
            carbs=carbs,
        )
    except InvalidOperation:
        return "invalid_nutrition"
    except ValidationError:
        return "invalid_product"


def audit(path: Path, country: str = "ru") -> Audit:
    tag = "en:russia" if country == "ru" else country
    if not re.fullmatch(r"en:[a-z][a-z-]*", tag):
        raise ValueError("Expected ru or an OFF country tag such as en:france")
    report = Audit()
    counts = report.counts
    conflicts: set[str] = set()
    with (
        gzip.open(path, "rt", encoding="utf-8-sig")
        if path.suffix == ".gz"
        else path.open(encoding="utf-8-sig")
    ) as stream:
        header = stream.readline().rstrip("\r\n").split("\t")
        missing = REQUIRED.difference(header)
        if missing:
            raise ValueError(f"Missing OFF columns: {sorted(missing)}")
        keys = REQUIRED | {"serving_size", "product_name_ru"}
        columns = {k: header.index(k) for k in keys if k in header}
        for line in stream:
            counts["scanned"] += 1
            # Avoid splitting hundreds of columns for other markets.
            if tag not in line:
                continue
            fields = line.rstrip("\r\n").split("\t")
            if len(fields) != len(header):
                counts["malformed_matching_lines"] += 1
                continue
            if tag not in fields[columns["countries_tags"]].split(","):
                continue
            counts["market"] += 1
            row = {k: fields[i].strip() for k, i in columns.items()}
            product = _product(row, counts)
            if isinstance(product, str):
                report.rejected[product] += 1
                continue
            code = row["code"]
            if code in conflicts:
                report.rejected["conflicting_code"] += 1
                continue
            previous = report.candidates.get(code)
            if previous is None:
                report.candidates[code] = product
            elif identity(previous) == identity(product):
                report.rejected["duplicate_code"] += 1
            else:
                del report.candidates[code]
                conflicts.add(code)
                report.rejected["conflicting_code"] += 2

    counts["eligible_codes"] = len(report.candidates)
    counts["unique_products"] = len({identity(p) for p in report.candidates.values()})
    counts["duplicate_products"] = counts["eligible_codes"] - counts["unique_products"]
    return report
