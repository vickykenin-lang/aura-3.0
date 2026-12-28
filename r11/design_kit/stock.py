#!/usr/bin/env python3
"""Free stock photos from Pexels for the "styles of the world" reel (founder, 27-28 Dec 2026; the API key is
the GitHub secret PEXELS_API_KEY).

Pexels licence: free for commercial use and may be modified; credit is not required, but the API guidelines
ask to credit the photographer and Pexels, so every reel shows "Photo: <name> / Pexels" on the photo and the
caption names them. A stock photo is never shown as our design: only our own concept carries "Design concept".
Photos are kept resized (at most 1280 px) next to the concepts, only to build the reel.
"""
from __future__ import annotations

import io
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request

from PIL import Image

API = "https://api.pexels.com/v1/search"
PEOPLE = re.compile(r"\b(man|men|woman|women|person|people|girl|boy|child|children|kid|kids|couple|family|"
                    r"lady|guy|model|portrait|selfie|hand|hands|baby|dog|cat)\b", re.I)
NAME_OK = re.compile(r"^[A-Za-z][A-Za-z .'-]{1,40}$")
MAX_SIDE = 1280


class StockError(Exception):
    pass


class Pexels:
    def __init__(self, key: str | None = None):
        self.key = (key if key is not None else os.environ.get("PEXELS_API_KEY", "")).strip()
        if not self.key:
            raise StockError("STOCK_UNAVAILABLE:NO_PEXELS_KEY")

    def _get(self, url: str, auth=True) -> bytes:
        headers = {"User-Agent": "designinfra-content-agent/1.0"}
        if auth:
            headers["Authorization"] = self.key
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            raise StockError(f"STOCK_UNAVAILABLE:PEXELS_{e.code}") from None
        except (urllib.error.URLError, TimeoutError) as e:
            raise StockError(f"STOCK_UNAVAILABLE:PEXELS_NETWORK:{type(e).__name__}") from None

    def search(self, query: str, per_page: int = 30) -> list[dict]:
        q = urllib.parse.urlencode({"query": query, "orientation": "portrait", "size": "large", "per_page": per_page})
        return json.loads(self._get(f"{API}?{q}").decode()).get("photos", [])

    def download(self, photo: dict) -> bytes:
        src = photo.get("src") or {}
        url = src.get("large2x") or src.get("large") or src.get("original")
        if not url or not url.startswith("https://images.pexels.com/"):
            raise StockError("STOCK_BAD_URL")
        return self._get(url, auth=False)


def candidates(photos: list[dict], used: set) -> list[dict]:
    """Photos worth a look: tall enough for a 9:16 reel, no people in the description, not used before."""
    out = []
    for p in photos:
        w, h = p.get("width") or 0, p.get("height") or 0
        if p.get("id") in used or h < 1.15 * w or h < 1600:
            continue
        if PEOPLE.search(p.get("alt") or ""):
            continue
        out.append(p)
    return out


def credit_name(photo: dict) -> str:
    """The photographer's name as it can be drawn on the reel (Latin letters), else just Pexels."""
    name = re.sub(r"\s+", " ", str(photo.get("photographer") or "")).strip()
    return name if NAME_OK.fullmatch(name) else ""


def credit_line(photo: dict) -> str:
    name = credit_name(photo)
    return f"Photo: {name} / Pexels" if name else "Photo: Pexels"


def to_image(raw: bytes) -> Image.Image:
    try:
        img = Image.open(io.BytesIO(raw)).convert("RGB")
    except Exception:
        raise StockError("STOCK_UNREADABLE") from None
    img.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)
    return img
