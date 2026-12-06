"""
All catalog SQL lives here so the route handlers stay small.

Queries avoid GROUP BY over joined rows (which MySQL/MariaDB reject under
ONLY_FULL_GROUP_BY) by fetching the primary image and the size list with
correlated subqueries instead.
"""

from dataclasses import dataclass
from typing import Any

from app.db import get_db
from app.media import absolute_media_url

SORT_MAP = {
    "featured": "p.sort_order ASC, p.id ASC",
    "newest": "p.created_at DESC, p.id DESC",
    "price_asc": "p.price ASC, p.id ASC",
    "price_desc": "p.price DESC, p.id ASC",
    "rating_desc": "p.rating IS NULL, p.rating DESC, p.id ASC",
    "discount_desc": "p.discount_percent IS NULL, p.discount_percent DESC, p.id ASC",
}
DEFAULT_SORT = "newest"

_FROM = """
    FROM products p
    JOIN brands b ON b.brand_id = p.brand_id
    LEFT JOIN categories c ON c.category_id = p.category_id
    LEFT JOIN categories pc ON pc.category_id = c.parent_category_id
"""

# Men / women section of a product. Uses the category (or its parent) first,
# then the product name ("... Women Floral Printed ..."), and falls back to
# women. "women" is checked first because it contains "men".
_GENDER = r"""
    CASE
        WHEN LOWER(CONCAT_WS(' ', pc.slug, pc.name, c.slug, c.name)) REGEXP 'women|woman|female|girl|ladies'
            THEN 'women'
        WHEN LOWER(CONCAT_WS(' ', pc.slug, pc.name, c.slug, c.name)) REGEXP '(^|[^a-z])(men|mens|man|male|boy|boys)([^a-z]|$)'
            THEN 'men'
        WHEN LOWER(p.name) REGEXP 'women|woman|girl|ladies' THEN 'women'
        WHEN LOWER(p.name) REGEXP '(^|[^a-z])(men|mens|man|boy|boys)([^a-z]|$)' THEN 'men'
        ELSE 'women'
    END
"""

_SELECT = f"""
    SELECT
        {_GENDER} AS gender,
        p.product_id, p.name, p.product_type, b.name AS brand, b.slug AS brand_slug,
        c.name AS category, c.slug AS category_slug,
        p.price, p.mrp, p.discount_percent, p.rating, p.rating_count,
        p.in_stock, p.is_sponsored, p.tryon_supported,
        p.product_url, p.scraped_at, p.created_at, p.updated_at,
        (SELECT i.image_url FROM products_image i
          WHERE i.product_id = p.product_id
          ORDER BY i.is_primary DESC, i.sort_order ASC, i.id ASC LIMIT 1) AS image_url,
        (SELECT GROUP_CONCAT(z.size ORDER BY z.sort_order ASC, z.id ASC SEPARATOR ',')
           FROM products_size z WHERE z.product_id = p.product_id) AS sizes,
        EXISTS (SELECT 1 FROM products_link l
                 WHERE l.product_id = p.product_id) AS has_link
"""


