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


# The live Hostinger database (Dec 2026) was built from a CSV import:
# no primary keys or AUTO_INCREMENT, product_id stored as INT, short VARCHARs,
# dates as text, and users.id as BIGINT UNSIGNED.
LEGACY_TABLES = [
    """CREATE TABLE brands (brand_id INT(2), name VARCHAR(23), slug VARCHAR(23), logo_url VARCHAR(10),
        is_active INT(1), created_at VARCHAR(19), updated_at VARCHAR(19))""",
    """CREATE TABLE products (id INT(2), product_id INT(8), name VARCHAR(63), brand_id INT(2),
        category_id INT(1), price INT(4), mrp INT(4), discount_percent INT(4), rating DECIMAL(10,9),
        rating_count INT(4), in_stock INT(1), is_sponsored INT(1), tryon_supported INT(1), is_active INT(1),
        product_url VARCHAR(115), scraped_at VARCHAR(19), created_at VARCHAR(19), updated_at VARCHAR(19))""",
    """CREATE TABLE users (id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY, name VARCHAR(150),
        email VARCHAR(255) UNIQUE, phone VARCHAR(20), avatar_url TEXT, is_active TINYINT(1) DEFAULT 1,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP, updated_at DATETIME NULL)""",
    """CREATE TABLE auth_identities (id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY, user_id BIGINT UNSIGNED,
        provider VARCHAR(20), provider_user_id VARCHAR(255), credential_hash VARCHAR(255),
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP)""",
    """CREATE TABLE product_clicks (id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY, product_id VARCHAR(50),
        user_id BIGINT UNSIGNED, session_id VARCHAR(100), clicked_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        converted TINYINT(1) DEFAULT 0, conversion_value DECIMAL(10,2), converted_at DATETIME)""",
]


def test_migrate_upgrades_csv_imported_legacy_tables(client):
    from tests.conftest import drop_all_tables

    drop_all_tables()
    conn = connect()
    try:
        with conn.cursor() as cur:
            for ddl in LEGACY_TABLES:
                cur.execute(ddl)
            cur.execute("INSERT INTO brands VALUES (1, 'ZWERLON', 'zwerlon', NULL, 1, '2026-05-28 06:53:38', NULL)")
            cur.execute(
                "INSERT INTO products VALUES (1, 37014679, 'ZWERLON Women Floral Printed Flared Maxi Skirts', 1, 1,"
                " 398, 1999, 1601, 4.161290169, 310, 0, 0, NULL, 1, 'https://www.myntra.com/x', "
                "'2026-05-28 06:53:38', '2026-05-28 06:53:38', NULL)"
            )
        conn.commit()
    finally:
        conn.close()

    try:
        manage.migrate()
        manage.migrate()  # running it again must be harmless
        manage.seed(include_myntra=True)

        r = client.get("/products", params={"category": "men", "tryon": "true", "sort": "featured"})
        assert r.status_code == 200, r.text
        assert r.json()["pagination"]["total"] == 7
        assert client.get("/tryon-models").status_code == 200

        legacy = client.get("/products/37014679").json()
        assert legacy["brand"] == "ZWERLON"
        # The owner's existing product is left exactly as it was (the Myntra
        # seed only adds products that are missing).
        assert legacy["price"] == 398 and legacy["tryon_supported"] is False
        assert legacy["image_url"] is None
        assert client.get("/products").json()["pagination"]["total"] == 68  # no duplicates

        # Sign-up works with the BIGINT users table (no foreign key type clash).
        signup = client.post("/auth/signup", json={"email": "legacy@example.com", "password": "pass-1234", "name": "L"})
        assert signup.status_code == 200
        token = signup.json()["access_token"]
        assert client.get("/users/me", headers={"Authorization": f"Bearer {token}"}).status_code == 200
    finally:
        drop_all_tables()
        manage.migrate()
        manage.seed(include_myntra=True)


def test_seed_if_needed_leaves_existing_data_alone(client, db_cursor, capsys):
    db_cursor.execute("UPDATE products SET price = 777 WHERE product_id = 'FV-M1'")
    db_cursor.connection.commit()
    try:
        manage.main(["seed", "--myntra", "--if-needed"])
        assert "already seeded" in capsys.readouterr().out
        assert client.get("/products/FV-M1").json()["price"] == 777
    finally:
        db_cursor.execute("UPDATE products SET price = 899 WHERE product_id = 'FV-M1'")


