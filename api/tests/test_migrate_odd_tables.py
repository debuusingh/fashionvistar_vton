from app.db import connect
from scripts import manage
from tests.test_migrate import LEGACY_TABLES


def test_seed_survives_odd_legacy_child_tables(client):
    """products_size without sort_order and child tables with extra NOT NULL
    columns used to fail the seed, which rolled back every site photo."""
    from tests.conftest import drop_all_tables

    drop_all_tables()
    conn = connect()
    try:
        with conn.cursor() as cur:
            for ddl in LEGACY_TABLES:
                cur.execute(ddl)
            cur.execute(
                "CREATE TABLE products_image (id INT(2), product_id INT(8), image_url VARCHAR(120), "
                "is_primary INT(1), created_at VARCHAR(19) NOT NULL)"
            )
            cur.execute(
                "CREATE TABLE products_size (id INT(2), product_id INT(8), size VARCHAR(10), stock INT NOT NULL)"
            )
        conn.commit()
    finally:
        conn.close()

    try:
        from app.main import run_startup_migrations

        run_startup_migrations()
        men = client.get("/products", params={"category": "men", "tryon": "true"}).json()["data"]
        assert len(men) == 7 and all(p["image_url"] for p in men)
        assert client.get("/products/37014679").json()["sizes"] == ["Onesize"]
    finally:
        drop_all_tables()
        manage.migrate()
        manage.seed(include_myntra=True)
