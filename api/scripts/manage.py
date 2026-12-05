"""
Database management commands. Run from the repository root:

    python -m scripts.manage migrate          # create missing tables/columns (safe to re-run)
    python -m scripts.manage seed             # load data/seed/catalog.json (site catalog + try-on models)
    python -m scripts.manage seed --myntra    # also load data/seed/myntra_inventory.json
    python -m scripts.manage seed --if-needed # seed only a database that was never seeded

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
    "products_image": {
        "is_primary": "TINYINT(1) NOT NULL DEFAULT 0",
        "sort_order": "INT NOT NULL DEFAULT 0",
    },
    "products_size": {"sort_order": "INT NOT NULL DEFAULT 0"},
}
# Every column the seed writes, so an older table missing one gets it added
# instead of failing the whole seed with "(1054) Unknown column".
for _table, _cols in {
    "products": {
        "mrp": "DECIMAL(10,2) NULL", "discount_percent": "DECIMAL(6,2) NULL", "rating": "DECIMAL(3,2) NULL",
        "rating_count": "INT NOT NULL DEFAULT 0", "in_stock": "TINYINT(1) NOT NULL DEFAULT 1",
        "category_id": "INT NULL", "product_url": "VARCHAR(1024) NULL", "scraped_at": "DATETIME NULL",
    },
    "categories": {"parent_category_id": "INT NULL"},
}.items():
    for _col, _definition in _cols.items():
        REQUIRED_COLUMNS[_table].setdefault(_col, _definition)

# Tables the seed inserts into. Extra columns there that are NOT NULL without
# a default (common after a CSV import) would make every insert fail, so
# migrate lets them be empty.
SEEDED_TABLES = ["brands", "categories", "products", "products_image", "products_size", "tryon_models"]

# Tables imported by hand (e.g. from a CSV in phpMyAdmin) get guessed column
# types: product_id INT, brand name VARCHAR(23), no AUTO_INCREMENT, no
# defaults. These are reshaped in place, keeping every row:
#   table: (id column, {column: (definition, value for existing NULLs)}, unique columns)
NORMALIZE = {
    "brands": (
        "brand_id",
        {
            "name": ("VARCHAR(150) NULL", None),
            "slug": ("VARCHAR(160) NOT NULL", None),
            "logo_url": ("VARCHAR(1024) NULL", None),
            "is_active": ("TINYINT(1) NOT NULL DEFAULT 1", 1),
        },
        ["slug"],
    ),
    "categories": (
        "category_id",
        {
            "name": ("VARCHAR(150) NULL", None),
            "slug": ("VARCHAR(160) NOT NULL", None),
            "parent_category_id": ("INT NULL", None),
            "is_active": ("TINYINT(1) NOT NULL DEFAULT 1", 1),
        },
        ["slug"],
    ),
    "products": (
        "id",
        {
            "product_id": ("VARCHAR(64) NOT NULL", None),
            "name": ("VARCHAR(255) NULL", None),
            "rating_count": ("INT NOT NULL DEFAULT 0", 0),
            "in_stock": ("TINYINT(1) NOT NULL DEFAULT 1", 1),
            "is_sponsored": ("TINYINT(1) NOT NULL DEFAULT 0", 0),
            "tryon_supported": ("TINYINT(1) NOT NULL DEFAULT 0", 0),
            "is_active": ("TINYINT(1) NOT NULL DEFAULT 1", 1),
            "product_url": ("VARCHAR(1024) NULL", None),
        },
        ["product_id"],
    ),
    # Child tables keyed by product_id. Their product_id MUST be text like
    # products.product_id: with an INT column, MySQL silently stores "FV-M1"
    # as 0 and compares "FV-M1" = 0 as true, so every site product ends up
    # sharing one photo.
    "products_image": (
        "id",
        {
            "product_id": ("VARCHAR(64) NOT NULL", None),
            "image_url": ("VARCHAR(1024) NOT NULL", None),
            "is_primary": ("TINYINT(1) NOT NULL DEFAULT 0", 0),
        },
        [],
    ),
    "products_size": (
        "id",
        {
            "product_id": ("VARCHAR(64) NOT NULL", None),
            "size": ("VARCHAR(32) NOT NULL", None),
        },
        [("product_id", "size")],
    ),
    "products_link": (
        "id",
        {
            "product_id": ("VARCHAR(64) NOT NULL", None),
            "affiliated_link": ("VARCHAR(2048) NOT NULL", None),
        },
        [],
    ),
}

# Rows in these tables are just attached to a product, so their own id can be
# renumbered and exact duplicates removed when the CSV import left them messy.
CHILD_TABLES = {"products_image", "products_size", "products_link"}


def split_sql(sql: str) -> list[str]:
    sql = re.sub(r"--[^\n]*", "", sql)
    return [s.strip() for s in sql.split(";") if s.strip()]


def _columns(cur, table: str) -> dict[str, dict]:
    cur.execute(
        "SELECT COLUMN_NAME, DATA_TYPE, EXTRA, COLUMN_KEY FROM information_schema.COLUMNS "
        "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s",
        (table,),
    )
    return {r["COLUMN_NAME"]: r for r in cur.fetchall()}


def _has_unique_index(cur, table: str, columns: tuple[str, ...]) -> bool:
    cur.execute(
        """
        SELECT INDEX_NAME, GROUP_CONCAT(COLUMN_NAME ORDER BY SEQ_IN_INDEX SEPARATOR ',') AS cols
        FROM information_schema.STATISTICS
        WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s AND NON_UNIQUE = 0
        GROUP BY INDEX_NAME
        """,
        (table,),
    )
    return any(r["cols"] == ",".join(columns) for r in cur.fetchall())


def _has_primary_key(cur, table: str) -> bool:
    cur.execute(
        "SELECT 1 FROM information_schema.STATISTICS "
        "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s AND INDEX_NAME = 'PRIMARY'",
        (table,),
    )
    return cur.fetchone() is not None


def _normalize_existing_tables(cur) -> None:
    for table, (id_column, columns, unique_columns) in NORMALIZE.items():
        existing = _columns(cur, table)
        if not existing:
            continue  # created fresh from schema.sql below

        # 1. The id column must be an AUTO_INCREMENT primary key, or inserts fail.
        needs_auto_id = id_column in existing and "auto_increment" not in existing[id_column]["EXTRA"].lower()
        if needs_auto_id and table in CHILD_TABLES:
            print(f"  renumbering {table}.{id_column} as an AUTO_INCREMENT primary key")
            if _has_primary_key(cur, table):
                cur.execute(f"ALTER TABLE `{table}` DROP PRIMARY KEY")
            cur.execute(f"ALTER TABLE `{table}` DROP COLUMN `{id_column}`")
            cur.execute(
                f"ALTER TABLE `{table}` ADD COLUMN `{id_column}` INT NOT NULL AUTO_INCREMENT PRIMARY KEY FIRST"
            )
        elif needs_auto_id:
            cur.execute(f"SELECT COUNT(*) AS n FROM `{table}` WHERE `{id_column}` IS NULL")
            missing = cur.fetchone()["n"]
            cur.execute(
                f"SELECT COUNT(*) AS n FROM (SELECT `{id_column}` FROM `{table}` "
                f"GROUP BY `{id_column}` HAVING COUNT(*) > 1) d"
            )
            if missing or cur.fetchone()["n"]:
                raise SystemExit(f"{table}.{id_column} has empty or repeated values; fix them before migrating")
            print(f"  making {table}.{id_column} an AUTO_INCREMENT primary key")
            if not _has_primary_key(cur, table):
                cur.execute(f"ALTER TABLE `{table}` ADD PRIMARY KEY (`{id_column}`)")
            cur.execute(f"ALTER TABLE `{table}` MODIFY `{id_column}` INT NOT NULL AUTO_INCREMENT")

        # 2. Widen guessed column types and give flags real defaults.
        for column, (definition, null_value) in columns.items():
            if column not in existing:
                continue
            is_text = existing[column]["DATA_TYPE"] in ("varchar", "char", "text", "tinytext", "mediumtext")
            if is_text and definition.split("(")[0].split()[0] in ("INT", "TINYINT", "DECIMAL"):
                # CSV imports store missing numbers as '' which can't become a number.
                cur.execute(f"UPDATE `{table}` SET `{column}` = NULL WHERE TRIM(`{column}`) = ''")
            if null_value is not None:
                cur.execute(f"UPDATE `{table}` SET `{column}` = %s WHERE `{column}` IS NULL", (null_value,))
            cur.execute(f"ALTER TABLE `{table}` MODIFY `{column}` {definition}")

        # 3. Unique keys the seed's upserts rely on.
        for unique in unique_columns:
            cols = (unique,) if isinstance(unique, str) else tuple(unique)
            if not all(c in existing for c in cols) or _has_unique_index(cur, table, cols):
                continue
            col_list = ", ".join(f"`{c}`" for c in cols)
            if table in CHILD_TABLES:
                # Exact duplicates (e.g. the same size twice) carry no information.
                join = " AND ".join(f"a.`{c}` = b.`{c}`" for c in cols)
                cur.execute(f"DELETE a FROM `{table}` a JOIN `{table}` b ON {join} AND a.`{id_column}` > b.`{id_column}`")
            cur.execute(f"SELECT {col_list} FROM `{table}` GROUP BY {col_list} HAVING COUNT(*) > 1 LIMIT 5")
            dupes = [tuple(r.values()) for r in cur.fetchall()]
            if dupes:
                raise SystemExit(f"{table}.{cols} has duplicate values {dupes}; remove them before migrating")
            print(f"  adding unique index on {table}{cols}")
            cur.execute(f"ALTER TABLE `{table}` ADD UNIQUE KEY `uq_{table}_{'_'.join(cols)}` ({col_list})")

    # 4. Drop photos/sizes/links that belong to no product. This also removes
    #    the rows an INT product_id column had turned into product_id 0.
    for table in CHILD_TABLES:
        if _columns(cur, table) and _columns(cur, "products"):
            cur.execute(
                f"DELETE c FROM `{table}` c LEFT JOIN products p ON p.product_id = c.product_id "
                "WHERE p.product_id IS NULL"
            )
            if cur.rowcount:
                print(f"  removed {cur.rowcount} rows from {table} that belong to no product")


def _relax_required_extra_columns(cur) -> None:
    for table in SEEDED_TABLES:
        cur.execute(
            """
            SELECT COLUMN_NAME, COLUMN_TYPE FROM information_schema.COLUMNS
            WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s AND IS_NULLABLE = 'NO'
              AND COLUMN_DEFAULT IS NULL AND EXTRA NOT LIKE '%%auto_increment%%'
            """,
            (table,),
        )
        written = set(REQUIRED_COLUMNS.get(table, {})) | set(NORMALIZE.get(table, (None, {}, []))[1]) | {
            "product_id", "name", "slug", "image_url", "size", "price", "brand_id", "gender",
        }
        for row in cur.fetchall():
            if row["COLUMN_NAME"] not in written:
                print(f"  letting {table}.{row['COLUMN_NAME']} be empty")
                cur.execute(f"ALTER TABLE `{table}` MODIFY `{row['COLUMN_NAME']}` {row['COLUMN_TYPE']} NULL")


def migrate() -> None:
    conn = connect()
    try:
        with conn.cursor() as cur:
            _normalize_existing_tables(cur)
            for statement in split_sql(SCHEMA_FILE.read_text(encoding="utf-8")):
                cur.execute(statement)
            for table, columns in REQUIRED_COLUMNS.items():
                existing = _columns(cur, table)
                for column, definition in columns.items():
                    if column not in existing:
                        print(f"  adding {table}.{column}")
                        cur.execute(f"ALTER TABLE `{table}` ADD COLUMN `{column}` {definition}")
            _relax_required_extra_columns(cur)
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


def seed(include_myntra: bool, include_demo: bool = True) -> None:
    """include_demo: also load the 18 demo outfits (FV-M1.., FV-W1..) that
    used to be hardcoded in the website. Tests use them; the live site hides
    them (see hide_demo_products) and shows the owner's own products."""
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

            demo = data["products"] if include_demo else []
            for i, p in enumerate(demo):
                _upsert_product(cur, p, brand_ids[p["brand"]], _category_id(cur, p["category"]), i)
            count = len(demo)
        # The site's own catalog is saved on its own, so a problem with an
        # optional Myntra item below can never undo it.
        conn.commit()

        if include_myntra:
            failed = []
            for i, p in enumerate(_myntra_products(SEED_DIR / "myntra_inventory.json")):
                try:
                    with conn.cursor() as cur:
                        # Products already in the database belong to the owner:
                        # never overwrite their flags, category or photos.
                        cur.execute("SELECT 1 FROM products WHERE product_id = %s", (p["product_id"],))
                        if cur.fetchone():
                            continue
                        brand_id = _upsert_brand(cur, p["brand_name"], slugify(p["brand_name"]))
                        _upsert_product(cur, p, brand_id, _category_id(cur, p["category"]), 1000 + i)
                    conn.commit()
                    count += 1
                except Exception as exc:  # noqa: BLE001 - report and carry on with the next item
                    conn.rollback()
                    failed.append(p["product_id"])
                    print(f"  could not load Myntra item {p['product_id']}: {exc}")
            if failed:
                print(f"seed: {len(failed)} Myntra items skipped")
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    print(f"seed: {count} products upserted")


