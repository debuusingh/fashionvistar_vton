"""
Database management commands. Run from the repository root:

    python -m scripts.manage migrate          # create missing tables/columns (safe to re-run)
    python -m scripts.manage seed             # load data/seed/catalog.json (site catalog + try-on models)
    python -m scripts.manage seed --myntra    # also load data/seed/myntra_inventory.json

Both commands are idempotent: running them again updates rows in place
instead of creating duplicates, and never deletes anything.
"""

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

from app.config import BASE_DIR, settings
from app.db import connect

SCHEMA_FILE = BASE_DIR / "sql" / "schema.sql"
SEED_DIR = BASE_DIR / "data" / "seed"

# Columns this version of the API needs. If the live database was created
# by an older version, `migrate` adds whichever of these are missing.
REQUIRED_COLUMNS = {
    "products": {
        "product_type": "VARCHAR(100) NULL AFTER name",
        "tryon_supported": "TINYINT(1) NOT NULL DEFAULT 0",
        "is_sponsored": "TINYINT(1) NOT NULL DEFAULT 0",
        "is_active": "TINYINT(1) NOT NULL DEFAULT 1",
        "sort_order": "INT NOT NULL DEFAULT 0",
    },
    "categories": {
        "is_active": "TINYINT(1) NOT NULL DEFAULT 1",
        "sort_order": "INT NOT NULL DEFAULT 0",
    },
    "brands": {"is_active": "TINYINT(1) NOT NULL DEFAULT 1"},
    "products_image": {"sort_order": "INT NOT NULL DEFAULT 0"},
}


def split_sql(sql: str) -> list[str]:
    sql = re.sub(r"--[^\n]*", "", sql)
    return [s.strip() for s in sql.split(";") if s.strip()]


def migrate() -> None:
    conn = connect()
    try:
        with conn.cursor() as cur:
            for statement in split_sql(SCHEMA_FILE.read_text(encoding="utf-8")):
                cur.execute(statement)
            for table, columns in REQUIRED_COLUMNS.items():
                cur.execute(
                    "SELECT COLUMN_NAME FROM information_schema.COLUMNS "
                    "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s",
                    (table,),
                )
                existing = {r["COLUMN_NAME"] for r in cur.fetchall()}
                for column, definition in columns.items():
                    if column not in existing:
                        print(f"  adding {table}.{column}")
                        cur.execute(f"ALTER TABLE `{table}` ADD COLUMN `{column}` {definition}")
        conn.commit()
    finally:
        conn.close()
    print("migrate: done")


def _discount(price: float, mrp: float | None) -> float | None:
    if not mrp or mrp <= price:
        return None
    return round((1 - price / mrp) * 100, 2)


def _upsert_brand(cur, name: str, slug: str) -> int:
    cur.execute(
        "INSERT INTO brands (name, slug) VALUES (%s, %s) ON DUPLICATE KEY UPDATE name = VALUES(name)",
        (name, slug),
    )
    cur.execute("SELECT brand_id FROM brands WHERE slug = %s", (slug,))
    return cur.fetchone()["brand_id"]


def _category_id(cur, slug: str) -> int:
    cur.execute("SELECT category_id FROM categories WHERE slug = %s", (slug,))
    row = cur.fetchone()
    if not row:
        raise SystemExit(f"Unknown category slug in seed data: {slug}")
    return row["category_id"]


def _upsert_product(cur, p: dict, brand_id: int, category_id: int, sort_order: int) -> None:
    cur.execute(
        """
        INSERT INTO products
            (product_id, name, product_type, brand_id, category_id, price, mrp, discount_percent,
             rating, rating_count, in_stock, is_sponsored, tryon_supported, is_active, sort_order,
             product_url, scraped_at)
        VALUES
            (%(product_id)s, %(name)s, %(type)s, %(brand_id)s, %(category_id)s, %(price)s, %(mrp)s,
             %(discount)s, %(rating)s, %(rating_count)s, %(in_stock)s, %(is_sponsored)s,
             %(tryon_supported)s, 1, %(sort_order)s, %(product_url)s, %(scraped_at)s)
        ON DUPLICATE KEY UPDATE
            name = VALUES(name), product_type = VALUES(product_type), brand_id = VALUES(brand_id),
            category_id = VALUES(category_id), price = VALUES(price), mrp = VALUES(mrp),
            discount_percent = VALUES(discount_percent), rating = VALUES(rating),
            rating_count = VALUES(rating_count), in_stock = VALUES(in_stock),
            is_sponsored = VALUES(is_sponsored), tryon_supported = VALUES(tryon_supported),
            sort_order = VALUES(sort_order), product_url = VALUES(product_url),
            scraped_at = VALUES(scraped_at)
        """,
        {
            "product_id": p["product_id"],
            "name": p["name"],
            "type": p.get("type"),
            "brand_id": brand_id,
            "category_id": category_id,
            "price": p["price"],
            "mrp": p.get("mrp"),
            "discount": _discount(p["price"], p.get("mrp")),
            "rating": p.get("rating"),
            "rating_count": p.get("rating_count", 0),
            "in_stock": int(p.get("in_stock", True)),
            "is_sponsored": int(p.get("is_sponsored", False)),
            "tryon_supported": int(p.get("tryon_supported", False)),
            "sort_order": sort_order,
            "product_url": p.get("product_url"),
            "scraped_at": p.get("scraped_at"),
        },
    )
    # Primary image: replace only the primary row so extra images added by hand survive.
    cur.execute("DELETE FROM products_image WHERE product_id = %s AND is_primary = 1", (p["product_id"],))
    cur.execute(
        "INSERT INTO products_image (product_id, image_url, is_primary, sort_order) VALUES (%s, %s, 1, 0)",
        (p["product_id"], p["image"]),
    )
    for i, size in enumerate(p.get("sizes", [])):
        cur.execute(
            "INSERT INTO products_size (product_id, size, sort_order) VALUES (%s, %s, %s) "
            "ON DUPLICATE KEY UPDATE sort_order = VALUES(sort_order)",
            (p["product_id"], size, i),
        )


