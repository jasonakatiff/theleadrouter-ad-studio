"""Knowledge Hub feed: normalization, caching, failure handling and public route."""
import pytest

from app.services.knowledge_hub import KnowledgeHub, normalize_feed


def post(slug, published, **extra):
    return {
        "slug": slug,
        "title": f"test-{slug}",
        "excerpt": "test excerpt",
        "url": f"https://theleadrouter.com/blog/{slug}",
        "imageUrl": f"https://theleadrouter.com/images/{slug}.webp",
        "category": "Media Buying",
        "categorySlug": "media-buying",
        "contentFormat": "guide",
        "readTime": "6 min read",
        "publishedAt": published,
        "featured": False,
        "keyTakeaways": ["one", "two"],
        **extra,
    }


FEED = {
    "version": 1,
    "posts": [post("older", "2026-10-01"), post("newer", "2026-12-01")],
    "categories": [
        {"slug": "media-buying", "label": "Media Buying", "description": "d"},
        {"slug": "tracking", "label": "Tracking", "description": "unused"},
    ],
}


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class TestNormalizeFeed:
    def test_sorts_newest_first_and_drops_unused_categories(self):
        result = normalize_feed(FEED)
        assert [p["slug"] for p in result["posts"]] == ["newer", "older"]
        assert [c["slug"] for c in result["categories"]] == ["media-buying"]

    def test_drops_non_https_links_and_nulls_non_https_images(self):
        result = normalize_feed({
            "posts": [
                post("bad", "2026-12-01", url="javascript:alert(1)"),
                post("plain", "2026-12-02", url="http://theleadrouter.com/blog/plain"),
                post("ok", "2026-12-03", imageUrl="http://insecure/img.png"),
            ],
            "categories": [],
        })
        assert [p["slug"] for p in result["posts"]] == ["ok"]
        assert result["posts"][0]["imageUrl"] is None

    def test_limits_text_and_post_count(self):
        posts = [post(f"p{i}", f"2026-01-{i % 28 + 1:02d}", title="x" * 500) for i in range(80)]
        result = normalize_feed({"posts": posts, "categories": []})
        assert len(result["posts"]) == 60
        assert len(result["posts"][0]["title"]) <= 200
        assert len(result["posts"][0]["keyTakeaways"]) <= 3

    def test_keeps_lab_read_time_labels_whole(self):
        label = "2 videos + 10 tracks · 3 min read"
        result = normalize_feed({"posts": [post("lab", "2026-12-18", readTime=label)]})
        assert result["posts"][0]["readTime"] == label

    def test_rejects_malformed_payload(self):
        assert normalize_feed({"posts": "nope"})["posts"] == []
        assert normalize_feed(None)["posts"] == []
        assert normalize_feed({"posts": [{"slug": "x"}]})["posts"] == []


class TestKnowledgeHubCache:
    def test_disabled_url_makes_no_request(self):
        calls = []
        hub = KnowledgeHub("", lambda url: calls.append(url))
        assert hub.snapshot()["available"] is False
        assert calls == []

    def test_reuses_copy_inside_ttl_and_refreshes_after(self):
        calls, clock = [], Clock()

        def fetch(url):
            calls.append(url)
            return FEED

        hub = KnowledgeHub("https://feed.test/feed.json", fetch, ttl=900, clock=clock)
        assert hub.snapshot()["available"] is True
        clock.now += 899
        hub.snapshot()
        assert len(calls) == 1
        clock.now += 2
        hub.snapshot()
        assert len(calls) == 2

    def test_serves_stale_copy_when_refresh_fails(self):
        clock, responses = Clock(), [FEED]

        def fetch(url):
            if not responses:
                raise RuntimeError("feed down")
            return responses.pop()

        hub = KnowledgeHub("https://feed.test/feed.json", fetch, ttl=10, clock=clock)
        hub.snapshot()
        clock.now += 60
        result = hub.snapshot()
        assert result["available"] is True
        assert len(result["posts"]) == 2

    def test_unavailable_when_first_fetch_fails(self):
        def fetch(url):
            raise RuntimeError("feed down")

        result = KnowledgeHub("https://feed.test/feed.json", fetch).snapshot()
        assert result == {
            "available": False,
            "posts": [],
            "categories": [],
            "sourceUrl": "https://feed.test/feed.json",
        }

    def test_retries_a_failed_feed_after_one_minute(self):
        clock, calls = Clock(), []

        def fetch(url):
            calls.append(url)
            if len(calls) == 1:
                raise RuntimeError("feed down")
            return FEED

        hub = KnowledgeHub("https://feed.test/feed.json", fetch, ttl=900, clock=clock)
        hub.snapshot()
        clock.now += 30
        assert hub.snapshot()["available"] is False
        clock.now += 31
        assert hub.snapshot()["available"] is True
        assert len(calls) == 2

    def test_unavailable_shape_has_no_extra_keys(self):
        result = KnowledgeHub("", lambda url: FEED).snapshot()
        assert result == {
            "available": False,
            "posts": [],
            "categories": [],
            "sourceUrl": None,
        }


class TestKnowledgeHubRoute:
    def test_route_is_public_and_returns_contract(self, client, monkeypatch):
        from app.api.v1 import help as help_module

        monkeypatch.setattr(
            help_module, "knowledge_hub",
            lambda: KnowledgeHub("https://feed.test/feed.json", lambda url: FEED),
        )
        response = client.get("/api/v1/help/knowledge-hub")
        assert response.status_code == 200
        data = response.json()["data"]
        assert data["available"] is True
        assert data["posts"][0]["slug"] == "newer"
        assert data["sourceUrl"] == "https://feed.test/feed.json"
