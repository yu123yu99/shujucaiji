import copy

import pytest
from pydantic import ValidationError

from src.config.config_manager import ConfigManager
from src.api.routes.crawler import (
    BrowserFallbackOptions,
    CrawlBatchRequest,
    CrawlRequest,
    ExternalResolverOptions,
    _batch_item_request,
    _build_crawler_config,
    _build_crawl_job_request_options,
)
from src.api.routes.crawler_site_profiles import (
    CrawlerSiteProfileUpsertRequest,
    _build_profile_config,
)
from src.crawler.site_profiles import resolve_crawler_site_profile
from src.crawler.site_profiles import list_public_crawler_profiles
from src.crawler.site_profiles import build_site_profile_overrides


class FakeSiteProfileDB:
    def __init__(self, profiles):
        self.profiles = profiles

    def list_crawler_site_profiles(self):
        return [
            profile
            for profile in self.profiles
            if profile.get("enabled", True)
        ]

    def get_crawler_site_profile(self, profile_id):
        for profile in self.profiles:
            if profile.get("id") == profile_id:
                return profile
        return {}


def test_resolve_site_profile_auto_applies_same_domain_database_profile():
    config = ConfigManager()
    backup = copy.deepcopy(config._config)
    try:
        config.set("crawler.site_profile_auto_apply", True)
        db = FakeSiteProfileDB([
            {
                "id": "example_gallery",
                "label": "Example Gallery",
                "description": "Saved from preflight",
                "domain": "example.com",
                "enabled": True,
                "source": "preflight",
                "config": {
                    "dom_selectors": ["section.gallery-grid"],
                    "browser_fallback": {"enabled": True},
                    "media_filters": {"include_hosts": ["cdn.example.com"]},
                },
            }
        ])

        profile = resolve_crawler_site_profile(
            config,
            profile_id=None,
            db=db,
            target_url="https://images.example.com/gallery/page-1",
        )

        assert profile["id"] == "example_gallery"
        assert profile["domain"] == "example.com"
        assert profile["dom_selectors"] == ["section.gallery-grid"]
        assert profile["browser_fallback"]["enabled"] is True
        assert profile["media_filters"]["include_hosts"] == ["cdn.example.com"]
    finally:
        config._config = backup


def test_resolve_site_profile_auto_apply_prefers_most_specific_domain():
    config = ConfigManager()
    backup = copy.deepcopy(config._config)
    try:
        config.set("crawler.site_profile_auto_apply", True)
        db = FakeSiteProfileDB([
            {
                "id": "example_generic",
                "label": "Example Generic",
                "domain": "example.com",
                "enabled": True,
                "config": {"dom_selectors": ["main"]},
            },
            {
                "id": "images_gallery",
                "label": "Images Gallery",
                "domain": "images.example.com",
                "enabled": True,
                "config": {"dom_selectors": ["section.gallery-grid"]},
            },
        ])

        profile = resolve_crawler_site_profile(
            config,
            profile_id="",
            db=db,
            target_url="https://images.example.com/gallery",
        )

        assert profile["id"] == "images_gallery"
        assert profile["dom_selectors"] == ["section.gallery-grid"]
    finally:
        config._config = backup


def test_resolve_site_profile_auto_apply_respects_config_switch():
    config = ConfigManager()
    backup = copy.deepcopy(config._config)
    try:
        config.set("crawler.site_profile_auto_apply", False)
        db = FakeSiteProfileDB([
            {
                "id": "example_gallery",
                "label": "Example Gallery",
                "domain": "example.com",
                "enabled": True,
                "config": {"dom_selectors": ["section.gallery-grid"]},
            }
        ])

        profile = resolve_crawler_site_profile(
            config,
            profile_id=None,
            db=db,
            target_url="https://example.com/gallery",
        )

        assert profile == {}
    finally:
        config._config = backup


def test_resolve_site_profile_auto_apply_requires_declared_domain():
    config = ConfigManager()
    backup = copy.deepcopy(config._config)
    try:
        config.set("crawler.site_profile_auto_apply", True)
        config.set(
            "crawler.site_profiles",
            [
                {
                    "id": "generic_gallery",
                    "label": "Generic Gallery",
                    "dom_selectors": ["main"],
                }
            ],
        )

        profile = resolve_crawler_site_profile(
            config,
            profile_id=None,
            db=None,
            target_url="https://example.com/gallery",
        )

        assert profile == {}
    finally:
        config._config = backup


