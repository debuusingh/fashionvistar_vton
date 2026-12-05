"""Download a try-on input image from a link, safely.

The website sends links (catalog outfit photo, default model photo) instead of
the image bytes, and this PC downloads them itself. Because this server is
reachable from the internet through ngrok, a link must never make it fetch
something on the local network, so only public https hosts are allowed.
"""
import ipaddress
import os
import socket
from urllib.parse import urljoin, urlparse

import httpx

MAX_BYTES = 15 * 1024 * 1024
MAX_REDIRECTS = 3
TIMEOUT = httpx.Timeout(30.0, connect=10.0)

# Optional extra safety: comma-separated host names that links may point to,
# e.g. "fashionvistar-api.onrender.com,fashionvistar.com". Empty = any public host.
ALLOWED_HOSTS = {h.strip().lower() for h in os.getenv("TRYON_IMAGE_HOSTS", "").split(",") if h.strip()}

# JPEG, PNG, WEBP, AVIF/HEIF (ftyp box), GIF
_MAGIC = (b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n", b"GIF8")


class ImageFetchError(Exception):
    """The link is not allowed or did not return an image. str(e) is an error code."""


def _looks_like_image(data: bytes) -> bool:
    if data.startswith(_MAGIC):
        return True
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return True
    return data[4:8] == b"ftyp"  # AVIF / HEIC


def _check_url(url: str) -> None:
    parts = urlparse(url)
    if parts.scheme != "https" or not parts.hostname:
        raise ImageFetchError("BAD_IMAGE_URL")
    host = parts.hostname.lower()
    if ALLOWED_HOSTS and host not in ALLOWED_HOSTS:
        raise ImageFetchError("IMAGE_HOST_NOT_ALLOWED")
    try:
        infos = socket.getaddrinfo(host, parts.port or 443, proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        raise ImageFetchError("IMAGE_HOST_NOT_FOUND")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global:
            raise ImageFetchError("IMAGE_HOST_NOT_ALLOWED")


async def fetch_image(url: str, dest_path: str) -> None:
    """Download url into dest_path, or raise ImageFetchError."""
    async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=False,
                                 headers={"User-Agent": "FashionVistar-TryOn/1.0"}) as client:
        for _ in range(MAX_REDIRECTS + 1):
            _check_url(url)
            async with client.stream("GET", url) as r:
                if r.status_code in (301, 302, 303, 307, 308) and "location" in r.headers:
                    url = urljoin(url, r.headers["location"])
                    continue
                if r.status_code != 200:
                    raise ImageFetchError("INPUT_DOWNLOAD_FAILED")
                data = bytearray()
                async for chunk in r.aiter_bytes():
                    data += chunk
                    if len(data) > MAX_BYTES:
                        raise ImageFetchError("IMAGE_TOO_LARGE")
            if not _looks_like_image(bytes(data[:16])):
                raise ImageFetchError("NOT_AN_IMAGE")
            with open(dest_path, "wb") as f:
                f.write(data)
            return
    raise ImageFetchError("INPUT_DOWNLOAD_FAILED")
