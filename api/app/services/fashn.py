"""
Fast virtual try-on with the FASHN tryon-v1.6 model, either directly
(FASHN_API_KEY, https://docs.fashn.ai) or through fal.ai (FAL_KEY).

run_tryon() submits a job and polls until it finishes. Images go in as
public URLs (FASHN downloads them itself) or as data: URIs for photos the
customer uploaded. Each successful output costs 1 FASHN credit.
"""

import time

import requests

from app.config import settings

API = "https://api.fashn.ai/v1"
MODEL = "tryon-v1.6"
POLL_SECONDS = 1.5
MAX_WAIT_SECONDS = 120


class FashnError(Exception):
    pass


FAL_URL = "https://fal.run/fal-ai/fashn/tryon/v1.6"


def is_enabled() -> bool:
    return bool(settings.fal_key or settings.fashn_api_key)


def run_tryon(model_image: str, garment_image: str, *, session=requests) -> str:
    """Return the URL of the generated image, or raise FashnError."""
    if settings.fal_key:
        return _run_on_fal(model_image, garment_image, session)
    headers = {"Authorization": f"Bearer {settings.fashn_api_key}"}
    body = {
        "model_name": MODEL,
        "inputs": {
            "model_image": model_image,
            "garment_image": garment_image,
            "category": "auto",
            "mode": "balanced",
            "output_format": "jpeg",
        },
    }
    try:
        r = session.post(f"{API}/run", json=body, headers=headers, timeout=60)
    except requests.RequestException as exc:
        raise FashnError(f"submit failed: {exc}") from exc
    data = _json(r)
    if r.status_code != 200 or data.get("error") or not data.get("id"):
        raise FashnError(f"submit rejected: HTTP {r.status_code} {data.get('error') or ''}")

    job_id = data["id"]
    deadline = time.monotonic() + MAX_WAIT_SECONDS
    while time.monotonic() < deadline:
        time.sleep(POLL_SECONDS)
        try:
            s = session.get(f"{API}/status/{job_id}", headers=headers, timeout=30)
        except requests.RequestException:
            continue
        status = _json(s)
        state = status.get("status")
        if state == "completed" and status.get("output"):
            return status["output"][0]
        if state == "failed":
            err = status.get("error") or {}
            raise FashnError(f"{err.get('name', 'failed')}: {err.get('message', '')}"[:250])
    raise FashnError("timed out")


def _run_on_fal(model_image: str, garment_image: str, session) -> str:
    """Same FASHN model, billed through fal.ai. fal.run waits until the image is ready."""
    body = {
        "model_image": model_image,
        "garment_image": garment_image,
        "category": "auto",
        "mode": "balanced",
        "output_format": "jpeg",
    }
    headers = {"Authorization": f"Key {settings.fal_key}"}
    try:
        r = session.post(FAL_URL, json=body, headers=headers, timeout=MAX_WAIT_SECONDS)
    except requests.RequestException as exc:
        raise FashnError(f"fal request failed: {exc}") from exc
    data = _json(r)
    images = data.get("images") or []
    if r.status_code != 200 or not images or not images[0].get("url"):
        raise FashnError(f"fal error: HTTP {r.status_code} {str(data.get('detail') or '')[:200]}")
    return images[0]["url"]


def _json(response) -> dict:
    try:
        data = response.json()
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}