def test_build_crawler_config_exposes_auto_applied_site_profile_metadata():
    config = ConfigManager()
    backup = copy.deepcopy(config._config)
    try:
        config.set("crawler.site_profile_auto_apply", True)
        db = FakeSiteProfileDB([
            {
                "id": "example_gallery",
                "label": "Example Gallery",
                "description": "Saved from preflight",
                "domain": "example.com",
                "enabled": True,
                "source": "preflight",
                "config": {
                    "dom_selectors": ["section.gallery-grid"],
                    "browser_fallback": {"enabled": True},
                },
            }
        ])

        runtime_config = _build_crawler_config(
            config,
            target_url="https://images.example.com/gallery",
            db=db,
            site_profile=None,
        )

        assert runtime_config.get("crawler.request_dom_selectors") == [
            "section.gallery-grid"
        ]
        assert runtime_config.get("crawler.browser_fallback.enabled") is True
        assert runtime_config.get("crawler.applied_site_profile") == {
            "id": "example_gallery",
            "label": "Example Gallery",
            "domain": "example.com",
            "source": "preflight",
            "auto_applied": True,
        }
    finally:
        config._config = backup


def test_build_site_profile_config_preserves_source_page_and_preflight_summary():
    payload = CrawlerSiteProfileUpsertRequest(
        id="example_gallery",
        label="Example Gallery",
        domain="example.com",
        source_page_url="https://example.com/gallery?page=1",
        browser_fallback={"enabled": True},
        dom_selectors=["section.gallery-grid"],
        preflight_summary={
            "status": "needs_review",
            "media_type": "image",
            "candidate_count": 6,
            "dom_selector_count": 1,
            "media_filter_count": 2,
            "ignored_nested": {"too": "deep"},
        },
    )

    config_payload = _build_profile_config(payload)

    assert config_payload["source_page_url"] == "https://example.com/gallery?page=1"
    assert config_payload["preflight_summary"] == {
        "status": "needs_review",
        "media_type": "image",
        "candidate_count": 6,
        "dom_selector_count": 1,
        "media_filter_count": 2,
    }
    assert config_payload["browser_fallback"]["enabled"] is True
    assert config_payload["dom_selectors"] == ["section.gallery-grid"]


def test_build_site_profile_config_preserves_adaptive_runtime_options():
    payload = CrawlerSiteProfileUpsertRequest(
        id="adaptive_public_media",
        label="Adaptive Public Media",
        domain="example.com",
        browser_fallback={
            "enabled": True,
            "prefer_browser": True,
            "include_frames": True,
            "max_candidate_attempts": 24,
        },
        quality_filter={
            "mode": "illustration",
            "entropy_threshold": 0.25,
            "blur_threshold": 0,
            "max_aspect_ratio": 12.0,
        },
        network={
            "max_redirects": 8,
            "max_html_bytes": 24 * 1024 * 1024,
        },
        archive={"metadata_enabled": True, "prefer_smallest_video": True},
    )

    config_payload = _build_profile_config(payload)

    assert config_payload["browser_fallback"]["prefer_browser"] is True
    assert config_payload["browser_fallback"]["include_frames"] is True
    assert config_payload["browser_fallback"]["max_candidate_attempts"] == 24
    assert config_payload["quality_filter"]["mode"] == "illustration"
    assert config_payload["quality_filter"]["entropy_threshold"] == 0.25
    assert config_payload["network"]["max_redirects"] == 8
    assert config_payload["network"]["max_html_bytes"] == 24 * 1024 * 1024
    assert config_payload["archive"]["metadata_enabled"] is True
    assert config_payload["archive"]["prefer_smallest_video"] is True


def test_public_site_profiles_expose_reusable_config_and_source_metadata():
    config = ConfigManager()
    backup = copy.deepcopy(config._config)
    try:
        config.set("crawler.site_profiles", [])
        db = FakeSiteProfileDB([
            {
                "id": "example_gallery",
                "label": "Example Gallery",
                "description": "Saved from preflight",
                "domain": "example.com",
                "enabled": True,
                "source": "preflight",
                "config": {
                    "source_page_url": "https://example.com/gallery",
                    "preflight_summary": {"candidate_count": 4},
                    "dom_selectors": ["section.gallery-grid"],
                    "browser_fallback": {"enabled": True},
                    "media_filters": {"include_hosts": ["cdn.example.com"]},
                },
            }
        ])

        profiles = list_public_crawler_profiles(config, db=db)

        assert profiles == [
            {
                "id": "example_gallery",
                "label": "Example Gallery",
                "description": "Saved from preflight",
                "domain": "example.com",
                "source": "preflight",
                "source_page_url": "https://example.com/gallery",
                "preflight_summary": {"candidate_count": 4},
                "dom_selectors": ["section.gallery-grid"],
                "browser_fallback": {"enabled": True},
                "media_filters": {"include_hosts": ["cdn.example.com"]},
            }
        ]
    finally:
        config._config = backup


def test_build_crawler_config_accepts_browser_first_runtime_options():
    config = ConfigManager()
    runtime_config = _build_crawler_config(
        config,
        target_url="https://example.com/gallery",
        browser_fallback=BrowserFallbackOptions(
            enabled=True,
            prefer_browser=True,
            include_frames=True,
            max_candidate_attempts=7,
        ),
    )

    assert runtime_config.get("crawler.browser_fallback.prefer_browser") is True
    assert runtime_config.get("crawler.browser_fallback.include_frames") is True
    assert runtime_config.get("crawler.browser_fallback.max_candidate_attempts") == 7


