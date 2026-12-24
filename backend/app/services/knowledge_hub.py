"""Server-side, cached read of the theLeadRouter Blog & Labs article feed."""
import logging
import os
import threading
import time

import httpx

logger = logging.getLogger(__name__)

DEFAULT_FEED_URL = "https://theleadrouter.com/blog/feed.json"
MAX_POSTS = 60
RETRY_AFTER_FAILURE = 60
TEXT_LIMITS = {
    "slug": 120,
    "title": 200,
    "excerpt": 400,
    "category": 60,
    "categorySlug": 60,
    "contentFormat": 20,
    "readTime": 60,
    "publishedAt": 30,
}


def _text(value, limit):
    return value.strip()[:limit] if isinstance(value, str) else ""


def _https(value):
    return value if isinstance(value, str) and value.startswith("https://") else None


def _post(raw):
    if not isinstance(raw, dict):
        return None
    item = {key: _text(raw.get(key), limit) for key, limit in TEXT_LIMITS.items()}
    item["url"] = _https(raw.get("url"))
    if not (item["url"] and item["slug"] and item["title"] and item["publishedAt"]):
        return None
    item["imageUrl"] = _https(raw.get("imageUrl"))
    item["featured"] = raw.get("featured") is True
    takeaways = raw.get("keyTakeaways")
    item["keyTakeaways"] = [
        _text(t, 240) for t in (takeaways if isinstance(takeaways, list) else []) if isinstance(t, str)
    ][:3]
    return item


def normalize_feed(payload):
    payload = payload if isinstance(payload, dict) else {}
    raw_posts = payload.get("posts") if isinstance(payload.get("posts"), list) else []
    posts = [p for p in map(_post, raw_posts) if p]
    posts.sort(key=lambda p: p["publishedAt"], reverse=True)
    posts = posts[:MAX_POSTS]
    used = {p["categorySlug"] for p in posts}
    raw_categories = payload.get("categories") if isinstance(payload.get("categories"), list) else []
    categories = [
        {
            "slug": _text(c.get("slug"), 60),
            "label": _text(c.get("label"), 60),
            "description": _text(c.get("description"), 300),
        }
        for c in raw_categories
        if isinstance(c, dict) and c.get("slug") in used and c.get("label")
    ]
    return {"posts": posts, "categories": categories}


def fetch_feed_json(url):
    with httpx.Client(timeout=5.0, follow_redirects=True) as client:
        response = client.get(url, headers={"Accept": "application/json"})
        response.raise_for_status()
        return response.json()


class KnowledgeHub:
    def __init__(self, url, fetch=fetch_feed_json, ttl=900, clock=time.monotonic):
        self.url, self.fetch, self.ttl, self.clock = url, fetch, ttl, clock
        self._copy, self._fetched_at = None, None
        self._lock = threading.Lock()

    def snapshot(self):
        result = {"available": False, "posts": [], "categories": [], "sourceUrl": self.url or None}
        if not self.url:
            return result
        with self._lock:
            fresh = self._fetched_at is not None and self.clock() - self._fetched_at < self.ttl
            if not fresh:
                self._fetched_at = self.clock()
                try:
                    self._copy = normalize_feed(self.fetch(self.url))
                except Exception as exc:
                    logger.warning("Knowledge Hub feed unavailable: %s", type(exc).__name__)
                    self._fetched_at -= max(self.ttl - RETRY_AFTER_FAILURE, 0)
            if self._copy is not None:
                result.update(available=True, **self._copy)
        return result


_hub = None


def knowledge_hub():
    global _hub
    if _hub is None:
        _hub = KnowledgeHub(os.getenv("KNOWLEDGE_HUB_FEED_URL", DEFAULT_FEED_URL).strip())
    return _hub
