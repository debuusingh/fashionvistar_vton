from app.db import connect
from scripts import manage


def test_csv_categories_with_blank_parent_ids(client):
    """Live bug: categories.parent_category_id was text with '' for top-level
    rows, so /categories failed with a 500."""
    from tests.conftest import drop_all_tables

    drop_all_tables()
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "CREATE TABLE categories (category_id INT(1), name VARCHAR(20), slug VARCHAR(20), "
                "parent_category_id VARCHAR(10), is_active INT(1))"
            )
            cur.execute("INSERT INTO categories VALUES (1, 'Women', 'women', '', 1), (2, 'Palazzos', 'palazzos', '1', 1)")
        conn.commit()
    finally:
        conn.close()

    try:
        manage.migrate()
        manage.seed(include_myntra=True)
        r = client.get("/categories")
        assert r.status_code == 200, r.text
        cats = {c["slug"]: c for c in r.json()["data"]}
        assert cats["women"]["parent_category_id"] is None
        assert cats["palazzos"]["parent_category_id"] == cats["women"]["category_id"]
    finally:
        drop_all_tables()
        manage.migrate()
        manage.seed(include_myntra=True)