def _myntra_products(path: Path) -> list[dict]:
    items = json.loads(path.read_text(encoding="utf-8"))
    products = []
    for item in items:
        scraped = item.get("scrapedAt")
        products.append(
            {
                "product_id": str(item["productId"]),
                "name": item["name"],
                "type": item["productUrl"].split("/")[3] if item.get("productUrl") else None,
                "brand_name": item["brand"],
                "price": item["price"],
                "mrp": item.get("mrp"),
                "rating": round(item["rating"], 2) if item.get("rating") else None,
                "rating_count": item.get("ratingCount", 0),
                "in_stock": item.get("inStock", True),
                "is_sponsored": item.get("isSponsored", False),
                # Bottom-wear photos on models; the try-on workflow is tuned for tops/dresses.
                "tryon_supported": False,
                "image": item["imageUrl"].replace("http://", "https://", 1),
                "sizes": item.get("sizes", []),
                "product_url": item.get("productUrl"),
                "scraped_at": datetime.fromisoformat(scraped.replace("Z", "+00:00")).strftime("%Y-%m-%d %H:%M:%S")
                if scraped
                else None,
                "category": "women-skirts-palazzos",
            }
        )
    return products


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def seed(include_myntra: bool) -> None:
    data = json.loads((SEED_DIR / "catalog.json").read_text(encoding="utf-8"))
    conn = connect()
    try:
        with conn.cursor() as cur:
            brand_ids = {b["slug"]: _upsert_brand(cur, b["name"], b["slug"]) for b in data["brands"]}

            # Parents first so children can reference them.
            for c in sorted(data["categories"], key=lambda c: "parent" in c):
                parent_id = _category_id(cur, c["parent"]) if c.get("parent") else None
                cur.execute(
                    """
                    INSERT INTO categories (name, slug, parent_category_id, sort_order)
                    VALUES (%s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE name = VALUES(name),
                        parent_category_id = VALUES(parent_category_id), sort_order = VALUES(sort_order)
                    """,
                    (c["name"], c["slug"], parent_id, c.get("sort_order", 0)),
                )

            for m in data["tryon_models"]:
                cur.execute(
                    """
                    INSERT INTO tryon_models (gender, name, image_url, is_default)
                    VALUES (%s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE gender = VALUES(gender), name = VALUES(name),
                        is_default = VALUES(is_default)
                    """,
                    (m["gender"], m["name"], m["image"], int(m.get("is_default", False))),
                )

            for i, p in enumerate(data["products"]):
                _upsert_product(cur, p, brand_ids[p["brand"]], _category_id(cur, p["category"]), i)
            count = len(data["products"])

            if include_myntra:
                for i, p in enumerate(_myntra_products(SEED_DIR / "myntra_inventory.json")):
                    brand_id = _upsert_brand(cur, p["brand_name"], slugify(p["brand_name"]))
                    _upsert_product(cur, p, brand_id, _category_id(cur, p["category"]), 1000 + i)
                    count += 1
        conn.commit()
    finally:
        conn.close()
    print(f"seed: {count} products upserted")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("migrate", help="create missing tables and columns")
    seed_cmd = sub.add_parser("seed", help="load seed data")
    seed_cmd.add_argument("--myntra", action="store_true", help="also load the scraped Myntra inventory")
    args = parser.parse_args(argv)

    print(f"Database: {settings.db_user}@{settings.db_host}:{settings.db_port}/{settings.db_name}")
    if args.command == "migrate":
        migrate()
    elif args.command == "seed":
        seed(args.myntra)


if __name__ == "__main__":
    sys.exit(main())
