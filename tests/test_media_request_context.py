from src.crawler.media_request_context import apply_media_referer


class RefererConfig:
    def __init__(self, enabled=True):
        self.enabled = enabled

    def get(self, key, default=None):
        if key == "crawler.send_media_referer":
            return self.enabled
        return default


def test_same_origin_referer_keeps_path_without_query_or_fragment():
    headers = {}

    apply_media_referer(
        RefererConfig(),
        headers,
        "https://example.test/gallery/page?token=secret#preview",
        "https://example.test/assets/image.jpg",
    )

    assert headers["Referer"] == "https://example.test/gallery/page"


def test_cross_origin_referer_only_sends_source_origin():
    headers = {}

    apply_media_referer(
        RefererConfig(),
        headers,
        "https://example.test/gallery/page?token=secret",
        "https://cdn.example.test/assets/image.jpg",
    )

    assert headers["Referer"] == "https://example.test/"


def test_media_referer_respects_existing_header_and_disable_switch():
    existing_headers = {"Referer": "https://custom.example/"}
    disabled_headers = {}

    apply_media_referer(
        RefererConfig(),
        existing_headers,
        "https://example.test/page",
        "https://example.test/image.jpg",
    )
    apply_media_referer(
        RefererConfig(enabled=False),
        disabled_headers,
        "https://example.test/page",
        "https://example.test/image.jpg",
    )

    assert existing_headers["Referer"] == "https://custom.example/"
    assert "Referer" not in disabled_headers
