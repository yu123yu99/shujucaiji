from src.crawler.browser_renderer import PlaywrightBrowserRenderer


class BrowserRuntimeConfig:
    def __init__(self, values):
        self.values = values

    def get(self, key, default=None):
        return self.values.get(key, default)


def test_browser_renderer_uses_configured_system_browser_channel():
    renderer = PlaywrightBrowserRenderer(
        BrowserRuntimeConfig(
            {
                "crawler.browser_fallback.channel": "msedge",
                "crawler.browser_fallback.executable_path": "",
            }
        )
    )

    options = renderer._build_launch_options()

    assert options["channel"] == "msedge"
    assert "executable_path" not in options


def test_browser_renderer_prefers_explicit_executable_path_over_channel():
    renderer = PlaywrightBrowserRenderer(
        BrowserRuntimeConfig(
            {
                "crawler.browser_fallback.channel": "msedge",
                "crawler.browser_fallback.executable_path": "C:/Browser/browser.exe",
            }
        )
    )

    options = renderer._build_launch_options()

    assert options["executable_path"] == "C:/Browser/browser.exe"
    assert "channel" not in options


def test_browser_renderer_merges_accessible_child_frame_html_when_enabled():
    renderer = PlaywrightBrowserRenderer(
        BrowserRuntimeConfig(
            {"crawler.browser_fallback.include_frames": True}
        )
    )

    class FakeFrame:
        def __init__(self, html):
            self.html = html

        def content(self):
            return self.html

    main_frame = FakeFrame("<html><body>Main</body></html>")
    child_frame = FakeFrame(
        "<html><body><video src='https://cdn.example.test/frame.mp4'></video></body></html>"
    )

    class FakePage:
        def __init__(self, primary_frame, frames):
            self.main_frame = primary_frame
            self.frames = frames

    merged = renderer._merge_frame_html(
        FakePage(main_frame, [main_frame, child_frame]),
        "<html><body>Main</body></html>",
    )

    assert "Main" in merged
    assert "https://cdn.example.test/frame.mp4" in merged
