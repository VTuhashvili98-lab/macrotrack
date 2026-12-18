import json
from decimal import Decimal
from pathlib import Path
from zipfile import ZipFile

import pytest
from sqlalchemy import Connection, func, select, update
from sqlalchemy.orm import Session

from macrotrack.catalog.__main__ import main
from macrotrack.catalog.importer import ImportResult, import_products
from macrotrack.catalog.usda import COLUMNS, audit
from macrotrack.catalog.verify_usda import TABLE, verify
from macrotrack.models.product import Product
from macrotrack.models.product_source import ProductSource
from macrotrack.services.products import list_products


def test_bundled_selection(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--usda"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["source"] == "usda_sr_legacy"
    assert report["mode"] == "audit"
    assert report["counts"]["unique_products"] == 628
    foods = audit().candidates
    assert len(foods) == 628
    assert all(p.brand is None for p in foods.values())
    assert foods["173944"].name == "Банан"
    assert foods["173944"].carbs == Decimal("22.84")
    assert foods["169756"].calories == 365
    assert foods["169757"].calories == 130
    assert foods["171077"].calories == 120
    assert foods["171477"].calories == 165
    assert foods["173726"].calories == Decimal("86.62")


@pytest.mark.parametrize(
    "args", [["--usda", "off.csv"], ["--usda", "--country", "ru"], []]
)
def test_incompatible_inputs(args: list[str]) -> None:
    with pytest.raises(SystemExit):
        main(args)


@pytest.mark.parametrize(
    "row",
    [
        "1,Сыр,200,20,10,0",
        "2,  рис ,123,1,2,3",
        "3,Bar,20,1,1,1",
        "0,Банан,89,1,0,23",
        "4,Банан,89,,0,23",
        "5,Банан,NaN,1,0,23",
        "6,Банан,89,1,-1,23",
        "7,Банан,89,1,0,100",
        "8,Банан,89,1,0,23,extra",
        "9,Банан,89,1,0,22.841",
        "10,Банан,0,0,0,0",
        "173468,Соль,0,1,0,0",
    ],
)
def test_invalid_snapshot_is_rejected_as_a_whole(tmp_path: Path, row: str) -> None:
    path = tmp_path / "catalog.csv"
    path.write_text(
        ",".join(COLUMNS) + "\n1,Рис,130,2,0,28\n" + row + "\n", encoding="utf-8"
    )
    with pytest.raises(ValueError, match="line 3"):
        audit(path)


def test_sources_are_independent(db_connection: Connection) -> None:
    foods = audit().candidates
    same_code = {"173944": foods["169756"]}
    banana = {"173944": foods["173944"]}
    import_products(db_connection, same_code, apply=True)
    expected = ImportResult(1, 0, 0, 1, 1)
    assert import_products(db_connection, banana, source="usda_sr_legacy") == expected
    assert (
        import_products(db_connection, banana, source="usda_sr_legacy", apply=True)
        == expected
    )
    assert import_products(db_connection, same_code, apply=True) == ImportResult(
        1, 1, 0, 0, 0
    )
    db_connection.execute(
        update(Product).where(Product.name == "Банан").values(name="Правка")
    )
    assert import_products(
        db_connection, banana, source="usda_sr_legacy", apply=True
    ) == ImportResult(1, 0, 1, 0, 0)
    assert (
        db_connection.scalar(select(Product.id).where(Product.name == "Правка"))
        is not None
    )


def test_full_import_search_and_replay(db_session: Session) -> None:
    conn = db_session.connection()
    foods = audit().candidates
    expected = ImportResult(628, 0, 0, 628, 628)
    count = select(func.count()).select_from(ProductSource)
    before = conn.scalar(count)
    assert before is not None
    assert import_products(conn, foods, source="usda_sr_legacy") == expected
    assert conn.scalar(count) == before
    assert import_products(conn, foods, source="usda_sr_legacy", apply=True) == expected
    assert import_products(
        conn, foods, source="usda_sr_legacy", apply=True
    ) == ImportResult(628, 628, 0, 0, 0)
    assert conn.scalar(count) == before + 628
    all_rice = list_products(db_session, search="РИС БЕЛЫЙ ДЛИННОЗЁРНЫЙ")
    assert {p.calories for p in all_rice} == {130, 365}
    assert (
        list_products(db_session, search="рис белый длиннозёрный", limit=1, offset=1)
        == all_rice[1:]
    )


@pytest.mark.parametrize(("amount", "reason"), [("90", "mismatch"), ("89", "Missing")])
def test_verify_requires_every_nutrient(
    tmp_path: Path, amount: str, reason: str
) -> None:
    archive = tmp_path / "usda.zip"
    with ZipFile(archive, "w") as data:
        data.writestr(TABLE, f"fdc_id,nutrient_id,amount\n173944,1008,{amount}\n")
    with pytest.raises(ValueError, match=reason):
        verify(archive)


def test_one_product_can_have_both_sources(db_connection: Connection) -> None:
    banana = audit().candidates["173944"]
    import_products(db_connection, {"0012345678905": banana}, apply=True)
    result = import_products(
        db_connection, {"173944": banana}, source="usda_sr_legacy", apply=True
    )
    assert result == ImportResult(1, 0, 0, 1, 0)
    assert (
        db_connection.scalar(
            select(func.count(func.distinct(ProductSource.product_id))).where(
                ProductSource.external_id.in_(("0012345678905", "173944"))
            )
        )
        == 1
    )