def already_seeded() -> bool:
    """True once the try-on models (always part of the seed) exist."""
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS n FROM tryon_models")
            return cur.fetchone()["n"] > 0
    finally:
        conn.close()


def hide_demo_products() -> int:
    """Hide the demo outfits (FV-...) so the site shows only the owner's products."""
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute("UPDATE products SET is_active = 0 WHERE product_id LIKE 'FV-%' AND is_active = 1")
            hidden = cur.rowcount
        conn.commit()
    finally:
        conn.close()
    if hidden:
        print(f"  hid {hidden} demo products")
    return hidden


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("migrate", help="create missing tables and columns")
    seed_cmd = sub.add_parser("seed", help="load seed data")
    seed_cmd.add_argument("--myntra", action="store_true", help="also load the scraped Myntra inventory")
    seed_cmd.add_argument("--demo", action="store_true", help="also load the 18 demo outfits (FV-M1..)")
    seed_cmd.add_argument(
        "--if-needed",
        action="store_true",
        help="only seed when the database has never been seeded (used on every Render deploy)",
    )
    args = parser.parse_args(argv)

    print(f"Database: {settings.db_user}@{settings.db_host}:{settings.db_port}/{settings.db_name}")
    if args.command == "migrate":
        migrate()
    elif args.command == "seed":
        if args.if_needed and already_seeded():
            print("seed: already seeded, leaving data as it is")
            return
        seed(args.myntra, include_demo=args.demo)


if __name__ == "__main__":
    sys.exit(main())