@dataclass
class ProductFilter:
    category: str | None = None
    category_id: int | None = None
    brand: str | None = None
    brand_id: int | None = None
    min_price: float | None = None
    max_price: float | None = None
    size: str | None = None
    q: str | None = None
    tryon: bool | None = None
    in_stock: bool | None = None
    product_id: str | None = None
    gender: str | None = None
    has_image: bool | None = None

    def build(self) -> tuple[str, dict[str, Any]]:
        where = ["p.is_active = 1", "b.is_active = 1"]
        params: dict[str, Any] = {}
        if self.product_id is not None:
            where.append("p.product_id = %(product_id)s")
            params["product_id"] = self.product_id
        if self.q:
            where.append("(p.name LIKE %(q)s OR b.name LIKE %(q)s OR p.product_type LIKE %(q)s)")
            params["q"] = f"%{_escape_like(self.q)}%"
        if self.category:
            # A parent slug ("women") also matches its children ("women-dresses").
            where.append("(c.slug = %(category)s OR pc.slug = %(category)s)")
            params["category"] = self.category
        if self.category_id is not None:
            where.append("(p.category_id = %(category_id)s OR c.parent_category_id = %(category_id)s)")
            params["category_id"] = self.category_id
        if self.brand:
            where.append("b.slug = %(brand)s")
            params["brand"] = self.brand
        if self.brand_id is not None:
            where.append("p.brand_id = %(brand_id)s")
            params["brand_id"] = self.brand_id
        if self.min_price is not None:
            where.append("p.price >= %(min_price)s")
            params["min_price"] = self.min_price
        if self.max_price is not None:
            where.append("p.price <= %(max_price)s")
            params["max_price"] = self.max_price
        if self.size:
            where.append(
                "EXISTS (SELECT 1 FROM products_size s WHERE s.product_id = p.product_id AND s.size = %(size)s)"
            )
            params["size"] = self.size
        if self.tryon is not None:
            where.append("p.tryon_supported = %(tryon)s")
            params["tryon"] = int(self.tryon)
        if self.gender:
            where.append(f"({_GENDER}) = %(gender)s")
            params["gender"] = self.gender
        if self.has_image:
            where.append("EXISTS (SELECT 1 FROM products_image hi WHERE hi.product_id = p.product_id)")
        if self.in_stock is not None:
            where.append("p.in_stock = %(in_stock)s")
            params["in_stock"] = int(self.in_stock)
        return " AND ".join(where), params


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _num(value) -> float | None:
    return float(value) if value is not None else None


def format_product(row: dict, base: str) -> dict:
    return {
        "product_id": row["product_id"],
        "name": row["name"],
        "type": row["product_type"],
        "gender": row["gender"],
        "brand": row["brand"],
        "category": row["category"],
        "category_slug": row["category_slug"],
        "price": float(row["price"]),
        "mrp": _num(row["mrp"]),
        "discount_percent": _num(row["discount_percent"]),
        "rating": _num(row["rating"]),
        "rating_count": int(row["rating_count"] or 0),
        "sizes": row["sizes"].split(",") if row["sizes"] else [],
        "image_url": absolute_media_url(row["image_url"], base),
        "in_stock": bool(row["in_stock"]),
        "is_sponsored": bool(row["is_sponsored"]),
        "tryon_supported": bool(row["tryon_supported"]),
        "affiliate_redirect_url": f"/affiliate/redirect/{row['product_id']}" if row["has_link"] else None,
    }


def list_products(flt: ProductFilter, sort: str | None, page: int, limit: int, base: str) -> dict:
    where, params = flt.build()
    order_by = SORT_MAP.get(sort or DEFAULT_SORT, SORT_MAP[DEFAULT_SORT])
    offset = (page - 1) * limit

    with get_db() as cur:
        cur.execute(f"SELECT COUNT(*) AS total {_FROM} WHERE {where}", params)
        total = int(cur.fetchone()["total"])
        cur.execute(
            f"{_SELECT} {_FROM} WHERE {where} ORDER BY {order_by} LIMIT %(limit)s OFFSET %(offset)s",
            {**params, "limit": limit, "offset": offset},
        )
        rows = cur.fetchall()

    return {
        "data": [format_product(r, base) for r in rows],
        "pagination": {"page": page, "limit": limit, "total": total, "has_more": offset + limit < total},
    }


