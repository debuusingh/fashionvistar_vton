"""
Try-on allowance and customer activity.

Every signed-in customer gets FAST_TRYON_DAILY_LIMIT fast try-ons a day
through the FASHN API. The website (upload.php) asks /tryon/fast first; when
the allowance is used up, or no FASHN key is set, it uses the PC backend
instead and records the result with /tryon/log.
"""

import base64
from datetime import datetime
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app import repository as repo
from app.config import settings
from app.db import get_db
from app.media import base_url
from app.services import fashn
from app.services.security import get_current_user_id

router = APIRouter(tags=["try-on"])

MAX_PHOTO_BYTES = 10 * 1024 * 1024
_IMAGE_TYPES = {b"\xff\xd8\xff": "image/jpeg", b"\x89PNG": "image/png"}


def _today() -> str:
    try:
        tz = ZoneInfo(settings.tryon_timezone)
    except Exception:  # noqa: BLE001 - bad TZ name: fall back to UTC
        tz = ZoneInfo("UTC")
    return datetime.now(tz).date().isoformat()


def _fast_used(cur, user_id: int) -> int:
    cur.execute(
        "SELECT fast_used FROM tryon_usage WHERE user_id = %s AND usage_date = %s",
        (user_id, _today()),
    )
    row = cur.fetchone()
    return int(row["fast_used"]) if row else 0


def _quota(user_id: int) -> dict:
    with get_db() as cur:
        used = _fast_used(cur, user_id)
    limit = settings.fast_tryon_daily_limit
    enabled = fashn.is_enabled() and limit > 0
    return {
        "fast_enabled": enabled,
        "daily_limit": limit,
        "fast_used": used,
        "fast_remaining": max(limit - used, 0) if enabled else 0,
    }


def _reserve(user_id: int) -> bool:
    """Atomically take one fast try-on from today's allowance."""
    day = _today()
    with get_db() as cur:
        cur.execute(
            "INSERT INTO tryon_usage (user_id, usage_date, fast_used) VALUES (%s, %s, 0) "
            "ON DUPLICATE KEY UPDATE fast_used = fast_used",
            (user_id, day),
        )
        cur.execute(
            "UPDATE tryon_usage SET fast_used = fast_used + 1 "
            "WHERE user_id = %s AND usage_date = %s AND fast_used < %s",
            (user_id, day, settings.fast_tryon_daily_limit),
        )
        return cur.rowcount == 1


def _refund(user_id: int) -> None:
    with get_db() as cur:
        cur.execute(
            "UPDATE tryon_usage SET fast_used = fast_used - 1 "
            "WHERE user_id = %s AND usage_date = %s AND fast_used > 0",
            (user_id, _today()),
        )


def _log(user_id: int, product_id: str | None, provider: str, status: str, detail: str | None = None) -> None:
    with get_db() as cur:
        cur.execute(
            "INSERT INTO tryon_log (user_id, product_id, provider, status, detail) VALUES (%s, %s, %s, %s, %s)",
            (user_id, product_id, provider, status, (detail or "")[:255] or None),
        )


def _error(status: int, code: str, user_id: int | None = None) -> JSONResponse:
    body = {"error": code}
    if user_id is not None:
        body.update(_quota(user_id))
    return JSONResponse(status_code=status, content=body)


@router.get("/tryon/quota", summary="Today's fast try-on allowance for the signed-in customer")
def get_quota(user_id: int = Depends(get_current_user_id)):
    return _quota(user_id)


@router.post("/tryon/fast", summary="Fast try-on through the third-party API (uses 1 of today's allowance)")
def fast_tryon(
    product_id: str = Form(..., max_length=64),
    model_id: int | None = Form(None),
    person: UploadFile | None = File(None),
    user_id: int = Depends(get_current_user_id),
    base: str = Depends(base_url),
):
    if not fashn.is_enabled() or settings.fast_tryon_daily_limit <= 0:
        return _error(503, "FAST_TRYON_DISABLED")

    product = repo.get_product(product_id, base)
    if not product or not product.get("image_url"):
        return _error(404, "PRODUCT_NOT_FOUND")

    if person is not None:
        data = person.file.read(MAX_PHOTO_BYTES + 1)
        if len(data) > MAX_PHOTO_BYTES:
            return _error(413, "IMAGE_TOO_LARGE")
        mime = next((m for sig, m in _IMAGE_TYPES.items() if data.startswith(sig)), None)
        if not mime and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            mime = "image/webp"
        if not mime:
            return _error(400, "INVALID_IMAGE")
        model_image = f"data:{mime};base64,{base64.b64encode(data).decode()}"
    elif model_id is not None:
        model = repo.get_tryon_model(model_id, base)
        if not model:
            return _error(404, "MODEL_NOT_FOUND")
        model_image = model["image_url"]
    else:
        return _error(400, "NO_IMAGE")

    if not _reserve(user_id):
        return _error(429, "FAST_QUOTA_USED", user_id)

    try:
        image_url = fashn.run_tryon(model_image, product["image_url"])
    except fashn.FashnError as exc:
        _refund(user_id)
        _log(user_id, product_id, "fast", "failed", str(exc))
        return _error(502, "FAST_TRYON_FAILED", user_id)

    _log(user_id, product_id, "fast", "success")
    return {"image_url": image_url, "provider": "fast", **_quota(user_id)}


class TryOnLog(BaseModel):
    product_id: str | None = Field(None, max_length=64)
    provider: Literal["local"] = "local"
    status: Literal["success", "failed"]
    detail: str | None = Field(None, max_length=255)


@router.post("/tryon/log", summary="Record a try-on made on the PC backend")
def log_tryon(body: TryOnLog, user_id: int = Depends(get_current_user_id)):
    _log(user_id, body.product_id, body.provider, body.status, body.detail)
    return {"status": "ok"}


@router.post("/pro/interest", summary="Customer asked for the Pro plan")
def pro_interest(user_id: int = Depends(get_current_user_id)):
    with get_db() as cur:
        cur.execute("INSERT IGNORE INTO pro_interest (user_id) VALUES (%s)", (user_id,))
    return {"status": "ok"}
