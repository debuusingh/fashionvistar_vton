"""
Fast virtual try-on through a third-party API:
- fal.ai (FAL_KEY), model FAL_TRYON_MODEL, default
  fal-ai/fashn/tryon/v1.6 (fal-ai/flux-2-lora-gallery/virtual-tryon also works), or
- FASHN directly (FASHN_API_KEY, https://docs.fashn.ai).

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


FAL_QUEUE = "https://queue.fal.run"
TRYON_PROMPT = (
    "Virtual try-on: the person from the first image wearing the garment from the second image. "
    "Keep the person's face, body shape, pose, hair and background exactly the same. "
    "Reproduce the garment's colour, pattern, fabric and fit faithfully. Photorealistic."
)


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


def _fal_body(model_image: str, garment_image: str) -> dict:
    model = settings.fal_tryon_model
    if "fashn" in model:  # fal-ai/fashn/tryon/v1.6
        return {"model_image": model_image, "garment_image": garment_image,
                "category": "auto", "mode": "balanced", "output_format": "jpeg"}
    # fal-ai/flux-2-lora-gallery/virtual-tryon: [person, garment] + prompt
    return {"image_urls": [model_image, garment_image], "prompt": TRYON_PROMPT,
            "output_format": "jpeg", "num_images": 1}


def _run_on_fal(model_image: str, garment_image: str, session) -> str:
    """Submit to fal.ai's queue, wait for the result, return the image URL."""
    headers = {"Authorization": f"Key {settings.fal_key}"}
    try:
        r = session.post(f"{FAL_QUEUE}/{settings.fal_tryon_model}",
                         json=_fal_body(model_image, garment_image), headers=headers, timeout=60)
    except requests.RequestException as exc:
        raise FashnError(f"fal submit failed: {exc}") from exc
    job = _json(r)
    if r.status_code not in (200, 201, 202) or not job.get("status_url") or not job.get("response_url"):
        raise FashnError(f"fal submit rejected: HTTP {r.status_code} {str(job.get('detail') or '')[:200]}")

    deadline = time.monotonic() + MAX_WAIT_SECONDS
    while time.monotonic() < deadline:
        time.sleep(POLL_SECONDS)
        try:
            st = _json(session.get(job["status_url"], headers=headers, timeout=30))
        except requests.RequestException:
            continue
        if st.get("status") == "COMPLETED":
            break
        if st.get("status") not in (None, "IN_QUEUE", "IN_PROGRESS"):
            raise FashnError(f"fal status {st.get('status')}")
    else:
        raise FashnError("fal timed out")

    try:
        res = session.get(job["response_url"], headers=headers, timeout=60)
    except requests.RequestException as exc:
        raise FashnError(f"fal result failed: {exc}") from exc
    data = _json(res)
    images = data.get("images") or []
    if res.status_code != 200 or not images or not images[0].get("url"):
        raise FashnError(f"fal error: HTTP {res.status_code} {str(data.get('detail') or '')[:200]}")
    return images[0]["url"]


def _json(response) -> dict:
    try:
        data = response.json()
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}
