def test_root_and_health(client):
    assert client.get("/").json()["status"] == "ok"
    assert client.get("/health").json() == {"status": "ok", "database": "ok"}


def test_home_page_men_grid(client):
    r = client.get("/products", params={"category": "men", "tryon": "true", "sort": "featured", "limit": 50})
    assert r.status_code == 200
    body = r.json()
    assert body["pagination"]["total"] == 7
    first = body["data"][0]
    assert first["product_id"] == "FV-M1"
    assert first["name"] == "Classic Oxford Shirt"
    assert first["type"] == "Formal Shirt"
    assert first["image_url"] == "https://api.example.test/media/products/men/shirt1.jpg"
    assert first["discount_percent"] == 40.03
    assert all(p["tryon_supported"] for p in body["data"])


def test_parent_category_includes_children(client):
    women = client.get("/products", params={"category": "women", "limit": 1}).json()
    dresses = client.get("/products", params={"category": "women-dresses", "limit": 1}).json()
    assert women["pagination"]["total"] == 61
    assert dresses["pagination"]["total"] == 11


def test_tryon_filter_excludes_myntra(client):
    r = client.get("/products", params={"category": "women", "tryon": "true", "limit": 100}).json()
    assert r["pagination"]["total"] == 11
    assert {p["category_slug"] for p in r["data"]} == {"women-dresses"}


def test_pagination(client):
    page1 = client.get("/products", params={"limit": 30, "sort": "featured"}).json()
    page3 = client.get("/products", params={"limit": 30, "page": 3, "sort": "featured"}).json()
    assert page1["pagination"] == {"page": 1, "limit": 30, "total": 68, "has_more": True}
    assert page3["pagination"]["has_more"] is False
    assert len(page3["data"]) == 8


def test_sorting_by_price(client):
    data = client.get("/products", params={"sort": "price_asc", "limit": 100}).json()["data"]
    prices = [p["price"] for p in data]
    assert prices == sorted(prices)


def test_size_and_price_filters(client):
    data = client.get("/products", params={"size": "30", "max_price": 500, "limit": 100}).json()["data"]
    assert data
    assert all("30" in p["sizes"] and p["price"] <= 500 for p in data)


def test_external_images_stay_absolute(client):
    p = client.get("/products/37014679").json()
    assert p["image_url"].startswith("https://assets.myntassets.com/")
    assert p["images"] == [p["image_url"]]
    assert p["discount_percent"] == 80.09  # recomputed from price/MRP, not the scraped value
    assert p["brand_slug"] == "zwerlon"


def test_product_not_found(client):
    assert client.get("/products/does-not-exist").status_code == 404


def test_inactive_products_are_hidden(client, db_cursor):
    db_cursor.execute("UPDATE products SET is_active = 0 WHERE product_id = 'FV-M7'")
    db_cursor.connection.commit()
    try:
        assert client.get("/products/FV-M7").status_code == 404
        assert client.get("/products", params={"category": "men"}).json()["pagination"]["total"] == 6
    finally:
        db_cursor.execute("UPDATE products SET is_active = 1 WHERE product_id = 'FV-M7'")


def test_search_escapes_wildcards(client):
    assert client.get("/search", params={"q": "%"}).json()["result_count"] == 0
    r = client.get("/search", params={"q": "oxford"}).json()
    assert r["result_count"] == 1 and r["query"] == "oxford"


def test_categories_and_brands(client):
    cats = {c["slug"]: c for c in client.get("/categories").json()["data"]}
    assert cats["women"]["product_count"] == 61
    assert cats["men-shirts"]["parent_category_id"] == cats["men"]["category_id"]
    brands = client.get("/brands", params={"search": "zwer"}).json()["data"]
    assert [b["slug"] for b in brands] == ["zwerlon"]
    assert client.get("/brands/zwerlon/products").json()["pagination"]["total"] == 4
    assert client.get("/categories/men-shirts/products").json()["pagination"]["total"] == 7
    assert client.get("/categories/nope/products").status_code == 404


def test_tryon_models(client):
    data = client.get("/tryon-models", params={"gender": "women"}).json()["data"]
    assert len(data) == 1
    assert data[0]["image_url"] == "https://api.example.test/media/models/women-default.jpg"
    assert data[0]["is_default"] is True
    assert client.get(f"/tryon-models/{data[0]['id']}").json()["gender"] == "women"
    assert client.get("/tryon-models/9999").status_code == 404
    assert client.get("/tryon-models", params={"gender": "kids"}).status_code == 422


def test_media_files_are_served(client):
    r = client.get("/media/products/women/dress1.jpg")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    assert client.get("/media/../app/config.py").status_code == 404