def test_api_startup_migrates_and_seeds_an_empty_database(client):
    from fastapi.testclient import TestClient

    from app.main import app
    from tests.conftest import drop_all_tables

    drop_all_tables()
    try:
        with TestClient(app) as started:  # runs the startup hook
            # The live site shows the owner's products (here: the Myntra items),
            # not the 18 demo outfits.
            r = started.get("/products", params={"gender": "women", "has_image": "true"})
            assert r.status_code == 200 and r.json()["pagination"]["total"] == 50
            assert started.get("/products", params={"gender": "men"}).json()["pagination"]["total"] == 0
            assert started.get("/products/FV-M1").status_code == 404
            assert started.get("/tryon-models").json()["data"]
    finally:
        drop_all_tables()
        manage.migrate()
        manage.seed(include_myntra=True)


def test_startup_survives_an_unreachable_database(monkeypatch, caplog):
    import app.main as main
    from scripts import manage as m

    def boom():
        raise RuntimeError("no database")

    monkeypatch.setattr(m, "migrate", boom)
    main.run_startup_migrations()
    assert "Startup migration failed: no database" in caplog.text


def test_int_product_id_in_image_table_is_repaired(client):
    """Live bug (Dec 2026): products_image.product_id was INT, so every site
    product's photo was stored as product 0 and all cards showed one photo."""
    from tests.conftest import drop_all_tables

    drop_all_tables()
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute("SET SESSION sql_mode = 'NO_ENGINE_SUBSTITUTION'")  # Hostinger-style, not strict
            for ddl in LEGACY_TABLES:
                cur.execute(ddl)
            cur.execute("CREATE TABLE products_image (id INT(2), product_id INT(8), image_url VARCHAR(120), is_primary INT(1))")
            cur.execute("CREATE TABLE products_size (id INT(2), product_id INT(8), size VARCHAR(10), sort_order INT(2))")
            cur.execute("INSERT INTO brands VALUES (1, 'ZWERLON', 'zwerlon', NULL, 1, NULL, NULL)")
            cur.execute(
                "INSERT INTO products VALUES (1, 99999999, 'Skirt', 1, 1, 398, 1999, 0, 4.1, 3, 1, 0, 0, 1,"
                " NULL, NULL, NULL, NULL)"
            )
            cur.execute("INSERT INTO products_image VALUES (1, 99999999, 'https://cdn.example/skirt.jpg', 1)")
            # What the old seed left behind: site photos squashed onto product 0.
            cur.execute("INSERT INTO products_image VALUES (2, 0, 'products/women/dress11.jpg', 1)")
            cur.execute("INSERT INTO products_size VALUES (1, 99999999, '28', 0), (1, 99999999, '28', 0)")
        conn.commit()
    finally:
        conn.close()

    try:
        manage.migrate()
        manage.seed(include_myntra=True)
        manage.migrate()  # second run: nothing to redo

        men = client.get("/products", params={"category": "men", "tryon": "true", "sort": "featured"}).json()["data"]
        women = client.get("/products", params={"category": "women", "tryon": "true", "sort": "featured"}).json()["data"]
        images = [p["image_url"] for p in men + women]
        assert len(images) == 18 and len(set(images)) == 18
        assert men[0]["image_url"].endswith("/media/products/men/shirt1.jpg")

        skirt = client.get("/products/99999999").json()
        assert skirt["images"][0] == "https://cdn.example/skirt.jpg"
        assert skirt["sizes"] == ["28"]
    finally:
        drop_all_tables()
        manage.migrate()
        manage.seed(include_myntra=True)


def _set_active(product_id, value):
    conn = manage.connect()
    try:
        with conn.cursor() as cur:
            cur.execute("UPDATE products SET is_active = %s WHERE product_id = %s", (value, product_id))
            cur.execute("SELECT is_active FROM products WHERE product_id = %s", (product_id,))
            row = cur.fetchone()
        conn.commit()
        return row["is_active"]
    finally:
        conn.close()


def test_startup_keeps_products_the_owner_switched_on(client):
    """Re-activating a hidden product in the DB must survive an API restart."""
    from app import main

    _set_active("FV-M1", 1)
    main.run_startup_migrations()
    conn = manage.connect()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT is_active FROM products WHERE product_id = 'FV-M1'")
            assert cur.fetchone()["is_active"] == 1
    finally:
        conn.close()
