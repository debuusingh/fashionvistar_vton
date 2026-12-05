"""Turns image paths stored in the database into absolute URLs."""

from fastapi import Request

from app.config import settings


def base_url(request: Request) -> str:
    return settings.public_base_url or str(request.base_url).rstrip("/")


def absolute_media_url(path: str | None, base: str) -> str | None:
    """
    Images can be stored either as full URLs (e.g. a Myntra CDN link) or as
    paths inside this API's /media folder (e.g. "products/men/shirt1.jpg").
    """
    if not path:
        return None
    if path.startswith(("http://", "https://", "//")):
        return path
    return f"{base}/media/{path.lstrip('/')}"
