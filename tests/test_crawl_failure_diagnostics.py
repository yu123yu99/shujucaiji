import requests

from src.crawler.browser_renderer import BrowserRendererUnavailable
from src.crawler.failure_diagnostics import CrawlFailureTracker, refine_crawl_outcome


def test_failure_tracker_prioritizes_access_denied_over_quality_filter():
    tracker = CrawlFailureTracker()
    tracker.record_quality_filtered("https://example.test/low-quality.jpg")
    tracker.record_http_status(
        403,
        stage="request",
        source_url="https://example.test/gallery",
    )

    diagnostics = tracker.build(status="empty")

    assert diagnostics["reason_code"] == "access_denied"
    assert diagnostics["reason_label"] == "服务端拒绝访问"
    assert diagnostics["quality_filtered_count"] == 1
    assert len(diagnostics["failure_events"]) == 2


def test_failure_tracker_classifies_timeout_redirect_size_and_browser_runtime():
    cases = [
        (requests.Timeout("request timed out"), "timeout"),
        (ValueError("Crawler response exceeded the configured redirect limit."), "redirect_limit"),
        (ValueError("Crawler response exceeds the configured size limit."), "size_limit"),
        (BrowserRendererUnavailable("Playwright is not installed"), "browser_unavailable"),
    ]

    for exception, expected_code in cases:
        tracker = CrawlFailureTracker()
        tracker.record_exception(exception, stage="request")
        assert tracker.build(status="error")["reason_code"] == expected_code


def test_failure_tracker_distinguishes_authorization_and_robots_policy():
    authorization = CrawlFailureTracker()
    authorization.record_http_status(401, stage="request")
    assert authorization.build(status="error")["reason_code"] == "authorization_required"

    robots = CrawlFailureTracker()
    robots.record(
        "robots_disallowed",
        stage="robots",
        message="robots.txt disallows this path",
    )
    assert robots.build(status="blocked")["reason_code"] == "robots_disallowed"


def test_failure_tracker_uses_no_media_for_empty_result_without_specific_failure():
    diagnostics = CrawlFailureTracker().build(status="empty")

    assert diagnostics["reason_code"] == "no_media"
    assert diagnostics["next_action"]
    assert diagnostics["failure_events"] == []


def test_failure_outcome_uses_primary_structured_failure_for_legacy_fields():
    tracker = CrawlFailureTracker()
    tracker.record_http_status(
        403,
        stage="request",
        source_url="https://example.test/forbidden",
    )
    diagnostics = tracker.build(status="empty")

    outcome = refine_crawl_outcome(
        status="empty",
        stage="extract",
        message="No downloadable media assets were found.",
        failure_diagnostics=diagnostics,
    )

    assert outcome == {
        "status": "error",
        "stage": "request",
        "message": "HTTP 403",
    }


def test_failure_tracker_preserves_external_resolver_failure_categories():
    reason_codes = [
        "unsupported_site",
        "drm_protected",
        "live_stream_unsupported",
        "format_unavailable",
        "ffmpeg_unavailable",
        "authorized_session_required",
    ]

    for reason_code in reason_codes:
        tracker = CrawlFailureTracker()
        tracker.record(
            reason_code,
            stage="external_resolver",
            message=f"resolver failure: {reason_code}",
        )
        diagnostics = tracker.build(status="empty")

        assert diagnostics["reason_code"] == reason_code
        assert diagnostics["reason_label"]
        assert diagnostics["next_action"]


def test_failure_tracker_classifies_resolver_messages_without_raw_exception_leakage():
    cases = [
        ("This video is DRM protected", "drm_protected"),
        ("This is a live stream", "live_stream_unsupported"),
        ("Requested format is not available", "format_unavailable"),
        ("ffmpeg executable was not found", "ffmpeg_unavailable"),
        ("Sign in to confirm access; cookies are required", "authorized_session_required"),
        ("No suitable extractor supports this URL", "unsupported_site"),
    ]

    for message, expected_code in cases:
        tracker = CrawlFailureTracker()
        tracker.record_message(message, stage="external_resolver")

        assert tracker.build(status="error")["reason_code"] == expected_code


def test_failure_tracker_redacts_signed_urls_from_events_and_messages():
    tracker = CrawlFailureTracker()
    tracker.record(
        "timeout",
        stage="download",
        message=(
            "Request failed for "
            "https://cdn.example.test/video.mp4?token=message-secret&signature=abc"
        ),
        source_url=(
            "https://user:password@cdn.example.test/video.mp4"
            "?token=source-secret#fragment"
        ),
    )

    diagnostics = tracker.build(status="error")
    event = diagnostics["failure_events"][0]

    assert event["source_url"] == "https://cdn.example.test/video.mp4"
    assert event["message"] == (
        "Request failed for https://cdn.example.test/video.mp4"
    )
    assert "secret" not in str(diagnostics)
    assert "password" not in str(diagnostics)