def get_product(product_id: str, base: str) -> dict | None:
    where, params = ProductFilter(product_id=product_id).build()
    with get_db() as cur:
        cur.execute(f"{_SELECT} {_FROM} WHERE {where}", params)
        row = cur.fetchone()
        if not row:
            return None
        cur.execute(
            "SELECT image_url FROM products_image WHERE product_id = %s "
            "ORDER BY is_primary DESC, sort_order ASC, id ASC",
            (product_id,),
        )
        images = [absolute_media_url(r["image_url"], base) for r in cur.fetchall()]
        cur.execute(
            "SELECT description, fit, fabric, pattern, sustainable, material_care "
            "FROM product_details WHERE product_id = %s",
            (product_id,),
        )
        extra = cur.fetchone() or {}

    result = format_product(row, base)
    result.update(
        {
            "brand_slug": row["brand_slug"],
            "images": images,
            "details": {k: (str(v).strip() or None) if v is not None else None for k, v in {
                "description": extra.get("description"),
                "fit": extra.get("fit"),
                "fabric": extra.get("fabric"),
                "pattern": extra.get("pattern"),
                "sustainable": extra.get("sustainable"),
                "material_care": extra.get("material_care"),
            }.items()},
            "product_url": row["product_url"],
            "scraped_at": row["scraped_at"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }
    )
    return result


def find_category_id(id_or_slug: str) -> int | None:
    column = "category_id" if id_or_slug.isdigit() else "slug"
    with get_db() as cur:
        cur.execute(f"SELECT category_id FROM categories WHERE {column} = %s AND is_active = 1", (id_or_slug,))
        row = cur.fetchone()
    return row["category_id"] if row else None


def find_brand_id(id_or_slug: str) -> int | None:
    column = "brand_id" if id_or_slug.isdigit() else "slug"
    with get_db() as cur:
        cur.execute(f"SELECT brand_id FROM brands WHERE {column} = %s AND is_active = 1", (id_or_slug,))
        row = cur.fetchone()
    return row["brand_id"] if row else None


def list_categories() -> list[dict]:
    with get_db() as cur:
        cur.execute(
            """
            SELECT c.category_id, c.name, c.slug, c.parent_category_id,
                   (SELECT COUNT(*) FROM products p
                      LEFT JOIN categories pc2 ON pc2.category_id = p.category_id
                     WHERE p.is_active = 1
                       AND (p.category_id = c.category_id OR pc2.parent_category_id = c.category_id)
                   ) AS product_count
            FROM categories c
            WHERE c.is_active = 1
            ORDER BY c.sort_order ASC, c.name ASC
            """
        )
        return [
            {
                **r,
                "product_count": int(r["product_count"]),
                "parent_category_id": _int_or_none(r["parent_category_id"]),
            }
            for r in cur.fetchall()
        ]


def _int_or_none(value):
    """Older tables may hold '' or text where a number belongs."""
    try:
        return int(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def list_brands(search: str | None) -> list[dict]:
    sql = """
        SELECT b.brand_id, b.name, b.slug, b.logo_url,
               (SELECT COUNT(*) FROM products p WHERE p.brand_id = b.brand_id AND p.is_active = 1) AS product_count
        FROM brands b
        WHERE b.is_active = 1
    """
    params: dict[str, Any] = {}
    if search:
        sql += " AND b.name LIKE %(search)s"
        params["search"] = f"%{_escape_like(search)}%"
    sql += " ORDER BY b.name ASC"
    with get_db() as cur:
        cur.execute(sql, params)
        return [{**r, "product_count": int(r["product_count"])} for r in cur.fetchall()]


def list_tryon_models(gender: str | None, base: str) -> list[dict]:
    sql = "SELECT id, gender, name, image_url, is_default FROM tryon_models WHERE is_active = 1"
    params: dict[str, Any] = {}
    if gender:
        sql += " AND gender = %(gender)s"
        params["gender"] = gender
    sql += " ORDER BY gender ASC, is_default DESC, id ASC"
    with get_db() as cur:
        cur.execute(sql, params)
        rows = cur.fetchall()
    return [
        {**r, "is_default": bool(r["is_default"]), "image_url": absolute_media_url(r["image_url"], base)}
        for r in rows
    ]


def get_tryon_model(model_id: int, base: str) -> dict | None:
    with get_db() as cur:
        cur.execute(
            "SELECT id, gender, name, image_url, is_default FROM tryon_models WHERE id = %s AND is_active = 1",
            (model_id,),
        )
        row = cur.fetchone()
    if not row:
        return None
    return {**row, "is_default": bool(row["is_default"]), "image_url": absolute_media_url(row["image_url"], base)}
