from src.config.config_manager import ConfigManager
from src.crawler.video_acquisition import (
    FFmpegMerger,
    ResolverOptions,
    ResolvedMediaStream,
    VideoAcquisitionExecutor,
    VideoAcquisitionPlan,
    VideoFormatSelector,
    YtDlpVideoResolver,
)


def test_project_config_declares_external_resolver_and_ffmpeg_runtime_defaults():
    config = ConfigManager("config.yaml")

    assert config.get("crawler.external_resolver.enabled") is True
    assert config.get("crawler.external_resolver.mode") == "auto"
    assert config.get("crawler.external_resolver.default_quality") == "balanced"
    assert config.get("crawler.external_resolver.default_max_height") == 1080
    assert config.get("crawler.external_resolver.allow_separate_av") is True
    assert config.get("crawler.external_resolver.max_format_candidates") > 0
    assert config.get("crawler.external_resolver.socket_timeout_seconds") > 0
    assert config.get("crawler.external_resolver.allowed_header_names")
    assert config.get("crawler.ffmpeg.merge_timeout_seconds") > 0


class AcquisitionConfig:
    def __init__(self, values=None):
        self.values = {
            "crawler.security.max_video_bytes": 50_000_000,
            "crawler.external_resolver.enabled": True,
            "crawler.external_resolver.provider": "yt_dlp",
            "crawler.external_resolver.default_quality": "balanced",
            "crawler.external_resolver.default_max_height": 1080,
            "crawler.external_resolver.allow_separate_av": True,
            "crawler.external_resolver.max_format_candidates": 50,
            "crawler.external_resolver.socket_timeout_seconds": 15,
            "crawler.external_resolver.temp_subdir": "resolver_parts",
            "crawler.external_resolver.output_prefix": "resolved_",
            "crawler.external_resolver.output_extension": ".mp4",
            "crawler.external_resolver.allowed_header_names": [
                "User-Agent",
                "Referer",
                "Cookie",
                "Authorization",
            ],
            "crawler.external_resolver.js_runtime": "deno",
            "crawler.external_resolver.deno_executable_path": "",
            "crawler.external_resolver.no_update": True,
        }
        self.values.update(values or {})

    def get(self, key, default=None):
        return self.values.get(key, default)


def test_balanced_selector_prefers_best_progressive_format_within_limits():
    selector = VideoFormatSelector(AcquisitionConfig())
    formats = [
        {
            "format_id": "4k",
            "url": "https://cdn.example.test/4k.mp4",
            "height": 2160,
            "filesize": 40_000_000,
            "vcodec": "avc1",
            "acodec": "mp4a",
            "ext": "mp4",
            "protocol": "https",
        },
        {
            "format_id": "1080",
            "url": "https://cdn.example.test/1080.mp4?token=secret",
            "height": 1080,
            "filesize": 20_000_000,
            "vcodec": "avc1",
            "acodec": "mp4a",
            "ext": "mp4",
            "protocol": "https",
        },
        {
            "format_id": "720",
            "url": "https://cdn.example.test/720.mp4",
            "height": 720,
            "filesize": 10_000_000,
            "vcodec": "avc1",
            "acodec": "mp4a",
            "ext": "mp4",
            "protocol": "https",
        },
    ]

    plan = selector.select(
        "https://example.test/watch/1",
        formats,
        ResolverOptions(quality="balanced", max_height=1080),
    )

    assert plan.kind == "direct"
    assert plan.video.format_id == "1080"
    assert plan.estimated_bytes == 20_000_000
    assert plan.diagnostics()["video_url"] == "https://cdn.example.test/1080.mp4"


