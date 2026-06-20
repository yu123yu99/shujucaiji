from src.crawler.media_filters import filter_media_urls, normalize_media_filters


def test_media_filters_keep_matching_hosts_extensions_and_paths():
    urls = [
        "https://cdn.example.com/gallery/car-001.jpg",
        "https://cdn.example.com/assets/logo.png",
        "https://other.example.net/gallery/car-002.jpg",
        "https://cdn.example.com/gallery/car-003.webp",
        "https://cdn.example.com/gallery/readme.txt",
    ]
    filters = {
        "include_hosts": ["cdn.example.com"],
        "extensions": [".jpg", ".webp"],
        "include_path_keywords": ["gallery"],
        "exclude_path_keywords": ["logo"],
    }

    assert filter_media_urls(urls, filters) == [
        "https://cdn.example.com/gallery/car-001.jpg",
        "https://cdn.example.com/gallery/car-003.webp",
    ]


def test_media_filters_normalize_user_supplied_values():
    normalized = normalize_media_filters(
        {
            "include_hosts": [" CDN.EXAMPLE.COM ", ""],
            "extensions": ["jpg", ".WEBP"],
            "exclude_path_keywords": [" Logo ", "logo"],
        }
    )

    assert normalized["include_hosts"] == ["cdn.example.com"]
    assert normalized["extensions"] == [".jpg", ".webp"]
    assert normalized["exclude_path_keywords"] == ["logo"]