def test_seed_is_idempotent(client):
    from scripts import manage

    manage.seed(include_myntra=True)
    assert client.get("/products").json()["pagination"]["total"] == 68


def test_database_errors_keep_cors_headers(client, db_cursor):
    db_cursor.execute("RENAME TABLE tryon_models TO tryon_models_tmp")
    db_cursor.connection.commit()
    try:
        r = client.get("/tryon-models", headers={"Origin": "https://fashionvistar.com"})
        assert r.status_code == 500
        assert r.json() == {"detail": "Database error"}
        assert r.headers["access-control-allow-origin"] == "*"
    finally:
        db_cursor.execute("RENAME TABLE tryon_models_tmp TO tryon_models")


def test_unreachable_database_is_503_with_cors(client, monkeypatch):
    import pymysql

    from app import db

    def refuse():
        raise pymysql.err.OperationalError(2003, "Can't connect to MySQL server")

    monkeypatch.setattr(db, "connect", refuse)
    r = client.get("/products", headers={"Origin": "https://fashionvistar.com"})
    assert r.status_code == 503 and r.headers["access-control-allow-origin"] == "*"
    h = client.get("/health")
    assert h.status_code == 503 and h.json()["database"] == "unavailable (MySQL error 2003)"
    assert client.get("/").status_code == 200


def test_schema_mismatch_is_500_not_503(client, monkeypatch):
    import pymysql

    from app import repository

    def unknown_column(*args, **kwargs):
        raise pymysql.err.OperationalError(1054, "Unknown column 'p.product_type' in 'SELECT'")

    monkeypatch.setattr(repository, "list_products", unknown_column)
    r = client.get("/products", headers={"Origin": "https://fashionvistar.com"})
    assert r.status_code == 500 and r.json() == {"detail": "Database error"}
    assert r.headers["access-control-allow-origin"] == "*"


def test_gender_and_has_image_filters(client, db_cursor):
    men = client.get("/products", params={"gender": "men", "limit": 100}).json()
    women = client.get("/products", params={"gender": "women", "limit": 100}).json()
    assert men["pagination"]["total"] == 7 and {p["gender"] for p in men["data"]} == {"men"}
    assert women["pagination"]["total"] == 61
    # A product with no category is placed by its name.
    db_cursor.execute("UPDATE products SET category_id = NULL WHERE product_id IN ('FV-M1', '37014679')")
    db_cursor.connection.commit()
    try:
        assert client.get("/products/FV-M1").json()["gender"] == "women"  # "Classic Oxford Shirt": no hint, default
        assert client.get("/products/37014679").json()["gender"] == "women"  # "ZWERLON Women ..."
    finally:
        db_cursor.execute("UPDATE products SET category_id = (SELECT category_id FROM categories WHERE slug = 'men-shirts') WHERE product_id = 'FV-M1'")
        db_cursor.execute("UPDATE products SET category_id = (SELECT category_id FROM categories WHERE slug = 'women-skirts-palazzos') WHERE product_id = '37014679'")
        db_cursor.connection.commit()

    db_cursor.execute("DELETE FROM products_image WHERE product_id = 'FV-W1'")
    db_cursor.connection.commit()
    try:
        r = client.get("/products", params={"gender": "women", "has_image": "true", "limit": 100}).json()
        assert r["pagination"]["total"] == 60
    finally:
        db_cursor.execute(
            "INSERT INTO products_image (product_id, image_url, is_primary) VALUES ('FV-W1', 'products/women/dress1.jpg', 1)"
        )


def test_hide_demo_products(client, db_cursor):
    from scripts import manage

    try:
        assert manage.hide_demo_products() == 18
        assert client.get("/products").json()["pagination"]["total"] == 50
    finally:
        db_cursor.execute("UPDATE products SET is_active = 1 WHERE product_id LIKE 'FV-%'")


def test_product_detail_includes_optional_details(client, db_cursor):
    body = client.get("/products/FV-W1").json()
    assert body["details"] == {"description": None, "fit": None, "fabric": None,
                               "pattern": None, "sustainable": None, "material_care": None}
    db_cursor.execute(
        "INSERT INTO product_details (product_id, fit, fabric, material_care) VALUES ('FV-W1', 'Relaxed', 'Cotton', '')"
    )
    db_cursor.connection.commit()
    try:
        d = client.get("/products/FV-W1").json()["details"]
        assert d["fit"] == "Relaxed" and d["fabric"] == "Cotton" and d["material_care"] is None
    finally:
        db_cursor.execute("DELETE FROM product_details WHERE product_id = 'FV-W1'")
        db_cursor.connection.commit()
