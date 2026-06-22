from src.crawler.dash_downloader import DASHDownloader
from src.crawler.video_crawler import GeneralVideoCrawler


class DummyConfig:
    def __init__(self):
        self.values = {
            "crawler.headers": {},
            "crawler.timeout_seconds": 1,
            "crawler.delay_seconds": 0,
            "crawler.max_retries": 1,
            "crawler.security.max_html_bytes": 1024 * 1024,
            "crawler.security.max_video_bytes": 1024 * 1024,
            "crawler.security.max_redirects": 3,
            "crawler.security.allow_private_networks": False,
            "crawler.security.allowed_ports": [80, 443],
            "crawler.download_chunk_size": 128,
            "crawler.allowed_video_extensions": [".mp4", ".webm", ".m3u8", ".mpd"],
            "crawler.ua_pool": [],
            "crawler.proxies": [],
            "crawler.content_hash_dedup.enabled": False,
            "crawler.content_hash_dedup.chunk_size_bytes": 1024,
            "crawler.content_hash_index_path": "",
            "crawler.dash.enabled": True,
            "crawler.dash.max_workers": 2,
            "crawler.dash.segment_timeout_seconds": 1,
        }

    def get(self, key, default=None):
        return self.values.get(key, default)


class EmptyCrawlerDB:
    def __init__(self, _config):
        pass

    def get_all_video_tasks(self):
        return []


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self.payload = payload if isinstance(payload, bytes) else payload.encode("utf-8")
        self.status_code = status_code
        self.headers = {"content-length": str(len(self.payload))}

    def iter_content(self, chunk_size):
        for index in range(0, len(self.payload), chunk_size):
            yield self.payload[index : index + chunk_size]

    def close(self):
        return None


def _dash_manifest():
    return """<?xml version="1.0" encoding="UTF-8"?>
<MPD xmlns="urn:mpeg:dash:schema:mpd:2011" type="static">
  <Period>
    <AdaptationSet mimeType="video/mp4">
      <Representation id="v1" bandwidth="1000">
        <BaseURL>video/</BaseURL>
        <SegmentTemplate
          initialization="init-$RepresentationID$.mp4"
          media="chunk-$Number$.m4s"
          startNumber="1">
          <SegmentTimeline>
            <S d="2" r="1"/>
            <S d="2"/>
          </SegmentTimeline>
        </SegmentTemplate>
      </Representation>
    </AdaptationSet>
  </Period>
</MPD>
"""


def test_dash_downloader_merges_segment_template_media(tmp_path):
    downloader = DASHDownloader(DummyConfig())
    requests = []
    payloads = {
        "https://cdn.example.test/dash/manifest.mpd": _dash_manifest(),
        "https://cdn.example.test/dash/video/init-v1.mp4": b"init",
        "https://cdn.example.test/dash/video/chunk-1.m4s": b"one",
        "https://cdn.example.test/dash/video/chunk-2.m4s": b"two",
        "https://cdn.example.test/dash/video/chunk-3.m4s": b"three",
    }

    def fake_get(url, **_kwargs):
        requests.append(url)
        return FakeResponse(payloads[url])

    downloader.http_client.get = fake_get

    output_path = downloader.download(
        "https://cdn.example.test/dash/manifest.mpd",
        str(tmp_path),
    )

    assert output_path
    assert requests[:2] == [
        "https://cdn.example.test/dash/manifest.mpd",
        "https://cdn.example.test/dash/video/init-v1.mp4",
    ]
    assert set(requests[2:]) == {
        "https://cdn.example.test/dash/video/chunk-1.m4s",
        "https://cdn.example.test/dash/video/chunk-2.m4s",
        "https://cdn.example.test/dash/video/chunk-3.m4s",
    }
    assert open(output_path, "rb").read() == b"initonetwothree"


def test_video_crawler_downloads_basic_dash_manifest(tmp_path, monkeypatch):
    import src.crawler.video_crawler as video_crawler_module
    import src.db.db_manager as db_manager_module

    config = DummyConfig()
    crawler = GeneralVideoCrawler(config)
    manifest_url = "https://cdn.example.test/dash/manifest.mpd"

    class FakeDASHDownloader:
        def __init__(self, _config, source_page_url=None):
            assert source_page_url is None
            self.last_error = ""

        def download(self, url, save_dir):
            assert url == manifest_url
            output = tmp_path / "dash-output.mp4"
            output.write_bytes(b"dash-video")
            return str(output)

    monkeypatch.setattr(video_crawler_module, "DASHDownloader", FakeDASHDownloader)
    monkeypatch.setattr(db_manager_module, "DBManager", EmptyCrawlerDB)

    saved_path = crawler._download_video(manifest_url, str(tmp_path))

    assert saved_path
    assert crawler._download_metadata_by_url[manifest_url]["manifest_type"] == "dash"
    assert crawler._download_metadata_by_url[manifest_url]["download_method"] == "dash"