def test_selector_builds_separate_av_plan_when_progressive_is_unavailable():
    selector = VideoFormatSelector(AcquisitionConfig())
    formats = [
        {
            "format_id": "video-1080",
            "url": "https://cdn.example.test/video.m4s",
            "height": 1080,
            "filesize": 25_000_000,
            "vcodec": "avc1",
            "acodec": "none",
            "ext": "mp4",
            "protocol": "https",
        },
        {
            "format_id": "audio-best",
            "url": "https://cdn.example.test/audio.m4s",
            "filesize": 5_000_000,
            "vcodec": "none",
            "acodec": "mp4a",
            "ext": "m4a",
            "protocol": "https",
        },
    ]

    plan = selector.select(
        "https://example.test/watch/1",
        formats,
        ResolverOptions(allow_separate_av=True),
    )

    assert plan.kind == "separate_av"
    assert plan.video.format_id == "video-1080"
    assert plan.audio.format_id == "audio-best"
    assert plan.estimated_bytes == 30_000_000


def test_selector_infers_separate_streams_from_ytdlp_extension_metadata():
    selector = VideoFormatSelector(AcquisitionConfig())
    formats = [
        {
            "format_id": "audio-only",
            "url": "https://cdn.example.test/audio.m3u8",
            "protocol": "m3u8_native",
            "ext": "mp4",
            "video_ext": "none",
            "audio_ext": "mp4",
        },
        {
            "format_id": "video-360",
            "url": "https://cdn.example.test/video.mp4",
            "protocol": "https",
            "ext": "mp4",
            "height": 360,
            "filesize": 6_000_000,
            "video_ext": "mp4",
            "audio_ext": "none",
        },
    ]

    plan = selector.select(
        "https://example.test/watch/1",
        formats,
        ResolverOptions(quality="compact", max_height=360),
    )

    assert plan.kind == "separate_av"
    assert plan.video.format_id == "video-360"
    assert plan.audio.format_id == "audio-only"


def test_ytdlp_resolver_rejects_live_and_drm_results():
    live_resolver = YtDlpVideoResolver(
        AcquisitionConfig(),
        extractor=lambda _url, _options: {"is_live": True, "formats": []},
    )
    live_result = live_resolver.resolve(
        "https://example.test/live",
        ResolverOptions(),
    )
    assert live_result.reason_code == "live_stream_unsupported"
    assert live_result.plan is None

    drm_resolver = YtDlpVideoResolver(
        AcquisitionConfig(),
        extractor=lambda _url, _options: {
            "formats": [{"has_drm": True, "url": "https://cdn.example.test/drm.mpd"}]
        },
    )
    drm_result = drm_resolver.resolve(
        "https://example.test/drm",
        ResolverOptions(),
    )
    assert drm_result.reason_code == "drm_protected"
    assert drm_result.plan is None


def test_ytdlp_resolver_returns_format_unavailable_without_usable_formats():
    resolver = YtDlpVideoResolver(
        AcquisitionConfig(),
        extractor=lambda _url, _options: {"formats": []},
    )

    result = resolver.resolve(
        "https://example.test/empty",
        ResolverOptions(),
    )

    assert result.plan is None
    assert result.reason_code == "format_unavailable"
    assert result.diagnostics["resolver_attempted"] is True
    assert result.diagnostics["resolver_provider"] == "yt_dlp"


def test_ytdlp_options_use_scoped_session_in_memory_and_configured_deno():
    config = AcquisitionConfig(
        {
            "crawler.request_headers": {
                "Referer": "https://example.test/watch/1",
                "Authorization": "Bearer secret-token",
                "X-Not-Allowed": "drop-me",
            },
            "crawler.request_cookies": [
                {
                    "name": "session_id",
                    "value": "secret-cookie",
                    "domain": "example.test",
                    "path": "/",
                }
            ],
            "crawler.external_resolver.deno_executable_path": "D:/runtime/deno.exe",
        }
    )
    resolver = YtDlpVideoResolver(config)

    options = resolver._build_ydl_options("https://example.test/watch/1")

    assert options["skip_download"] is True
    assert options["noplaylist"] is True
    assert options["cachedir"] is False
    assert options["http_headers"] == {
        "Referer": "https://example.test/watch/1",
        "Authorization": "Bearer secret-token",
        "Cookie": "session_id=secret-cookie",
    }
    assert options["js_runtimes"] == {
        "deno": {"path": "D:/runtime/deno.exe"}
    }


