"""KLIPY GIF search client with a small in-memory cache.

Shuffling through results would otherwise cost one API call per click, and a
free KLIPY key only allows 100 calls an hour, so each search fetches a page of
results once and keeps it for a while.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass

import httpx

log = logging.getLogger("gifbot.klipy")

API_URL = "https://api.klipy.com/api/v1"
RATINGS = ("g", "pg", "pg-13", "r")


class KlipyError(Exception):
    """Something the user should be told about (bad key, rate limit, network)."""


@dataclass(frozen=True)
class Gif:
    id: str
    title: str
    page_url: str  # klipy.com page
    preview_url: str  # small, for the picker
    url: str  # what gets posted
    width: int
    height: int


def _int(v) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


SIZES = {
    # what we post: biggest first, Slack is happy with a few MB
    "full": ("md", "hd", "sm", "xs"),
    # the private preview
    "preview": ("sm", "md", "xs", "hd"),
}


def _file(files: dict, sizes: tuple[str, ...]) -> dict | None:
    """files looks like {"hd": {"gif": {"url", "width", "height", "size"}, "webp": ...}, "md": ...}."""
    for size in sizes:
        rendition = (files.get(size) or {}).get("gif") or {}
        if rendition.get("url"):
            return rendition
    flat = files.get("gif") or {}  # some responses are flat: {"gif": {...}}
    return flat if flat.get("url") else None


def parse_gif(item: dict) -> Gif | None:
    if item.get("type") == "ad":
        return None
    files = item.get("file") or item.get("files") or {}
    if not isinstance(files, dict):
        return None
    full = _file(files, SIZES["full"])
    preview = _file(files, SIZES["preview"]) or full
    if not full:
        return None
    slug = str(item.get("slug") or item.get("id") or "")
    return Gif(
        id=slug,
        title=(item.get("title") or "").strip() or "GIF",
        page_url=f"https://klipy.com/gifs/{slug}" if slug else "https://klipy.com/",
        preview_url=preview["url"],
        url=full["url"],
        width=_int(full.get("width")),
        height=_int(full.get("height")),
    )


def normalize_query(q: str) -> str:
    return " ".join((q or "").lower().split())[:50]


class Klipy:
    def __init__(self, api_key: str, rating: str = "pg-13", locale: str = "en_US", limit: int = 24,
                 cache_ttl: float = 3600, cache_size: int = 200,
                 http: httpx.Client | None = None):
        self.api_key = api_key
        self.rating = rating if rating in RATINGS else "pg-13"
        self.locale = locale
        self.limit = max(8, min(limit, 50))
        self.cache_ttl = cache_ttl
        self.cache_size = cache_size
        self.http = http or httpx.Client(timeout=10, headers={"User-Agent": "gifbot"})
        self._cache: OrderedDict[str, tuple[float, list[Gif]]] = OrderedDict()
        self._lock = threading.Lock()

    def search(self, query: str) -> list[Gif]:
        q = normalize_query(query)
        if not q:
            return []
        now = time.monotonic()
        with self._lock:
            hit = self._cache.get(q)
            if hit and now - hit[0] < self.cache_ttl:
                self._cache.move_to_end(q)
                return hit[1]
        gifs = self._fetch(q)
        with self._lock:
            self._cache[q] = (now, gifs)
            self._cache.move_to_end(q)
            while len(self._cache) > self.cache_size:
                self._cache.popitem(last=False)
        return gifs

    def _fetch(self, q: str) -> list[Gif]:
        params = {"q": q, "per_page": self.limit, "page": 1, "rating": self.rating,
                  "locale": self.locale}
        t0 = time.monotonic()
        try:
            r = self.http.get(f"{API_URL}/{self.api_key}/gifs/search", params=params)
        except httpx.HTTPError as e:
            log.warning("KLIPY request failed: %s", type(e).__name__)
            raise KlipyError("couldn't reach KLIPY, try again in a bit") from e
        if r.status_code in (401, 403, 404):
            log.error("KLIPY rejected the API key (HTTP %s)", r.status_code)
            raise KlipyError("KLIPY rejected the bot's API key (check KLIPY_API_KEY)")
        if r.status_code == 429:
            log.warning("KLIPY rate limit hit")
            raise KlipyError("KLIPY says we've searched too much this hour, try again later")
        if r.status_code != 200:
            log.warning("KLIPY HTTP %s: %s", r.status_code, r.text[:200])
            raise KlipyError(f"KLIPY had a problem (HTTP {r.status_code})")
        try:
            body = r.json()
            data = (body.get("data") or {}).get("data") or []
        except (ValueError, AttributeError) as e:
            raise KlipyError("KLIPY sent back something odd") from e
        gifs = [g for g in (parse_gif(i) for i in data) if g]
        log.info("search %r: %d gifs in %.2fs", q, len(gifs), time.monotonic() - t0)
        return gifs
