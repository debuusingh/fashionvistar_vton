from app.db import connect
from scripts import manage


def test_migrate_adds_missing_columns_to_old_tables(client):
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute("ALTER TABLE products DROP COLUMN product_type")
            cur.execute("ALTER TABLE categories DROP COLUMN sort_order")
        conn.commit()
    finally:
        conn.close()

    manage.migrate()
    manage.seed(include_myntra=True)
    assert client.get("/products/FV-M1").json()["type"] == "Formal Shirt"