def test_ytdlp_options_resolve_bundled_deno_from_configured_environment(monkeypatch):
    monkeypatch.setenv("SHUJICAIJI_DENO_PATH", "D:/app/.runtime/deno/deno.exe")
    resolver = YtDlpVideoResolver(
        AcquisitionConfig(
            {
                "crawler.external_resolver.deno_executable_path": "",
                "crawler.external_resolver.deno_path_environment_variable": "SHUJICAIJI_DENO_PATH",
            }
        )
    )

    options = resolver._build_ydl_options("https://example.test/watch/1")

    assert options["js_runtimes"] == {
        "deno": {"path": "D:/app/.runtime/deno/deno.exe"}
    }


def test_ytdlp_resolver_does_not_expose_signed_urls_or_credentials_in_diagnostics():
    def fail_with_secret(_url, _options):
        raise RuntimeError(
            "failed https://cdn.example.test/video.mp4?token=signed-secret "
            "Authorization: Bearer secret-token"
        )

    resolver = YtDlpVideoResolver(
        AcquisitionConfig(),
        extractor=fail_with_secret,
    )

    result = resolver.resolve(
        "https://example.test/watch/1",
        ResolverOptions(),
    )

    serialized = str(result.diagnostics)
    assert "signed-secret" not in serialized
    assert "secret-token" not in serialized
    assert result.reason_code == "unsupported_site"


def test_ytdlp_resolver_inherits_only_same_site_ephemeral_cookies():
    resolver = YtDlpVideoResolver(AcquisitionConfig())
    resolver.inherit_ephemeral_cookies(
        [
            {
                "name": "session_id",
                "value": "allowed-secret",
                "domain": ".example.test",
                "path": "/",
            },
            {
                "name": "foreign",
                "value": "must-not-leak",
                "domain": ".other.test",
                "path": "/",
            },
        ]
    )

    options = resolver._build_ydl_options("https://example.test/watch/1")

    assert options["http_headers"]["Cookie"] == "session_id=allowed-secret"
    assert "must-not-leak" not in str(options)


def test_ytdlp_resolver_validates_source_url_before_builtin_extraction():
    class BlockingPolicy:
        def validate(self, url):
            assert url == "http://127.0.0.1/private-video"
            raise ValueError("private network target is not allowed")

    resolver = YtDlpVideoResolver(
        AcquisitionConfig(),
        url_policy=BlockingPolicy(),
    )

    result = resolver.resolve(
        "http://127.0.0.1/private-video",
        ResolverOptions(),
    )

    assert result.plan is None
    assert result.reason_code == "access_denied"
    assert "127.0.0.1" not in str(result.diagnostics)


def test_executor_validates_every_stream_and_merges_separate_av(tmp_path):
    validated = []
    downloaded = []

    class FakePolicy:
        def validate(self, url):
            validated.append(url)

    class FakeMerger:
        def merge(self, video_path, audio_path, output_path):
            assert video_path.endswith("video.mp4")
            assert audio_path.endswith("audio.m4a")
            with open(output_path, "wb") as output:
                output.write(b"merged")
            return True, None

    def download_stream(stream, target_dir, _source_url):
        downloaded.append((stream.url, dict(stream.headers)))
        path = target_dir / ("audio.m4a" if stream.acodec != "none" else "video.mp4")
        path.write_bytes(b"part")
        return str(path)

    plan = VideoAcquisitionPlan(
        kind="separate_av",
        provider="yt_dlp",
        source_url="https://example.test/watch/1",
        video=ResolvedMediaStream(
            url="https://cdn.example.test/video.m4s?token=secret",
            format_id="video",
            protocol="https",
            extension="mp4",
            headers={"Referer": "https://example.test/watch/1"},
            vcodec="avc1",
            acodec="none",
        ),
        audio=ResolvedMediaStream(
            url="https://cdn.example.test/audio.m4s?token=secret",
            format_id="audio",
            protocol="https",
            extension="m4a",
            headers={"Referer": "https://example.test/watch/1"},
            vcodec="none",
            acodec="mp4a",
        ),
    )
    executor = VideoAcquisitionExecutor(
        AcquisitionConfig(),
        url_policy=FakePolicy(),
        stream_downloader=download_stream,
        merger=FakeMerger(),
    )

    result = executor.execute(plan, str(tmp_path))

    assert result.path
    assert result.ffmpeg_used is True
    assert result.error is None
    assert validated == [plan.video.url, plan.audio.url]
    assert downloaded[0][1]["Referer"] == "https://example.test/watch/1"
    assert not (tmp_path / "resolver_parts").exists()


