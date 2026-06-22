import base64

from src.crawler.browser_embedded_media import EmbeddedImageStore
from src.crawler.browser_renderer import PlaywrightBrowserRenderer


class BrowserCaptureConfig:
    def __init__(self, values=None):
        self.values = {
            "crawler.browser_fallback.max_embedded_image_bytes": 64,
            "crawler.browser_fallback.max_embedded_images": 2,
            "crawler.browser_fallback.capture_embedded_images": True,
        }
        self.values.update(values or {})

    def get(self, key, default=None):
        return self.values.get(key, default)


def test_renderer_filters_embedded_image_payloads_by_type_size_and_count():
    png_payload = base64.b64encode(b"small-png").decode("ascii")

    class FakePage:
        def evaluate(self, _script, _limits):
            return [
                {
                    "source_url": "data:image/png;base64,source",
                    "data_url": f"data:image/png;base64,{png_payload}",
                },
                {
                    "source_url": "blob:https://example.test/one",
                    "data_url": f"data:image/png;base64,{png_payload}",
                },
                {
                    "source_url": "data:text/plain;base64,broken",
                    "data_url": "data:text/plain;base64,broken",
                },
                {
                    "source_url": "data:image/png;base64,oversize",
                    "data_url": "data:image/png;base64," + ("A" * 200),
                },
            ]

    renderer = PlaywrightBrowserRenderer(BrowserCaptureConfig())

    captured = renderer._capture_embedded_images(FakePage())

    assert len(captured) == 2
    assert captured[0]["data_url"].startswith("data:image/png;base64,")
    assert captured[1]["source_url"].startswith("blob:")


def test_embedded_image_store_writes_bounded_image_and_uses_safe_provenance(tmp_path):
    data_url = "data:image/png;base64," + base64.b64encode(b"image-bytes").decode("ascii")
    store = EmbeddedImageStore(
        BrowserCaptureConfig(),
        quality_checker=lambda _path: True,
    )

    result = store.save(
        data_url,
        str(tmp_path),
        source_page_url="https://example.test/gallery?token=secret",
    )

    assert result.path
    assert result.source_url.startswith("embedded://browser/")
    assert "secret" not in result.source_url
    assert (tmp_path / result.path.split("\\")[-1]).read_bytes() == b"image-bytes"


def test_embedded_image_store_rejects_oversized_or_non_image_payloads(tmp_path):
    store = EmbeddedImageStore(
        BrowserCaptureConfig(
            {"crawler.browser_fallback.max_embedded_image_bytes": 4}
        ),
        quality_checker=lambda _path: True,
    )

    oversized = store.save(
        "data:image/png;base64," + base64.b64encode(b"too-large").decode("ascii"),
        str(tmp_path),
        source_page_url="https://example.test/gallery",
    )
    wrong_type = store.save(
        "data:text/plain;base64," + base64.b64encode(b"text").decode("ascii"),
        str(tmp_path),
        source_page_url="https://example.test/gallery",
    )

    assert oversized.path == ""
    assert oversized.reason_code == "size_limit"
    assert wrong_type.path == ""
    assert wrong_type.reason_code == "format_unavailable"


def test_renderer_keeps_new_browser_cookies_in_memory_only():
    class FakeContext:
        def cookies(self, urls):
            assert urls == ["https://example.test/watch/1"]
            return [
                {
                    "name": "session_id",
                    "value": "ephemeral-secret",
                    "domain": ".example.test",
                    "path": "/",
                }
            ]

    renderer = PlaywrightBrowserRenderer(BrowserCaptureConfig())

    renderer._capture_ephemeral_cookies(
        FakeContext(),
        "https://example.test/watch/1",
    )

    assert renderer.ephemeral_cookies() == [
        {
            "name": "session_id",
            "value": "ephemeral-secret",
            "domain": ".example.test",
            "path": "/",
        }
    ]


def test_renderer_bounds_json_response_body_before_and_after_reading():
    renderer = PlaywrightBrowserRenderer(BrowserCaptureConfig())

    class DeclaredOversizeResponse:
        headers = {"content-length": "1000"}

        def text(self):
            raise AssertionError("oversized response body must not be read")

    class ActualOversizeResponse:
        headers = {}

        def text(self):
            return "x" * 1000

    class SmallResponse:
        headers = {"content-length": "5"}

        def text(self):
            return "small"

    assert renderer._bounded_response_text(DeclaredOversizeResponse(), 64) == (
        None,
        True,
    )
    assert renderer._bounded_response_text(ActualOversizeResponse(), 64) == (
        None,
        True,
    )
    assert renderer._bounded_response_text(SmallResponse(), 64) == (
        "small",
        False,
    )