def test_build_crawler_config_accepts_external_resolver_options():
    config = ConfigManager()
    runtime_config = _build_crawler_config(
        config,
        target_url="https://example.com/watch/1",
        resolver_options=ExternalResolverOptions(
            mode="off",
            quality="compact",
            max_height=720,
            allow_separate_av=False,
        ),
    )

    assert runtime_config.get("crawler.external_resolver.mode") == "off"
    assert runtime_config.get("crawler.external_resolver.default_quality") == "compact"
    assert runtime_config.get("crawler.external_resolver.default_max_height") == 720
    assert runtime_config.get("crawler.external_resolver.allow_separate_av") is False


def test_resolver_options_are_persisted_for_queue_and_batch_items():
    resolver_options = ExternalResolverOptions(
        mode="auto",
        quality="balanced",
        max_height=1080,
        allow_separate_av=True,
    )
    request = CrawlRequest(
        url="https://example.com/watch/1",
        resolver_options=resolver_options,
    )

    persisted = _build_crawl_job_request_options(request, media_type="video")

    assert persisted["resolver_options"] == {
        "mode": "auto",
        "quality": "balanced",
        "max_height": 1080,
        "allow_separate_av": True,
    }

    batch_request = CrawlBatchRequest(
        urls=["https://example.com/watch/2"],
        media_type="video",
        resolver_options=resolver_options,
    )
    item_request = _batch_item_request(
        batch_request,
        "https://example.com/watch/2",
    )

    assert item_request.resolver_options == resolver_options


def test_external_resolver_options_reject_unsupported_modes_and_heights():
    with pytest.raises(ValidationError):
        ExternalResolverOptions(mode="force-bypass")
    with pytest.raises(ValidationError):
        ExternalResolverOptions(quality="raw-expression")
    with pytest.raises(ValidationError):
        ExternalResolverOptions(max_height=0)


def test_project_config_auto_applies_public_site_profiles():
    config = ConfigManager("config.yaml")

    xkcd_profile = resolve_crawler_site_profile(
        config,
        None,
        target_url="https://xkcd.com/303/",
    )
    archive_profile = resolve_crawler_site_profile(
        config,
        None,
        target_url="https://archive.org/details/BigBuckBunny_328",
    )
    mdn_profile = resolve_crawler_site_profile(
        config,
        None,
        target_url="https://developer.mozilla.org/en-US/docs/Web/HTML/Element/video",
    )

    assert xkcd_profile["quality_filter"]["mode"] == "illustration"
    assert archive_profile["archive"]["metadata_enabled"] is True
    assert archive_profile["archive"]["prefer_smallest_video"] is True
    assert mdn_profile["browser_fallback"]["prefer_browser"] is True
    assert mdn_profile["browser_fallback"]["include_frames"] is True


def test_site_profile_overrides_adaptive_crawler_runtime_options():
    profile = {
        "id": "adaptive_public_media",
        "label": "Adaptive Public Media",
        "domain": "example.com",
        "browser_fallback": {
            "enabled": True,
            "prefer_browser": True,
            "include_frames": True,
            "response_sniff_enabled": True,
            "max_candidate_attempts": 24,
        },
        "network": {
            "max_redirects": 8,
            "max_html_bytes": 24 * 1024 * 1024,
            "max_image_bytes": 8 * 1024 * 1024,
            "max_video_bytes": 96 * 1024 * 1024,
        },
        "quality_filter": {
            "mode": "illustration",
            "entropy_threshold": 0.25,
            "blur_threshold": 0,
            "max_aspect_ratio": 12.0,
        },
        "archive": {
            "metadata_enabled": True,
            "prefer_smallest_video": True,
        },
    }

    overrides = build_site_profile_overrides(profile)

    assert overrides["crawler.browser_fallback.enabled"] is True
    assert overrides["crawler.browser_fallback.prefer_browser"] is True
    assert overrides["crawler.browser_fallback.include_frames"] is True
    assert overrides["crawler.browser_fallback.max_candidate_attempts"] == 24
    assert overrides["crawler.security.max_redirects"] == 8
    assert overrides["crawler.security.max_html_bytes"] == 24 * 1024 * 1024
    assert overrides["crawler.security.max_image_bytes"] == 8 * 1024 * 1024
    assert overrides["crawler.security.max_video_bytes"] == 96 * 1024 * 1024
    assert overrides["crawler.quality_filter.mode"] == "illustration"
    assert overrides["crawler.quality_filter.entropy_threshold"] == 0.25
    assert overrides["crawler.quality_filter.blur_threshold"] == 0
    assert overrides["crawler.quality_filter.max_aspect_ratio"] == 12.0
    assert overrides["crawler.archive.metadata_enabled"] is True
    assert overrides["crawler.archive.prefer_smallest_video"] is True
