import gzip
import json
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import Connection, delete, func, insert, select, update
from sqlalchemy.exc import DataError, IntegrityError

from macrotrack.catalog.__main__ import main
from macrotrack.catalog.importer import ImportResult, import_products
from macrotrack.catalog.open_food_facts import audit, valid_gtin
from macrotrack.models.product import Product
from macrotrack.models.product_source import ProductSource
from macrotrack.schemas.product import ProductCreate

ROW = {
    "code": "0012345678905",
    "product_name": " Творог  5% ",
    "brands": " Бренд ",
    "countries_tags": "en:belarus,en:russia",
    "quantity": "200 г",
    "serving_size": "",
    "data_quality_errors_tags": "",
    "energy-kcal_100g": "121",
    "proteins_100g": "17",
    "fat_100g": "5",
    "carbohydrates_100g": "2",
}


def dump(path: Path, *rows: dict[str, str]) -> Path:
    lines = ["\t".join(ROW)]
    lines.extend("\t".join((ROW | changes).values()) for changes in rows)
    data = ("\n".join(lines) + "\n").encode()
    path.write_bytes(gzip.compress(data) if path.suffix == ".gz" else data)
    return path


def test_market_and_audit_cli(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = dump(
        tmp_path / "off.csv.gz",
        {},
        {"countries_tags": "en:russia-other"},
        {"countries_tags": "en:france"},
        {"product_name": "Cheese"},
        {"code": "4006381333931", "brands": "бренд"},
        {"code": "4006381333931", "brands": "БРЕНД"},
    )
    assert main([str(path), "--country", "ru"]) == 0
    output = json.loads(capsys.readouterr().out)
    assert output["mode"] == "audit"
    counts = output["counts"]
    assert counts["scanned"] == 6
    assert counts["market"] == counts["brand"] == counts["complete_nutrition"] == 4
    assert counts["valid_gtin"] == 4
    assert counts["cyrillic_name"] == 3
    assert counts["eligible_codes"] == 2
    assert counts["unique_products"] == counts["duplicate_products"] == 1
    assert output["rejected"] == {"missing_cyrillic_name": 1, "duplicate_code": 1}


@pytest.mark.parametrize(
    ("fields", "reason"),
    [
        ({"quantity": "200 мл"}, "volume"),
        ({"serving_size": "100 ml"}, "volume"),
        ({"quantity": ""}, "ambiguous_quantity"),
        ({"quantity": "0 g"}, "ambiguous_quantity"),
        ({"code": "12345678"}, "invalid_gtin"),
        ({"energy-kcal_100g": ""}, "missing_nutrition"),
        ({"fat_100g": "NaN"}, "invalid_nutrition"),
        ({"proteins_100g": "-1"}, "invalid_nutrition"),
        ({"proteins_100g": "99"}, "invalid_nutrition"),
        ({"fat_100g": "bad"}, "invalid_nutrition"),
        ({"energy-kcal_100g": "600"}, "energy_mismatch"),
        ({"brands": "а" * 101}, "invalid_product"),
        ({"data_quality_errors_tags": "en:bad"}, "off_errors"),
    ],
)
def test_invalid_rows(tmp_path: Path, fields: dict[str, str], reason: str) -> None:
    report = audit(dump(tmp_path / "off.csv", fields))
    assert report.rejected == {reason: 1}
    assert not report.candidates


def test_conflicting_code_is_quarantined(tmp_path: Path) -> None:
    path = dump(tmp_path / "off.csv", {}, {"brands": "Другой"}, {})
    report = audit(path)
    assert report.rejected == {"conflicting_code": 3}
    assert not report.candidates


def test_zero_and_precision(tmp_path: Path) -> None:
    path = dump(
        tmp_path / "off.csv",
        {"brands": "", "carbohydrates_100g": "0", "proteins_100g": "17.005"},
    )
    product = audit(path).candidates["0012345678905"]
    assert product.brand is None
    assert product.carbs == 0 and product.protein == Decimal("17.01")
    assert product.name == "Творог 5%"
    assert not valid_gtin("00000000")


def test_input_errors(tmp_path: Path) -> None:
    path = tmp_path / "broken.csv.gz"
    path.write_bytes(b"not gzip")
    assert main([str(path), "--apply"]) == 1
    path.write_bytes(gzip.compress(b"missing\n"))
    assert main([str(path)]) == 1
    with pytest.raises(SystemExit):
        main([str(path), "--dry-run", "--apply"])
    with pytest.raises(SystemExit):
        main([str(path), "--apply", "--limit", "0"])


def test_import_and_replay(db_connection: Connection, tmp_path: Path) -> None:
    path = dump(
        tmp_path / "off.csv",
        {"brands": ""},
        {"code": "4006381333931", "brands": ""},
        {"code": "96385074"},
    )
    items = audit(path).candidates
    before = db_connection.scalar(select(func.count()).select_from(Product))
    assert before is not None
    preview = import_products(db_connection, items)
    assert preview == ImportResult(3, 0, 0, 3, 2)
    assert db_connection.scalar(select(func.count()).select_from(Product)) == before
    assert import_products(db_connection, items, apply=True, limit=1) == ImportResult(
        1, 0, 0, 1, 1
    )
    assert import_products(db_connection, items, apply=True) == ImportResult(
        3, 1, 0, 2, 1
    )
    assert import_products(db_connection, items, apply=True) == ImportResult(
        3, 3, 0, 0, 0
    )
    assert db_connection.scalar(select(func.count()).select_from(Product)) == before + 2
    source = ProductSource.__table__
    product_id = db_connection.scalar(
        select(ProductSource.product_id).where(ProductSource.external_id == ROW["code"])
    )
    assert product_id is not None
    db_connection.execute(delete(Product).where(Product.id == product_id))
    assert (
        db_connection.scalar(
            select(func.count())
            .select_from(source)
            .where(ProductSource.product_id == product_id)
        )
        == 0
    )


def test_manual_edits_and_changed_feed(
    db_connection: Connection, tmp_path: Path
) -> None:
    items = audit(dump(tmp_path / "off.csv", {})).candidates
    item = items[ROW["code"]]
    product_id = db_connection.scalar(
        insert(Product).values(**item.model_dump()).returning(Product.id)
    )
    assert import_products(db_connection, items, apply=True) == ImportResult(
        1, 0, 0, 1, 0
    )
    db_connection.execute(
        update(Product).where(Product.id == product_id).values(name="Ручная правка")
    )
    changed: dict[str, ProductCreate] = {
        ROW["code"]: item.model_copy(update={"fat": Decimal("6")})
    }
    assert import_products(db_connection, changed, apply=True) == ImportResult(
        1, 0, 1, 0, 0
    )
    assert (
        db_connection.scalar(select(Product.name).where(Product.id == product_id))
        == "Ручная правка"
    )
    with pytest.raises(IntegrityError), db_connection.begin_nested():
        db_connection.execute(
            insert(ProductSource).values(
                product_id=product_id, source="open_food_facts", external_id=ROW["code"]
            )
        )


def test_link_failure_rolls_back_products(
    db_connection: Connection, tmp_path: Path
) -> None:
    product = audit(dump(tmp_path / "off.csv", {})).candidates[ROW["code"]]
    before = db_connection.scalar(select(func.count()).select_from(Product))
    # A code wider than the provenance column fails after the product INSERT.
    with pytest.raises(DataError), db_connection.begin_nested():
        import_products(db_connection, {"1" * 65: product}, apply=True)
    assert db_connection.scalar(select(func.count()).select_from(Product)) == before


def test_off_quoted_labels(tmp_path: Path) -> None:
    path = dump(
        tmp_path / "off.csv",
        {
            "product_name": "Крекер &quot;Кокос&quot;",
            "brands": "ООО &quot;Фабрика&quot;",
        },
    )
    item = audit(path).candidates[ROW["code"]]
    assert item.name == 'Крекер "Кокос"'
    assert item.brand == 'ООО "Фабрика"'
