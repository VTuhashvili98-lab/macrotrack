from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import Connection


def test_search_migration_preserves_references_and_edits(
    db_connection: Connection,
) -> None:
    revision = ScriptDirectory.from_config(Config("alembic.ini")).get_revision(
        "e5b9a26173cb"
    )
    assert revision is not None
    sql = db_connection.exec_driver_sql
    with Operations.context(MigrationContext.configure(db_connection)):
        revision.module.downgrade()
        old = "Гречка обжаренная варёная"
        pid = sql(
            "INSERT INTO products(name,calories,protein,fat,carbs) VALUES (%s,92,3.38,0.62,19.94) RETURNING id",
            (old,),
        ).scalar_one()
        sql(
            "INSERT INTO product_sources(product_id, source, external_id) VALUES (%s,'usda_sr_legacy','170686')",
            (pid,),
        )
        uid = sql(
            "INSERT INTO users (username,password_hash) VALUES ('catalog_migration','unused') RETURNING id"
        ).scalar_one()
        sql(
            "INSERT INTO favorite_products(user_id,product_id) VALUES (%s,%s)",
            (uid, pid),
        )
        recipe = sql(
            "INSERT INTO recipes(user_id,name,cooked_weight_grams) VALUES (%s,'Каша',100) RETURNING id",
            (uid,),
        ).scalar_one()
        sql(
            "INSERT INTO recipe_ingredients(recipe_id,product_id,grams) VALUES (%s,%s,100)",
            (recipe, pid),
        )
        sql(
            """INSERT INTO food_entries(user_id, product_id, product_name, grams, eaten_at,
             calories_per_100g,protein_per_100g,fat_per_100g,carbs_per_100g)
             VALUES (%s,%s,%s,100,now(),92,3.38,0.62,19.94)""",
            (uid, pid, old),
        )
        revision.module.upgrade()
        assert sql(
            """SELECT p.name,e.product_name,e.calories_per_100g
              FROM products p JOIN food_entries e ON e.product_id=p.id
              JOIN favorite_products f ON f.product_id=p.id
              JOIN recipe_ingredients r ON r.product_id=p.id
              WHERE p.id=%s""",
            (pid,),
        ).one() == ("Гречка варёная", old, 92)
        revision.module.downgrade()
        assert sql("SELECT name FROM products WHERE id=%s", (pid,)).scalar_one() == old
        sql("UPDATE products SET calories=99 WHERE id=%s", (pid,))
        revision.module.upgrade()
        assert sql("SELECT name,calories FROM products WHERE id=%s", (pid,)).one() == (
            old,
            99,
        )


def test_off_cleanup_skips_collisions_and_manual_rows(
    db_connection: Connection,
) -> None:
    revision = ScriptDirectory.from_config(Config("alembic.ini")).get_revision(
        "e5b9a26173cb"
    )
    assert revision is not None
    sql = db_connection.exec_driver_sql
    with Operations.context(MigrationContext.configure(db_connection)):
        revision.module.downgrade()
        labels = [
            "Рис &quot;А&quot;",
            'Рис "А"',
            "Рис &quot;Б&quot;",
            "Рис &quot;В&quot;",
        ]
        ids = [
            sql(
                "INSERT INTO products(name,calories,protein,fat,carbs) VALUES (%s,100,1,2,3) RETURNING id",
                (label,),
            ).scalar_one()
            for label in labels
        ]
        for pid in [ids[0], ids[2]]:
            sql(
                "INSERT INTO product_sources(product_id,source,external_id) VALUES (%s,'open_food_facts',%s)",
                (pid, str(pid)),
            )
        revision.module.upgrade()
        assert sql(
            "SELECT name FROM products WHERE id=ANY(%s) ORDER BY id", (ids,)
        ).scalars().all() == [labels[0], labels[1], 'Рис "Б"', labels[3]]
