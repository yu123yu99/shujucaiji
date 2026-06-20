import copy

from src.config.config_manager import ConfigManager
from src.api.routes.crawler import _build_crawler_config
from src.api.routes.crawler_site_profiles import (
    CrawlerSiteProfileUpsertRequest,
    _build_profile_config,
)
from src.crawler.site_profiles import resolve_crawler_site_profile
from src.crawler.site_profiles import list_public_crawler_profiles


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


def test_public_site_profiles_expose_reusable_config_and_source_metadata():
    config = ConfigManager()
    backup = copy.deepcopy(config._config)
    try:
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