def test_executor_preserves_parts_when_ffmpeg_merge_fails(tmp_path):
    class AllowPolicy:
        def validate(self, _url):
            return None

    class FailingMerger:
        def merge(self, _video_path, _audio_path, _output_path):
            return False, "ffmpeg failed"

    def download_stream(stream, target_dir, _source_url):
        path = target_dir / f"{stream.format_id}.{stream.extension}"
        path.write_bytes(b"part")
        return str(path)

    plan = VideoAcquisitionPlan(
        kind="separate_av",
        provider="yt_dlp",
        source_url="https://example.test/watch/1",
        video=ResolvedMediaStream(
            "https://cdn.example.test/video", "video", "https", "mp4", vcodec="avc1", acodec="none"
        ),
        audio=ResolvedMediaStream(
            "https://cdn.example.test/audio", "audio", "https", "m4a", vcodec="none", acodec="mp4a"
        ),
    )
    executor = VideoAcquisitionExecutor(
        AcquisitionConfig(),
        url_policy=AllowPolicy(),
        stream_downloader=download_stream,
        merger=FailingMerger(),
    )

    result = executor.execute(plan, str(tmp_path))

    assert result.path == ""
    assert result.error == "ffmpeg failed"
    assert result.retained_parts is True
    assert (tmp_path / "resolver_parts").exists()


def test_ffmpeg_merger_reports_missing_runtime_and_timeout(tmp_path):
    missing = FFmpegMerger(
        AcquisitionConfig(
            {"crawler.ffmpeg.executable_path": str(tmp_path / "missing.exe")}
        )
    )
    merged, error = missing.merge("video.mp4", "audio.m4a", "output.mp4")

    assert merged is False
    assert error == "ffmpeg_unavailable"

    executable = tmp_path / "ffmpeg.exe"
    executable.write_bytes(b"test")

    def timeout_runner(*_args, **_kwargs):
        import subprocess

        raise subprocess.TimeoutExpired("ffmpeg", 1)

    timed_out = FFmpegMerger(
        AcquisitionConfig(
            {
                "crawler.ffmpeg.executable_path": str(executable),
                "crawler.ffmpeg.merge_timeout_seconds": 1,
            }
        ),
        runner=timeout_runner,
    )
    merged, error = timed_out.merge("video.mp4", "audio.m4a", "output.mp4")

    assert merged is False
    assert error == "ffmpeg merge timed out"


def test_executor_rejects_combined_parts_above_configured_size_limit(tmp_path):
    class AllowPolicy:
        def validate(self, _url):
            return None

    class MergerMustNotRun:
        def merge(self, *_args):
            raise AssertionError("merge must not run for oversized parts")

    def download_stream(stream, target_dir, _source_url):
        path = target_dir / f"{stream.format_id}.{stream.extension}"
        path.write_bytes(b"x" * 30)
        return str(path)

    plan = VideoAcquisitionPlan(
        kind="separate_av",
        provider="yt_dlp",
        source_url="https://example.test/watch/oversize",
        video=ResolvedMediaStream(
            "https://cdn.example.test/video", "video", "https", "mp4", vcodec="avc1", acodec="none"
        ),
        audio=ResolvedMediaStream(
            "https://cdn.example.test/audio", "audio", "https", "m4a", vcodec="none", acodec="mp4a"
        ),
    )
    executor = VideoAcquisitionExecutor(
        AcquisitionConfig({"crawler.security.max_video_bytes": 50}),
        url_policy=AllowPolicy(),
        stream_downloader=download_stream,
        merger=MergerMustNotRun(),
    )

    result = executor.execute(plan, str(tmp_path))

    assert result.path == ""
    assert result.error == "size_limit"
    assert result.retained_parts is True
