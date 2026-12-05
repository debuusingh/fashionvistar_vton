"""
The revenue-critical endpoint. The client NEVER links directly to
affiliated_link — it always links to /affiliate/redirect/:product_id
instead. That's what lets us log every click before sending the
person on to Myntra/earnkaro, which is the only way to know later
which products/brands are actually driving traffic.
"""

from fastapi import APIRouter, HTTPException, Header
from fastapi.responses import RedirectResponse

from app.db import get_db
from app.services.security import decode_access_token

router = APIRouter(tags=["affiliate"])


def get_optional_user_id(authorization: str | None = Header(None)) -> int | None:
    """Like get_current_user_id, but doesn't fail for anonymous clicks —
    logged-in users get attributed, guests still get tracked."""
    if not authorization or not authorization.startswith("Bearer "):
        return None
    try:
        return decode_access_token(authorization.removeprefix("Bearer ").strip())
    except Exception:
        return None


@router.get("/affiliate/redirect/{product_id}")
def affiliate_redirect(product_id: str, authorization: str | None = Header(None)):
    with get_db() as cur:
        cur.execute(
            "SELECT affiliated_link FROM products_link WHERE product_id = %s ORDER BY id DESC LIMIT 1",
            (product_id,),
        )
        row = cur.fetchone()

        if not row or not row["affiliated_link"]:
            raise HTTPException(status_code=404, detail="No affiliate link found for this product")

        user_id = get_optional_user_id(authorization)
        cur.execute(
            "INSERT INTO product_clicks (product_id, user_id) VALUES (%s, %s)",
            (product_id, user_id),
        )

    return RedirectResponse(url=row["affiliated_link"], status_code=302)
